# -*- coding: utf-8 -*-
"""Step 2/3 —— 把记事正文里的图片全部下载到本地，并把 <img src> 改写为本地路径。

两条来源分开存放，便于日后清理：
    qq_notes_images/<noteid>/xxx.jpg     QQ 记事本自带的图（iwx.mail.qq.com/note/viewfile）
    qq_notes_images/_external/xxx.jpg    从外站复制进来的图（csdn / 知乎 / sohu ...）

输入 qq_notes_raw.json（不动它），输出：
    qq_notes_local.json          正文图片链接已替换为本地相对路径的副本
    qq_notes_images/_manifest.json   url -> {ok,size,type,path} 清单（可增量复用）

用法:
    python localize_images.py                 # 只下记事本自带图
    python localize_images.py --all            # 外站图一起下（推荐：真正离线可看）
    python localize_images.py --retry-failed   # 只重试清单里失败的（换 Referer / 去水印参数）
    python localize_images.py --limit 5        # 调试：只处理前 5 条带图记事
    python localize_images.py --fresh          # 忽略旧清单重新下
"""
import argparse
import hashlib
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import parse_qs, urlparse

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
TIMEOUT = 60

EXT_BY_TYPE = {
    "image/jpeg": ".jpg", "image/jpg": ".jpg", "image/png": ".png",
    "image/gif": ".gif", "image/webp": ".webp", "image/bmp": ".bmp",
    "image/heic": ".heic", "image/heif": ".heic", "image/svg+xml": ".svg",
}
MAGIC = [
    (b"\xff\xd8\xff", ".jpg"),
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"GIF8", ".gif"),
    (b"BM", ".bmp"),
    (b"RIFF", ".webp"),
]
# 只匹配 <img src="...">，逐个属性替换；不要用 content.replace(url, path)
IMG_SRC = re.compile(r'(<img\b[^>]*?\bsrc=")([^"]+)(")', re.I)
# 括号会截断 Markdown 图片语法 ![alt](path)，必须替换掉
ILLEGAL = re.compile(r'[\\/:*?"<>|\r\n\t()\[\]]')
_lock = threading.Lock()


# ---------------- URL / 文件名工具 ----------------
def norm_url(raw):
    """HTML 属性值 -> 可请求 URL。只还原 &amp;，不能 html.unescape。

    '&notekey=' 里的 '&not' 会被 unescape 当成实体转成 '¬'，链接立即失效
    （服务端返回 token not valid）。
    """
    u = (raw or "").strip().replace("&amp;", "&").replace("&quot;", '"')
    return "https:" + u if u.startswith("//") else u


def is_note_image(u):
    return "iwx.mail.qq.com/note/viewfile" in u or "wx.mail.qq.com/attach/preview" in u


def needs_login(u):
    """附件预览图绑定会话 sid，cookie 过期后返回空 200，重试无意义。"""
    return "/attach/preview" in u


def safe_name(s, maxlen=60):
    s = ILLEGAL.sub("_", (s or "").strip())
    s = re.sub(r"\s+", "_", s)
    return s[:maxlen].rstrip() if len(s) > maxlen else (s or "")


def ext_from_query(u):
    name = (parse_qs(urlparse(u).query).get("name") or [""])[0]
    if "." in name:
        e = "." + name.rsplit(".", 1)[-1].lower()
        if 2 <= len(e) <= 6:
            return e
    return ""


def ext_from_path(u):
    e = os.path.splitext(os.path.basename(urlparse(u).path or ""))[1].lower()
    return e if 2 <= len(e) <= 6 else ""


def sniff_ext(head, fallback=""):
    for magic, e in MAGIC:
        if head.startswith(magic):
            if magic == b"RIFF":
                return ".webp" if head[8:12] == b"WEBP" else (fallback or ".bin")
            return e
    if head[4:8] == b"ftyp":
        return ".heic"
    if head.lstrip()[:5].lower() in (b"<svg ", b"<?xml"):
        return ".svg"
    return fallback or ".bin"


def base_name(u, native):
    """优先用 URL 的 name= 参数（记事本图），否则用路径文件名，再否则 sha1。"""
    q = parse_qs(urlparse(u).query)
    nm = (q.get("name") or [""])[0]
    if native and nm:
        return safe_name(nm.rsplit(".", 1)[0] if "." in nm else nm)
    b = os.path.splitext(os.path.basename(urlparse(u).path or ""))[0]
    return safe_name(b) or hashlib.sha1(u.encode("utf-8")).hexdigest()[:12]


