# -*- coding: utf-8 -*-
"""一键跑完整条流水线：拉数据 -> 图片本地化 -> 导出 Markdown -> 打印体检报告。

凭证走环境变量（推荐）：
    Windows PowerShell:  $env:QQ_NOTE_SID="xxxx"; $env:QQ_NOTE_COOKIE="..."
    macOS / Linux:       export QQ_NOTE_SID=xxxx QQ_NOTE_COOKIE='...'

用法:
    python run_pipeline.py                       # 全量：记事图 + 外站图
    python run_pipeline.py --note-only           # 只下记事本自带图（快）
    python run_pipeline.py --reuse-raw           # 跳过拉数据，直接用已有 qq_notes_raw.json（改了导出规则时重跑）
    python run_pipeline.py --workdir D:/notes    # 自定义工作目录
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def run(args, workdir):
    print("\n$ python " + " ".join(args), flush=True)
    t0 = time.time()
    r = subprocess.run([sys.executable] + args, cwd=workdir)
    if r.returncode != 0:
        raise SystemExit("步骤失败（exit %d）: %s" % (r.returncode, " ".join(args)))
    print("  ✔ 用时 %.1fs" % (time.time() - t0), flush=True)


def report(workdir):
    raw_p = os.path.join(workdir, "qq_notes_raw.json")
    local_p = os.path.join(workdir, "qq_notes_local.json")
    md_root = os.path.join(workdir, "qq_notes_md")
    print("\n" + "=" * 60 + "\n体检报告\n" + "=" * 60)

    if os.path.exists(local_p):
        data = json.load(open(local_p, encoding="utf-8"))
        items = data["items"]
        ts = [i.get("ctime") or 0 for i in items if i.get("ctime")]
        if ts:
            print("记事总数      : %d" % len(items))
            print("时间跨度      : %s ~ %s"
                  % (time.strftime("%Y-%m-%d", time.localtime(min(ts))),
                     time.strftime("%Y-%m-%d", time.localtime(max(ts)))))
        remote = sum(len(re.findall(r'src="https?://', i.get("content") or "")) for i in items)
        local = sum(len(re.findall(r'src="qq_notes_images/', i.get("content") or "")) for i in items)
        print("正文图引用(JSON): 本地 %d 处 / 仍为远程 %d 处" % (local, remote))

    man = os.path.join(workdir, "qq_notes_images", "_manifest.json")
    if os.path.exists(man):
        m = json.load(open(man, encoding="utf-8"))
        ok = [r for r in m.values() if r.get("ok")]
        print("图片清单      : 成功 %d / 共 %d，%.1f MB"
              % (len(ok), len(m), sum(r.get("size", 0) for r in ok) / 1048576.0))

    miss, remote_links, total_links, n_md = [], 0, 0, 0
    if os.path.isdir(md_root):
        for root, _, files in os.walk(md_root):
            for f in files:
                if not f.endswith(".md"):
                    continue
                n_md += 1
                p = os.path.join(root, f)
                for m in re.finditer(r'!\[[^\]]*\]\(([^)]+)\)', open(p, encoding="utf-8").read()):
                    u = m.group(1)
                    total_links += 1
                    if u.startswith(("http://", "https://", "//", "file://", "data:")):
                        remote_links += 1          # 没本地化（外站死链 / 手机本地路径 / 协议相对）
                        continue
                    if not os.path.exists(os.path.normpath(os.path.join(root, u.replace("%20", " ")))):
                        miss.append((f, u))
    print("Markdown 文件 : %d 篇 -> %s" % (n_md, md_root))
    print("Markdown 图片 : 共 %d 张，本地 %d / 未本地化 %d" % (total_links, total_links - remote_links, remote_links))
    print("本地图缺链    : %d 处%s" % (len(miss), "" if not miss else "  ← 必须为 0，检查 --img-root 与相对路径"))
    for f, u in miss[:5]:
        print("    %s: %s" % (f, u[:80]))


def main():
    ap = argparse.ArgumentParser(description="QQ 记事本 -> Markdown 全流程")
    ap.add_argument("--workdir", default=".")
    ap.add_argument("--note-only", action="store_true")
    ap.add_argument("--reuse-raw", action="store_true")
    ap.add_argument("--retry-failed", action="store_true")
    ap.add_argument("--no-index", action="store_true")
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()

    workdir = os.path.abspath(a.workdir)
    os.makedirs(workdir, exist_ok=True)

    if not a.reuse_raw:
        if not os.environ.get("QQ_NOTE_SID"):
            raise SystemExit("缺少 QQ_NOTE_SID；只想重跑导出可用 --reuse-raw")
        run([os.path.join(HERE, "export_notes.py"), "--workers", str(a.workers)], workdir)

    img_args = [os.path.join(HERE, "localize_images.py"), "--workers", str(a.workers)]
    if not a.note_only:
        img_args.append("--all")
    if a.retry_failed:
        img_args.append("--retry-failed")
    run(img_args, workdir)

    md_args = [os.path.join(HERE, "to_markdown.py"), "--local"]
    if not a.no_index:
        md_args.append("--index")
    run(md_args, workdir)

    report(workdir)
    print("\n完成。用 Typora / Obsidian / VSCode 打开 %s 即可看图阅读。" % os.path.join(workdir, "qq_notes_md"))


if __name__ == "__main__":
    main()
