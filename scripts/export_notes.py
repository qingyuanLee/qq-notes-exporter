# -*- coding: utf-8 -*-
"""Step 1/3 —— 从 QQ 邮箱记事本拉取全部记事（列表 + 正文），落盘为 raw JSON。

接口是 wx.mail.qq.com 的 webnote 私有接口，靠浏览器 Cookie + sid 鉴权：
    POST /webnote/list   (分页拿 noteid / subject / ctime / cata_name)
    POST /webnote/read   (按 noteid 拿 content，HTML 片段)

用法:
    export QQ_NOTE_SID=xxxx QQ_NOTE_COOKIE='...' (Windows: set / PowerShell: $env:)
    python export_notes.py                       # -> qq_notes_raw.json
    python export_notes.py --out data/raw.json --workers 8 --page-size 50
"""
import argparse
import json
import os
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

BASE = "https://wx.mail.qq.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
_lock = threading.Lock()


class QQNoteClient:
    def __init__(self, sid, cookie, timeout=30, retries=3):
        self.sid = sid
        self.cookie = cookie
        self.timeout = timeout
        self.retries = retries
        self.session = requests.Session()
        self.headers = {
            "User-Agent": UA,
            "Referer": "https://wx.mail.qq.com/",
            "Content-Type": "application/x-www-form-urlencoded",
            "Cookie": cookie,
        }

    @staticmethod
    def _r():
        # 前端会带一个「时间戳 + 随机数」的防缓存参数，缺了偶发返回空
        return str(int(time.time() * 1000)) + str(random.randint(10000, 99999))

    def post(self, cgi, params):
        body = {"sid": self.sid, "r": self._r(), "language": "zh"}
        body.update(params)
        last = None
        for i in range(self.retries):
            try:
                r = self.session.post(BASE + cgi, data=body, headers=self.headers, timeout=self.timeout)
                j = r.json()
                if j.get("head", {}).get("ret") == 0 and j.get("body") is not None:
                    return j["body"]
                last = j
            except Exception as e:  # noqa: BLE001
                last = e
            time.sleep(1 + i)
        raise RuntimeError("api failed: %s -> %r" % (cgi, last))

    def list_page(self, page, page_size=50):
        body = self.post("/webnote/list", {
            "func": 1,
            "page_now": page,
            "page_size": page_size,
            "sort_direction": 2,   # 2 = 倒序
            "sort_field": 1,       # 1 = 按创建时间
        })
        return body.get("infos") or [], body.get("total_affected_count", 0)

    def read(self, noteid):
        body = self.post("/webnote/read", {"noteid": noteid})
        lst = body.get("list") or []
        return lst[0] if lst else None


def fetch(sid, cookie, out, page_size=50, workers=8):
    cli = QQNoteClient(sid, cookie)

    infos, total, page = [], None, 0
    while True:
        batch, total = cli.list_page(page, page_size)
        infos.extend(batch)
        print("page %d: +%d, collected=%d / total=%s" % (page, len(batch), len(infos), total), flush=True)
        if len(batch) < page_size:
            break
        page += 1
        if page > 500:                      # 防御性上限
            print("warning: page limit reached", flush=True)
            break

    noteids = [it["noteid"] for it in infos]
    details = {}

    def work(nid):
        for a in range(3):
            try:
                return nid, cli.read(nid)
            except Exception as e:  # noqa: BLE001
                if a == 2:
                    return nid, {"error": str(e)}
                time.sleep(1 + a)

    done = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(work, nid): nid for nid in noteids}
        for fut in as_completed(futs):
            nid, d = fut.result()
            details[nid] = d or {}
            with _lock:
                done += 1
                if done % 100 == 0:
                    print("detail %d/%d" % (done, len(noteids)), flush=True)

    items = []
    for it in infos:
        d = details.get(it["noteid"]) or {}
        merged = dict(it)
        merged["content"] = d.get("content", "")
        merged["fetch_error"] = "error" in d
        items.append(merged)

    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"total": total, "fetched_at": int(time.time()), "items": items},
                  f, ensure_ascii=False, indent=1)

    n_err = sum(1 for i in items if i["fetch_error"])
    n_img = sum(1 for i in items if "<img" in (i.get("content") or "").lower())
    print("\nsaved %d notes -> %s (errors=%d, with-image=%d)" % (len(items), out, n_err, n_img))


def main():
    ap = argparse.ArgumentParser(description="导出 QQ 邮箱记事本全部记事为 JSON")
    ap.add_argument("--sid", default=os.environ.get("QQ_NOTE_SID", ""))
    ap.add_argument("--cookie", default=os.environ.get("QQ_NOTE_COOKIE", ""))
    ap.add_argument("--cookie-file", default=os.environ.get("QQ_NOTE_COOKIE_FILE", ""),
                    help="从文件读 Cookie（一行，避免命令行历史泄露）")
    ap.add_argument("--out", default="qq_notes_raw.json")
    ap.add_argument("--page-size", type=int, default=50)
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()

    cookie = a.cookie.strip()
    if not cookie and a.cookie_file and os.path.exists(a.cookie_file):
        cookie = open(a.cookie_file, encoding="utf-8").read().strip()
    if not a.sid or not cookie:
        raise SystemExit("缺少凭证：设置 QQ_NOTE_SID / QQ_NOTE_COOKIE，或用 --cookie-file 指定 cookie 文件")
    fetch(a.sid, cookie, a.out, a.page_size, a.workers)


if __name__ == "__main__":
    main()