# ---------------- 下载 ----------------
def download(session, url, cookie, aggressive=False):
    """返回 (bytes, content_type) 或 (None, 错误信息)。

    aggressive=True：依次尝试 无 Referer / 站点根 Referer / 去掉 query（OSS 水印参数）/
    http<->https，用于救回防盗链 403 与 567 反爬页。
    """
    p = urlparse(url)
    origin = "%s://%s/" % (p.scheme, p.netloc) if p.netloc else ""
    cands = [url]
    if aggressive:
        if p.query:
            cands.append(url.split("?")[0])
        if p.scheme == "http":
            cands.append("https://" + url[len("http://"):])
        elif p.scheme == "https":
            cands.append("http://" + url[len("https://"):])
    refs = [None, origin, "https://wx.mail.qq.com/"] if aggressive else ["https://wx.mail.qq.com/", origin]

    last = None
    for u in cands:
        for ref in refs:
            headers = {"User-Agent": UA, "Cookie": cookie}
            if ref:
                headers["Referer"] = ref
            try:
                r = session.get(u, headers=headers, timeout=TIMEOUT, allow_redirects=True)
                ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                # 反爬会返回 200 + HTML/JSON，必须按 content-type 再挡一次
                if r.status_code == 200 and r.content and "json" not in ctype and "html" not in ctype:
                    return r.content, ctype
                last = "HTTP %s (%s)" % (r.status_code, ctype or "-")
            except Exception as e:  # noqa: BLE001
                last = repr(e)
            time.sleep(0.2)
    return None, str(last)


def convert_heic(path):
    """iPhone 的 .heic 多数 Markdown 阅读器打不开，转 jpg。

    Windows 上：uv pip install --python .venv/Scripts/python.exe pillow pillow-heif
    """
    dst = os.path.splitext(path)[0] + ".jpg"
    try:
        import pillow_heif  # noqa: F401
        from PIL import Image
        Image.open(path).convert("RGB").save(dst, quality=90)
        os.remove(path)
        return dst, None
    except Exception as e:  # noqa: BLE001
        return path, repr(e)


