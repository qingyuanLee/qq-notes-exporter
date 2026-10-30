# -*- coding: utf-8 -*-
"""可选步骤 —— 把导出结果里的敏感信息打码，供二次利用（年度总结 / 喂给 AI / 写博客）。

只处理「文本节点」，不碰 URL、不碰 HTML 属性、不碰代码块里的路径，
避免把 www.example.com 也打成 a***@qq.com。

用法:
    python sanitize.py --src qq_notes_local.json --out qq_notes_public.json
    python sanitize.py --md qq_notes_md --out qq_notes_md_public
    python sanitize.py --src data.json --dry-run      # 只统计会命中多少处
"""
import argparse
import json
import os
import re

PHONE = re.compile(r'(?<!\d)1[3-9]\d{9}(?!\d)')
EMAIL = re.compile(r'[\w.+-]+@[\w-]+\.[\w.]+')
IDCARD = re.compile(r'(?<!\d)\d{17}[\dXx](?!\d)')
LONGNUM = re.compile(r'(?<!\d)\d{15,}(?!\d)')
TOKEN = re.compile(r'(?i)((?:token|secret|access_key|password|passwd|pwd|授权码|密码)\s*[=:：]\s*)(\S+)')
SUBURL = re.compile(r'https?://[^\s"\'<>]*(?:subscribe|token=|auth=)[^\s"\'<>]*')
# markdown 链接目标（含 ![]() 图片），用于同步改名后的文件名
LINK = re.compile(r'\]\(([^)\s]+)\)')
LINK_FULL = re.compile(r'(!?\[)([^\]]*)(\]\()([^)\s]*)(\))')

CRED_CTX = re.compile(r'密码|口令|授权码|账号|帐号|用户|wifi|wi-fi|token|secret', re.I)
CRED_MARK = "（账号/凭据类信息，已省略）"


def mask_phone(m):
    s = m.group(0)
    return s[:3] + "****" + s[-4:]


def mask_email(m):
    s = m.group(0)
    name, domain = s.split("@", 1)
    return (name[:1] + "***@" + domain) if name else s


def mask_token(m):
    return m.group(1) + "***"


def is_cred(text):
    t = (text or "").strip()
    if not t or len(t) > 64 or re.search(r"\s", t):
        return False
    has_sym = bool(re.search(r'[-_.@#$%^&*+=!~]', t))
    has_dig = bool(re.search(r'\d', t))
    has_alpha = bool(re.search(r'[A-Za-z]', t))
    if has_sym and has_dig and has_alpha and len(t) >= 8:
        return True
    return False


def sanitize_text(s, subject="", stats=None):
    """对一段纯文本做打码，返回 (新文本, 命中数)。"""
    if not s:
        return s, 0
    n = 0
    for rx, fn in ((IDCARD, lambda m: "*****************"),
                   (PHONE, mask_phone),
                   (EMAIL, mask_email),
                   (LONGNUM, lambda m: m.group(0)[:4] + "*" * (len(m.group(0)) - 8) + m.group(0)[-4:]),
                   (SUBURL, lambda m: "[订阅链接已省略]"),
                   (TOKEN, mask_token)):
        s, k = rx.subn(fn, s)
        n += k
    if CRED_CTX.search(subject or "") and is_cred(s):
        s, n = CRED_MARK, n + 1
    return s, n


def fix_links(line):
    """正文打码后，链接文字与本地文件名都要同步改；文件名还要清掉 Windows 非法字符。"""
    def fn(m):
        text = sanitize_text(m.group(2))[0]
        target = m.group(4)
        if not target.startswith(("http://", "https://", "//", "#", "data:", "file:", "mailto:")):
            target = "/".join(safe_component(p) for p in target.split("/"))
        return m.group(1) + text + m.group(3) + target + m.group(5)
    return LINK_FULL.sub(fn, line)


WIN_ILLEGAL = re.compile(r'[\\/:*?"<>|]')


def safe_component(s):
    """打码后的文件名：* 等字符在 Windows 上非法，统一换成 _。"""
    return WIN_ILLEGAL.sub("_", sanitize_text(s)[0])


def sanitize_html(html, subject=""):
    """按标签切分，只处理标签外的文本，避免破坏 src/href。"""
    parts = re.split(r'(<[^>]+>)', html or "")
    total = 0
    for i, p in enumerate(parts):
        if p.startswith("<"):
            continue
        parts[i], n = sanitize_text(p, subject)
        total += n
    return "".join(parts), total


def do_json(src, out, dry):
    data = json.load(open(src, encoding="utf-8"))
    total, touched = 0, 0
    for it in data.get("items") or []:
        subj = it.get("subject") or ""
        new, n = sanitize_html(it.get("content") or "", subj)
        if n:
            touched += 1
            total += n
            it["content"] = new
        new_subj, k = sanitize_text(subj, "")
        if k:
            it["subject"] = new_subj
            total += k
    if dry:
        print("[dry-run] %d 条记事、%d 处命中（未写文件）" % (touched, total))
        return
    json.dump(data, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("%d 条记事、%d 处脱敏 -> %s" % (touched, total, out))


def do_md(src_dir, out_dir, dry):
    total, files = 0, 0
    for root, _, names in os.walk(src_dir):
        for nm in names:
            if not nm.endswith(".md"):
                continue
            p = os.path.join(root, nm)
            lines = open(p, encoding="utf-8").read().split("\n")
            hit = 0
            in_fence = False
            for i, ln in enumerate(lines):
                if ln.strip().startswith("```"):
                    in_fence = not in_fence
                if in_fence:
                    continue
                # 链接（含图片）：文字打码 + 本地目标改名；其余片段直接打码
                pieces, pos = [], 0
                for m in LINK_FULL.finditer(ln):
                    pre, k = sanitize_text(ln[pos:m.start()])
                    hit += k
                    pieces.append(pre)
                    pieces.append(fix_links(m.group(0)))
                    text_hit = sanitize_text(m.group(2))[0] != m.group(2)
                    hit += 1 if text_hit else 0
                    pos = m.end()
                tail, k = sanitize_text(ln[pos:])
                hit += k
                pieces.append(tail)
                lines[i] = "".join(pieces)
            if hit:
                files += 1
                total += hit
            if not dry:
                # 文件名/目录名本身也可能带手机号或邮箱（标题里就有），一并打码
                rel = os.path.relpath(p, src_dir)
                safe = [safe_component(x) for x in rel.split(os.sep)]
                dst = os.path.join(out_dir, *safe)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                open(dst, "w", encoding="utf-8").write("\n".join(lines))
    print("%s%d 个文件、%d 处脱敏%s" % ("[dry-run] " if dry else "", files, total,
                                      "" if dry else " -> " + out_dir))


def main():
    ap = argparse.ArgumentParser(description="导出结果脱敏")
    ap.add_argument("--src")
    ap.add_argument("--out")
    ap.add_argument("--md", help="处理 md 目录")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if a.md:
        do_md(a.md, a.out or (a.md + "_public"), a.dry_run)
    elif a.src:
        do_json(a.src, a.out or "qq_notes_public.json", a.dry_run)
    else:
        raise SystemExit("给 --src（JSON）或 --md（目录）")


if __name__ == "__main__":
    main()
