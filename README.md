# qq-notes-exporter

> 把 QQ 邮箱记事本里的 **全部记事 + 全部图片** 导出成一个能离线阅读的 Markdown 笔记库。

[![Python](https://img.shields.io/badge/python-3.8%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Skill](https://img.shields.io/badge/also%20a-Agent%20Skill-orange)](SKILL.md)

QQ 邮箱的「记事本」是一个被严重低估的宝藏：很多人十几年的技术笔记、待办、网址、口令、
半夜想到的一句话都存在里面。但它有两个致命问题：

1. **没有导出功能**（网页版只支持一条条看，或者复制粘贴）
2. **图片是外链**，记事里粘的图挂在 `iwx.mail.qq.com` 的临时 `notekey` 上，站点一改版就全裂

这个项目解决的就是这两件事。实测把 **815 条记事 / 2016-05 ~ 2026-03 / 1231 处图片引用**
完整搬到了一个本地文件夹里，`grep`、`Obsidian`、`Typora`、任何编辑器都能直接用。

---

## 它做了什么

```
QQ 邮箱记事本 (wx.mail.qq.com/webnote)
        │
        │ ①  export_notes.py   私有接口分页拉列表 + 并发拉正文
        ▼
  qq_notes_raw.json          ← 原始数据，永不修改（回滚基线）
        │
        │ ②  localize_images.py  下载正文里所有 <img>，改写为本地路径
        ▼
  qq_notes_images/           ← 记事自带图 + 外站复制图（分开存放）
  qq_notes_local.json
        │
        │ ③  to_markdown.py    HTML → Markdown，按 年/月 归档
        ▼
  qq_notes_md/YYYY/MM/*.md   ← 带 front matter，图片已指向本地文件
```

三步都支持独立运行和增量重跑；`run_pipeline.py` 可以一把梭。

### 跟"复制粘贴大法"的区别

| | 手动复制 | 本项目 |
|---|---|---|
| 815 条记事 | 一下午，且会漏 | 约 1 分钟 |
| 图片 | 全部丢失或留下死链 | 1203 张落地本地，116 MB |
| 时间线 | 无 | 按 `ctime` 落进 `YYYY/MM/` 目录 |
| 可重复 | 不可 | 幂等，随时补跑 |
| 可检索 | 不能 | `grep -rn "dubbo" qq_notes_md/` |

---

## 快速开始

```bash
git clone https://github.com/qingyuanLee/qq-notes-exporter.git
cd qq-notes-exporter
pip install -r requirements.txt
```

### 第 0 步：拿凭证（唯一的手工步骤，约 1 分钟）

1. 浏览器登录 <https://wx.mail.qq.com/>，进入「记事本」
2. `F12` → **Network** → 过滤 `webnote` → 随便点开一条记事
3. 找到 `webnote/read` 请求：
   - **Headers → Cookie**：整行复制（含 `skey`、`p_uin`、`p_skey`）
   - **Payload → `sid`**：单独复制这个值
4. 写进环境变量：

```powershell
# Windows PowerShell
$env:QQ_NOTE_SID    = "你的sid"
$env:QQ_NOTE_COOKIE = "整行cookie"
```

```bash
# macOS / Linux
export QQ_NOTE_SID=你的sid
export QQ_NOTE_COOKIE='整行cookie'
```

> Cookie 只存在环境变量或 `_cookie.txt`（已在 `.gitignore`）里，代码不会写盘、不会外发。
> 有效期一般几小时到几天，过期后重新复制即可，已下载的图片有清单缓存不会重下。

### 第 1 步：一键导出

```bash
python scripts/run_pipeline.py
```

输出最后会打印一份体检报告：

```
============================================================
体检报告
============================================================
记事总数      : 815
时间跨度      : 2016-05-17 ~ 2026-03-18
正文图引用(JSON): 本地 1339 处 / 仍为远程 281 处
图片清单      : 成功 1203 / 共 1283，116.4 MB
Markdown 文件 : 816 篇 -> ./qq_notes_md
Markdown 图片 : 共 1448 张，本地 1231 / 未本地化 217
本地图缺链    : 0 处
```

**唯一需要盯的指标是「本地图缺链 = 0」**。远程剩下的 217 处是外站死链和手机本地路径，属于不可恢复项。

### 第 2 步：打开看

用 Typora / Obsidian / VSCode 打开 `qq_notes_md/`，或者：

```bash
grep -rn "kafka" qq_notes_md/ | head
```

---

## 命令手册

三个脚本职责单一，都可以单独跑。

### `scripts/export_notes.py` —— 拉数据

```bash
python scripts/export_notes.py                    # -> qq_notes_raw.json
python scripts/export_notes.py --out data/raw.json --workers 8 --page-size 50
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `--sid` | `$QQ_NOTE_SID` | 会话 id |
| `--cookie` | `$QQ_NOTE_COOKIE` | Cookie 整行 |
| `--cookie-file` | `$QQ_NOTE_COOKIE_FILE` | 从文件读 cookie，避免进 shell 历史 |
| `--out` | `qq_notes_raw.json` | 输出路径 |
| `--page-size` | `50` | 每页条数，列表接口上限附近 |
| `--workers` | `8` | 拉正文的并发数，8 实测不触发风控 |

### `scripts/localize_images.py` —— 图片本地化

```bash
python scripts/localize_images.py                 # 只下记事本自带图
python scripts/localize_images.py --all            # 外站复制图一起下（推荐，真正离线）
python scripts/localize_images.py --retry-failed   # 只救失败项（换 Referer / 去水印参数）
python scripts/localize_images.py --limit 5        # 调试：只处理前 5 条带图记事
python scripts/localize_images.py --fresh          # 忽略旧清单重下
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `--src` / `--out` | `qq_notes_raw.json` / `qq_notes_local.json` | 输入不动，输出是副本 |
| `--img-root` | `qq_notes_images` | 图片根目录 |
| `--all` | off | 连外站（csdn / 知乎 / sohu）图片一起下 |
| `--retry-failed` | off | 用更激进的请求头重试失败 URL |
| `--workers` | `8` | 下载并发 |

输出 `_manifest.json`：`url → {ok, size, type, path, native}`，**整个流程的唯一事实来源**。
它让脚本可以增量、可重复、可只补失败项。

### `scripts/to_markdown.py` —— 生成 Markdown

```bash
python scripts/to_markdown.py                       # 用 raw，正文图片仍是远程 URL
python scripts/to_markdown.py --local --index        # 图片指向本地 + 生成 INDEX.md
python scripts/to_markdown.py --src a.json --out md --img-root imgs
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `--src` | 按 `--local` 自动选 | 输入 JSON |
| `--out` | `qq_notes_md` | 输出目录 |
| `--local` | off | 用 `qq_notes_local.json`，图片路径改成相对本地路径 |
| `--index` | off | 额外生成 `INDEX.md`（按年月分组的全量目录） |

生成的每篇结构：

```markdown
---
title: "一次线上 502 的排查记录"
date: 2020-11-03 22:41:10
category: 默认分类
star: false
noteid: _1024
---

# 一次线上 502 的排查记录
...正文，图片为 ![](../../../qq_notes_images/_1024/7991a0c3f2.jpg)
```

完整样例见 [`examples/sample-note.md`](examples/sample-note.md)。

### `scripts/run_pipeline.py` —— 一把梭

```bash
python scripts/run_pipeline.py                 # 全量：拉数据 + 全量图片 + md + 体检
python scripts/run_pipeline.py --note-only      # 只下记事自带图（快）
python scripts/run_pipeline.py --reuse-raw       # 跳过拉数据（只改了导出规则时）
python scripts/run_pipeline.py --workdir D:/notes
```

### `scripts/sanitize.py` —— 可选：脱敏

二次利用（写年度总结、喂给 AI、发博客）之前跑一遍，把手机号、邮箱、
身份证、`token=` 订阅链接、裸口令打码。

```bash
python scripts/sanitize.py --src qq_notes_local.json --out qq_notes_public.json
python scripts/sanitize.py --md qq_notes_md --out qq_notes_md_public
python scripts/sanitize.py --src qq_notes_local.json --dry-run
```

---

## 输出结构

```
<workdir>/
├── qq_notes_raw.json        原始数据（远程链接），备份基线
├── qq_notes_local.json      图片已本地化的副本
├── qq_notes_images/
│   ├── <noteid>/xxx.jpg     记事本自带的图
│   ├── _external/xxx.jpg    外站复制进来的图
│   ├── _manifest.json       url → 本地文件 清单
│   └── _skipped_login.json  需要登录态、注定取不到的附件预览图
└── qq_notes_md/
    ├── INDEX.md             全量索引（--index）
    └── 2019/03/xxx.md       按创建时间归档
```

---

## 作为 Agent Skill 使用

仓库根目录的 [`SKILL.md`](SKILL.md) 是一个标准的 Agent Skill 描述文件
（WorkBuddy / Claude Code 等支持 skill 的客户端可直接加载），包含：
触发条件、取凭证步骤、三步工作流、9 条踩坑清单、隐私边界、验收清单。

安装到 WorkBuddy（用户级）：

```bash
cp -r qq-notes-exporter ~/.workbuddy/skills/
```

之后直接说「把我的 QQ 记事本导成 markdown，图片一起下」就会命中这个 skill。

---

## 实现上最值得说的三件事

### 1. 清单驱动，而不是流程驱动

第一版是「下载一张、替换一处」，跑到一半失败就再也对不上账。
现在所有状态都在 `_manifest.json` 里，正文改写**每次都从 raw 重建**：

```python
def repl(m):
    rec = manifest.get(norm_url(m.group(2)))
    return m.group(1) + rec["path"] + m.group(3) if rec and rec.get("ok") else m.group(0)

new_content = IMG_SRC.sub(repl, content)
```

于是整个流程天然幂等 —— 跑 1 次和跑 10 次结果完全一样，中间断了补跑就行。

### 2. `&not` 不是 HTML 实体，别 unescape

记事本图片 URL 长这样：

```
https://iwx.mail.qq.com/note/viewfile?sid=...&notekey=xxx&name=1.jpg
```

`html.unescape()` 会把 `&not` 当成 ¬ 的实体，URL 变成 `¬ekey=xxx`，
服务端返回 `token not valid` —— **359 张图同时失效，报错完全看不出是编码问题**。

只还原真正需要的两种：

```python
u = raw.replace("&amp;", "&").replace("&quot;", '"')
```

### 3. 按属性替换，不要做字符串 replace

同一篇记事里常常同时存在 `//host/x.gif` 和 `https://host/x.gif`，
`content.replace()` 会把前者当成后者的子串，拼出 `https:qq_notes_images/...`。
必须用正则逐个 `<img src="...">` 处理。

更多坑（防盗链 403、假 200、`.heic`、括号截断 Markdown、分页终止条件）
见 [`references/pitfalls.md`](references/pitfalls.md)。

---

## 实测数据（815 条真实记事）

| 指标 | 数值 |
|---|---|
| 记事 | 815 条，2016-05-17 ~ 2026-03-18，504 个有记录的日期 |
| 图片 URL | 1283 个唯一链接 |
| 下载成功 | 1203 张 / 116.4 MB（93.8%） |
| 正文改写 | 1339 处引用，221 条记事带图 |
| Markdown | 815 篇，本地图链接 1231 处，缺链 0 |
| 耗时 | 拉数据 ~1min，图片 ~6min（8 线程），转换 ~3s |

失败 80 个的分布：51cto 反爬 567（23）、稀土掘金 502（14）、yiibai/csdn 404（12）、
搜狐 `p*.itc.cn` 403（约 20）、手机 `file://localhost/` 本地路径（2）。

---

## FAQ

**Q：支持导出「收藏 / 星标 / 分类」吗？**
星标和分类已经写进 front matter（`star`、`category`）。脚本只拉 `func=1` 的默认列表，
要按分类分别拉需改 `export_notes.py` 里的 `cataid`（接口见 `references/api.md`）。

**Q：报 `ret != 0` 或列表为空？**
Cookie / sid 过期。重新复制一次，`--reuse-raw` 之外的部分不用重跑（图片有清单缓存）。

**Q：图片下载失败一堆 403？**
先 `--retry-failed`（会换 Referer、去水印参数、切 http/https）。还不行就是对方站点删图或强反爬，
不可恢复。

**Q：能增量同步吗？**
`export_notes.py` 每次全量拉（记事本接口没有可靠的增量游标，815 条约 1 分钟，不值得优化）；
图片和 md 都是增量的，重复跑只补新增。

**Q：`.heic` 图片打不开？**
```bash
uv pip install --python .venv/Scripts/python.exe pillow pillow-heif
```
重跑 `localize_images.py` 会自动转 jpg 并更新清单。

**Q：能导出「记事」之外的邮件 / 附件吗？**
不能，本项目只处理 webnote（记事本）。邮件请用 IMAP。

---

## 隐私与合规

- **导出的内容是你自己的私人记录**：默认全在 `.gitignore` 里，不要 push 到公开仓库
- 需要备份/分享时先跑 `scripts/sanitize.py`，规则见 [`references/privacy.md`](references/privacy.md)
- 凭证只走环境变量 / `_cookie.txt`；提交前自检：
  ```bash
  grep -rIn -E "skey|p_skey|sid=|1[3-9][0-9]{9}" . --exclude-dir=.git
  ```
- 本项目调用的是网页版自身的接口，仅供导出**自己账号**的数据。请控制请求频率（默认 8 并发已很克制），
  不要用于批量采集他人数据。

---

## 目录

```
qq-notes-exporter/
├── SKILL.md                   Agent Skill 描述（可直接安装）
├── README.md                  本文
├── requirements.txt
├── scripts/
│   ├── export_notes.py        ① 拉列表 + 正文
│   ├── localize_images.py     ② 图片下载 + 链接改写
│   ├── to_markdown.py         ③ HTML → Markdown
│   ├── run_pipeline.py        一键三步 + 体检报告
│   └── sanitize.py            可选：脱敏
├── references/
│   ├── api.md                 webnote 接口字段与错误码
│   ├── pitfalls.md            10 个坑的完整复盘
│   └── privacy.md             脱敏正则与自检方法
└── examples/
    └── sample-note.md         导出结果样例
```

## License

[MIT](LICENSE) © 2026 qingyuanLee

---

> 这套流程的来龙去脉（为什么用清单驱动、`&not` 那个坑、隐私边界怎么划）写在博客里：
> [十年 815 条记事：把 QQ 邮箱记事本整个搬进 Markdown](https://qingyuanlee.github.io/2026/10/30/qq-notes-to-markdown/)

---

## ☕ 赞赏一下

这个项目是我利用业余时间一点点磨出来的。如果它帮你省下了时间、少踩了一个坑，**赏赐一块钱**，让我去买杯奶茶，可好？感谢您了 ~

<div align="center">
  <img src="./img/zhifubao.png" width="200" height="200" alt="支付宝收款码" />
  <img src="./img/wechat.png" width="200" height="200" alt="微信收款码" />
</div>

## 📖 更多智慧结晶

这些项目背后的设计思路、踩坑记录和完整复盘，我都写在 GitHub 博客 **[大猫赛博历险记](https://qingyuanlee.github.io/)** 里了。
如果这里的内容对你有启发，欢迎去博客继续逛，那里有更系统的沉淀，一起学习进步。

👉 https://qingyuanlee.github.io/