def main():
    ap = argparse.ArgumentParser(description="下载 QQ 记事图片并改写正文为本地路径")
    ap.add_argument("--src", default="qq_notes_raw.json")
    ap.add_argument("--out", default="qq_notes_local.json")
    ap.add_argument("--img-root", default="qq_notes_images")
    ap.add_argument("--cookie-file", default=os.environ.get("QQ_NOTE_COOKIE_FILE", "_cookie.txt"))
    ap.add_argument("--cookie", default=os.environ.get("QQ_NOTE_COOKIE", ""))
    ap.add_argument("--all", action="store_true", help="外站图片也一起下载")
    ap.add_argument("--retry-failed", action="store_true", help="只重试清单里失败的 URL")
    ap.add_argument("--fresh", action="store_true", help="忽略旧清单重新下载")
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 条带图记事（调试）")
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()

    cookie = a.cookie.strip()
    if not cookie and os.path.exists(a.cookie_file):
        cookie = open(a.cookie_file, encoding="utf-8").read().strip()

    img_root = a.img_root
    ext_dir = os.path.join(img_root, "_external")
    manifest_path = os.path.join(img_root, "_manifest.json")
    root_dir = os.path.dirname(os.path.abspath(a.src))

    data = json.load(open(a.src, encoding="utf-8"))
    items = data.get("items") or []

    only_note = not a.all

    # ---- 1) 收集任务 ----
    per_note, skipped_login, skipped_ext = [], [], 0
    if not a.retry_failed:
        for it in items:
            content = it.get("content") or ""
            todo = []
            for m in IMG_SRC.finditer(content):
                u = norm_url(m.group(2))
                if not u or u.startswith("data:"):
                    continue
                if needs_login(u):
                    skipped_login.append(u)
                    continue
                if only_note and not is_note_image(u):
                    skipped_ext += 1
                    continue
                todo.append((m.group(1), m.group(2), u, m.group(3)))
            if todo:
                per_note.append((it, todo))
        if a.limit:
            per_note = per_note[:a.limit]
        print("带图记事 %d 条 / 待下载引用 %d 处（跳过附件预览 %d、外站图 %d）"
              % (len(per_note), sum(len(t) for _, t in per_note), len(skipped_login), skipped_ext), flush=True)

    # ---- 2) 增量清单 ----
    manifest = {}
    if os.path.exists(manifest_path) and not a.fresh:
        try:
            manifest = json.load(open(manifest_path, encoding="utf-8"))
            print("复用清单 %d 条，已成功的不再下载" % len(manifest), flush=True)
        except Exception:  # noqa: BLE001
            manifest = {}

    def cached_ok(url):
        rec = manifest.get(url)
        if rec and rec.get("ok") and os.path.exists(os.path.join(root_dir, rec.get("path") or "")):
            return rec
        return None

    session = requests.Session()
    done = [0]

    def job(task):
        it, raw, url = task[0], task[2], task[3]
        native = is_note_image(url)
        dest = os.path.join(img_root, (it or {}).get("noteid") or "unknown") if native else ext_dir
        os.makedirs(dest, exist_ok=True)

        cached = cached_ok(url)
        if cached and not a.retry_failed:
            return cached

        blob, info = download(session, url, cookie, aggressive=a.retry_failed)
        if blob is None:
            rec = {"url": url, "ok": False, "size": 0, "type": info, "path": "", "native": native}
        else:
            ext = ext_from_query(url) or ext_from_path(url) or EXT_BY_TYPE.get(info, "") or sniff_ext(blob[:16])
            base = base_name(url, native)
            with _lock:
                fn, n = base + ext, 1
                while os.path.exists(os.path.join(dest, fn)):
                    n += 1
                    fn = "%s_%d%s" % (base, n, ext)
                path = os.path.join(dest, fn)
                with open(path, "wb") as f:
                    f.write(blob)
            if ext.lower() in (".heic", ".heif"):
                path, err = convert_heic(path)
                ext = os.path.splitext(path)[1]
                rec = {"url": url, "ok": True, "size": os.path.getsize(path),
                       "type": "image/jpeg" if not err else info,
                       "path": os.path.relpath(path, root_dir).replace("\\", "/"),
                       "native": native, "converted_from": "heic"}
                if err:
                    rec["convert_error"] = err
            else:
                rec = {"url": url, "ok": True, "size": len(blob), "type": info,
                       "path": os.path.relpath(path, root_dir).replace("\\", "/"), "native": native}
        with _lock:
            manifest[url] = rec
            done[0] += 1
            if done[0] % 50 == 0:
                print("  已处理 %d/%d" % (done[0], len(tasks)), flush=True)
        return rec

    if a.retry_failed:
        fails = [u for u, r in manifest.items() if not r.get("ok") and not needs_login(u)]
        tasks = [(None, None, None, u, None) for u in fails]
        print("重试失败项 %d 个" % len(tasks), flush=True)
    else:
        tasks = [(it, pre, raw, u, post) for it, todo in per_note for (pre, raw, u, post) in todo]

    results = []
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        for f in as_completed([ex.submit(job, t) for t in tasks]):
            results.append(f.result())

    # ---- 3) 回写正文（以清单为准，幂等：每次从原始 content 重建）----
    def repl(m):
        rec = manifest.get(norm_url(m.group(2)))
        return m.group(1) + rec["path"] + m.group(3) if (rec and rec.get("ok")) else m.group(0)

    changed, out_items = 0, []
    for it in items:
        content = it.get("content") or ""
        new_content = IMG_SRC.sub(repl, content)
        if new_content != content:
            changed += 1
        new_it = dict(it)
        new_it["content"] = new_content
        out_items.append(new_it)

    out = dict(data)
    out["items"] = out_items
    json.dump(out, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(manifest, open(manifest_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if skipped_login:
        json.dump(skipped_login, open(os.path.join(img_root, "_skipped_login.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)

    ok = sum(1 for r in manifest.values() if r.get("ok"))
    size = sum(r.get("size", 0) for r in manifest.values() if r.get("ok"))
    slots = sum(len(re.findall(r'src="%s/' % re.escape(os.path.basename(img_root)), it.get("content") or ""))
                for it in out_items)
    print("\n清单 %d/%d 个 URL 已本地化，共 %.1f MB" % (ok, len(manifest), size / 1048576.0))
    print("正文 %d 条记事、%d 处引用改为本地路径 -> %s" % (changed, slots, a.out))

    fail = [r for r in manifest.values() if not r.get("ok")]
    if fail:
        print("失败 %d 个（可 --retry-failed 再试），示例：" % len(fail))
        for r in fail[:5]:
            print("   ", r["type"], r["url"][:110])


if __name__ == "__main__":
    main()
