# -*- coding: utf-8 -*-
"""Step 3/3 —— 把记事 JSON 转成按 年/月 归档的 Markdown，附带 YAML front matter。

输入: qq_notes_raw.json（远程图片链接）或 qq_notes_local.json（本地图片路径，--local）
输出: qq_notes_md/YYYY/MM/<标题>.md，可选 qq_notes_md/INDEX.md 索引

用法:
    python to_markdown.py                     # 用 raw，正文图片仍是远程 URL
    python to_markdown.py --local             # 用 local，图片指向本地文件（Typora/Obsidian 直接看图）
    python to_markdown.py --local --index     # 额外生成 INDEX.md 目录
    python to_markdown.py --src data/raw.json --out md --img-root qq_notes_images
"""
import argparse
import json
import os
import re
import time
from html.parser import HTMLParser

# Windows / macOS / Linux 全平台的非法文件名字符
ILLEGAL = re.compile(r'[\\/:*?"<>|\r\n\t()\[\]]')


def safe_name(s, maxlen=80):
    s = ILLEGAL.sub(" ", (s or "untitled")).strip()
    s = re.sub(r"\s+", " ", s)
    if len(s) > maxlen:
        s = s[:maxlen].rstrip()
    return s or "untitled"


class MDConverter(HTMLParser):
    """极简 HTML -> Markdown，覆盖 CSDN 风格笔记常见标签。

    不做完整的 HTML 解析是刻意的：记事正文是富文本粘贴产物，标签集合很窄
    （p/br/h1-h6/ul/ol/li/strong/em/pre/code/a/img/blockquote/hr/table），
    手写状态机比引入 html2text 更可控，也不会把中文标点吃掉。
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.list_stack = []
        self.li_idx = 0
        self.in_pre = False
        self.a_href = None
        self.a_buf = []
        self.skip_depth = 0

    def _flush(self):
        if self.out and not self.out[-1].endswith("\n"):
            self.out.append("\n")

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style"):
            self.skip_depth += 1
            return
        if self.skip_depth:
            return
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._flush()
            # 记事里的 h1 通常是标题本身，降一级避免和 front matter 后的 # 标题打架
            level = min(int(tag[1]) + 1, 6) if int(tag[1]) == 1 else int(tag[1])
            self.out.append("\n" + "#" * level + " ")
        elif tag == "p":
            self._flush()
            self.out.append("")
        elif tag == "br":
            self.out.append("  \n")
        elif tag == "pre":
            self.in_pre = True
            self.out.append("\n```\n")
        elif tag in ("ul", "ol"):
            self._flush()
            self.list_stack.append(tag)
            self.li_idx = 0
        elif tag == "li":
            self._flush()
            indent = "  " * (len(self.list_stack) - 1)
            if self.list_stack and self.list_stack[-1] == "ol":
                self.li_idx += 1
                self.out.append(indent + "%d. " % self.li_idx)
            else:
                self.out.append(indent + "- ")
        elif tag in ("strong", "b"):
            self.out.append("**")
        elif tag in ("em", "i"):
            self.out.append("*")
        elif tag == "blockquote":
            self._flush()
            self.out.append("> ")
        elif tag == "hr":
            self._flush()
            self.out.append("\n---\n")
        elif tag == "img":
            src = a.get("src") or a.get("data-src") or ""
            alt = a.get("alt", "")
            if src:
                self.out.append("\n![%s](%s)\n" % (alt, src))
        elif tag == "a":
            self.a_href = a.get("href", "")
            self.a_buf = []
        elif tag in ("td", "th"):
            self.out.append("| ")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip_depth = max(0, self.skip_depth - 1)
            return
        if self.skip_depth:
            return
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6", "p", "ul", "ol", "blockquote"):
            self._flush()
            self.out.append("\n")
            if tag in ("ul", "ol") and self.list_stack:
                self.list_stack.pop()
                self.li_idx = 0
        elif tag == "pre":
            self.in_pre = False
            self.out.append("\n```\n")
        elif tag in ("strong", "b"):
            self.out.append("**")
        elif tag in ("em", "i"):
            self.out.append("*")
        elif tag == "a":
            text = "".join(self.a_buf).strip()
            href = self.a_href or ""
            # 记事里常见 <a href><img src></a>：图片已经单独输出成 ![](src)，
            # 再套一层 [![](src)](href) 会被 Markdown 解析器截断，直接保留图片
            if "![" in text:
                self.out.append(text)
            elif href and href != text:
                self.out.append("[%s](%s)" % (text, href))
            else:
                self.out.append(text)
            self.a_href, self.a_buf = None, []
        elif tag in ("td", "th"):
            self.out.append(" ")

    def handle_data(self, data):
        if self.skip_depth:
            return
        if self.in_pre:
            self.out.append(data)
            return
        t = re.sub(r"\s+", " ", data)
        if self.a_href is not None:
            self.a_buf.append(t)
        self.out.append(t)

    def markdown(self):
        text = "".join(self.out)
        text = re.sub(r"[ \t]+\n", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip() + "\n"


def html_to_md(html):
    c = MDConverter()
    try:
        c.feed(html or "")
        c.close()
        return c.markdown()
    except Exception:  # noqa: BLE001  兜底：粗暴去标签，至少不丢字
        txt = re.sub(r"<br\s*/?>", "\n", html or "", flags=re.I)
        txt = re.sub(r"</p>", "\n\n", txt, flags=re.I)
        return re.sub(r"<[^>]+>", "", txt).strip() + "\n"


def main():
    ap = argparse.ArgumentParser(description="QQ 记事 JSON -> 年/月 归档 Markdown")
    ap.add_argument("--src", default="")
    ap.add_argument("--out", default="qq_notes_md")
    ap.add_argument("--img-root", default="qq_notes_images")
    ap.add_argument("--local", action="store_true", help="用 qq_notes_local.json，图片指向本地文件")
    ap.add_argument("--index", action="store_true", help="额外生成 INDEX.md 索引")
    a = ap.parse_args()

    src = a.src or ("qq_notes_local.json" if a.local else "qq_notes_raw.json")
    base = os.path.dirname(os.path.abspath(src))
    data = json.load(open(src, encoding="utf-8"))
    items = data.get("items") or []
    os.makedirs(a.out, exist_ok=True)

    # 注意：替换发生在 HTML -> Markdown 之后，此时图片长这样 ![alt](qq_notes_images/xx.jpg)
    src_img_prefix = '](%s/' % a.img_root
    written, seen, rows = 0, {}, []

    for it in items:
        ts = it.get("ctime") or it.get("utime") or int(time.time())
        t = time.localtime(ts)
        year, month = time.strftime("%Y", t), time.strftime("%m", t)
        subj = (it.get("subject") or "untitled").strip()
        fname = safe_name(subj)
        key = (year, month, fname)
        if key in seen:
            seen[key] += 1
            fname = "%s (%d)" % (fname, seen[key])
        else:
            seen[key] = 1

        out_dir = os.path.join(a.out, year, month)
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, fname + ".md")

        body = html_to_md(it.get("content", ""))
        if a.local:
            # JSON 里的路径相对 src 所在目录；markdown 在 out/YYYY/MM/ 下，按实际深度算前缀
            rel = os.path.relpath(base, os.path.abspath(out_dir)).replace("\\", "/")
            body = body.replace(src_img_prefix, '](%s/%s/' % (rel, a.img_root))

        front = [
            "---",
            'title: "%s"' % subj.replace('"', '\\"'),
            "date: %s" % time.strftime("%Y-%m-%d %H:%M:%S", t),
            "category: %s" % it.get("cata_name", ""),
            "star: %s" % ("true" if it.get("is_star") else "false"),
            "noteid: %s" % it.get("noteid", ""),
            "---",
            "",
            "# %s" % subj,
            "",
        ]
        with open(out_path, "w", encoding="utf-8") as f:
            f.write("\n".join(front) + body)
        written += 1
        rows.append((year, month, subj, os.path.relpath(out_path, a.out).replace("\\", "/")))

    if a.index:
        lines = ["# QQ 记事本导出索引", "", "共 %d 条记事。" % written, ""]
        cur = None
        for year, month, subj, rel in rows:
            if (year, month) != cur:
                cur = (year, month)
                lines += ["", "## %s-%s" % cur, ""]
            lines.append("- [%s](%s)" % (subj, rel.replace(" ", "%20")))
        open(os.path.join(a.out, "INDEX.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
        print("索引 -> %s" % os.path.join(a.out, "INDEX.md"))

    years = sorted({r[0] for r in rows})
    print("写出 %d 篇 Markdown -> %s/（覆盖 %d 个年份: %s）" % (written, a.out, len(years), ", ".join(years)))


if __name__ == "__main__":
    main()
