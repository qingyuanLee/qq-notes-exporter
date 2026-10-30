---
name: qq-notes-exporter
description: "把 QQ 邮箱记事本（wx.mail.qq.com/webnote）里的全部记事与图片，完整导出为可离线阅读的 Markdown 文件夹。三步流水线：私有接口拉列表+正文 -> 下载正文所有图片（记事本自带图 + 外站复制图）并改写链接 -> 按 年/月 归档成带 front matter 的 md。当用户要求『导出QQ记事本』『QQ邮箱记事导出markdown』『把qq记事本连图片一起备份』『把 qq note 导成 md/obsidian 笔记』『QQ记事本图片下载失败/图片链接本地化』时使用。"
---

# QQ 邮箱记事本 → Markdown（含图片本地化）

把 QQ 邮箱「记事本」里的全部内容导出成一份**能离线看图**的 Markdown 笔记库。
本 skill 沉淀自 2026-10 一次真实迁移：815 条记事 / 2016-05 ~ 2026-03 / 1283 个图片 URL /
1203 张落地（116 MB）/ 221 条记事带图，最终产出一个可直接丢进 Typora、Obsidian、VSCode 的目录树。

## 触发条件

- 「把我的 QQ 记事本导出来」「QQ 邮箱记事备份成 markdown」
- 「记事里的图片要一起下下来」「图片链接换成本地路径，不然过两年全挂」
- 「导出的 md 在 Obsidian 里看不了图 / 图片全裂了」
- 需要把多年散记事按时间线整理成可检索的知识库

## 前置依赖

- Python 3.8+，`pip install requests`（`.heic` 转换另需 `pillow pillow-heif`）
- 一个**已登录**的 QQ 邮箱网页版会话（Chrome / Edge 均可）
- 无需任何第三方 API key —— 走的是网页版自己的 webnote 接口

## 第 0 步：拿到 SID 与 Cookie（唯一的手工步骤）

1. 浏览器登录 <https://wx.mail.qq.com/>，点开「记事本」
2. F12 → Network → 过滤 `webnote` → 随便点一条记事，找到 `webnote/read` 或 `webnote/list` 请求
3. **Headers → Request Headers → Cookie**：整行复制（含 `skey`、`p_uin`、`p_skey` 等）
4. **Payload → Form Data → `sid`**：单独复制这个值

存成环境变量（**不要写进仓库、不要贴进聊天记录**）：

```powershell
# Windows PowerShell
$env:QQ_NOTE_SID   = "你的sid"
$env:QQ_NOTE_COOKIE = "整行cookie"
```
```bash
# macOS / Linux
export QQ_NOTE_SID=你的sid
export QQ_NOTE_COOKIE='整行cookie'
```

也可以把 cookie 单独存成一行文本文件 `_cookie.txt`（已在 `.gitignore` 里），
`localize_images.py` 会自动读取；下载图片只需要 cookie，不需要 sid。

> Cookie 有效期通常几小时到几天。`export_notes.py` 报 `ret != 0` 或列表为空，
> 九成是 cookie 过期，重新复制一次即可，已下载的图片有清单缓存不会重下。

## 第 1 步：拉全量记事

```bash
python scripts/export_notes.py --out qq_notes_raw.json
```

`POST /webnote/list`（`func=1, sort_field=1, sort_direction=2`）分页拿元数据，
再并发 `POST /webnote/read` 拿 `content`（HTML 片段）。产出：

```json
{"total": 815, "items": [{"noteid": "...", "subject": "...", "ctime": 1462...,
                          "cata_name": "默认分类", "is_star": 0, "content": "<p>..."}]}
```

**要点**：每次请求都带一个 `r = 毫秒时间戳 + 5 位随机数` 的参数，缺了会偶发返回空 body；
终止条件用「本页不足 page_size」，不要只信 `total_affected_count`（它有时只在首页给出）。

## 第 2 步：图片本地化（本 skill 的核心价值）

```bash
python scripts/localize_images.py --all          # --all = 连外站复制的图一起下
python scripts/localize_images.py --retry-failed # 只救失败的（换 Referer / 去水印参数）
```

做三件事：

1. 用 `re` 找出正文里每个 `<img src="...">`，按域名分类
2. 并发下载，**不修改** `qq_notes_raw.json`，改写后的副本写到 `qq_notes_local.json`
3. 以 `_manifest.json`（url → 本地路径 / 大小 / 状态）为唯一事实来源回写正文，
   可重复执行、可增量、可只重试失败项

两类图分开放，日后清理互不影响：

```
qq_notes_images/
├── <noteid>/xxx.jpg      记事本自带（iwx.mail.qq.com/note/viewfile?...&notekey=...）
├── _external/xxx.jpg     外站复制图（csdn / 知乎 / sohu / 博客园 ...）
├── _manifest.json        url -> {ok, size, type, path, native}
└── _skipped_login.json   需要登录态、注定下不来的附件预览图
```

## 第 3 步：导出 Markdown

```bash
python scripts/to_markdown.py --local --index
```

输出 `qq_notes_md/YYYY/MM/<标题>.md`，每篇带 front matter：

```markdown
---
title: "某天记的事"
date: 2019-03-14 21:07:33
category: 默认分类
star: false
noteid: xxxxx
---

# 某天记的事
...正文（图片已指向 ../../../qq_notes_images/...）
```

`--local` 会按**实际目录深度**算相对路径（`os.path.relpath`），不写死 `../../../`；
`--index` 额外生成 `qq_notes_md/INDEX.md`，按年月分组的全量目录。

## 一键跑完

```bash
python scripts/run_pipeline.py            # 拉数据 + 全量图片 + 导出 md + 体检报告
python scripts/run_pipeline.py --reuse-raw # 只改了导出规则时，跳过拉数据
```

体检报告会打印：记事总数、时间跨度、本地/远程图片引用数、图片体积、md 篇数、
**本地图缺链数**（应为 0）。

## 输出目录全景

```
<workdir>/
├── qq_notes_raw.json      原始数据（远程链接，永远不改，出问题回滚用）
├── qq_notes_local.json    图片已本地化的副本
├── qq_notes_images/       图片 + 清单
└── qq_notes_md/           YYYY/MM/*.md + INDEX.md
```

## 踩坑清单（都是实测撞出来的，别重走一遍）

| 坑 | 症状 | 正确做法 |
|---|---|---|
| `html.unescape()` 处理图片 URL | 全部 401 / `token not valid` | `&notekey=` 里的 `&not` 会被当成实体转成 `¬`。**只替换 `&amp;`** |
| 用 `content.replace(url, path)` 替换 | 拼出 `https:qq_notes_images/...` | 同篇里 `//host/x.gif` 是 `https://host/x.gif` 的子串。改用 `re.sub` 按 `src` 属性逐处替换 |
| 文件名带括号 | Markdown 图片语法被截断 | `safe_name` 的非法字符集必须包含 `()` 和 `[]`，重名用 `_2` 后缀 |
| 附件预览图 | 返回 200 但 body 为空 | `wx.mail.qq.com/attach/preview` 绑定登录会话，过期即失效，直接跳过并记入 `_skipped_login.json` |
| 防盗链 403 / OSS 567 | 部分外站图下不来 | 依次试 无 Referer → 站点根 Referer → 去掉 query 水印参数 → http↔https（`--retry-failed`） |
| 反爬返回 200 | 存成 .jpg 其实是 HTML | 除了状态码还要看 `Content-Type`，`text/html`、`application/json` 一律判失败 |
| iPhone `.heic` | 阅读器打不开 | `pillow + pillow-heif` 转 jpg（`uv pip install --python .venv/Scripts/python.exe pillow pillow-heif`） |
| 记事标题里的 `/ : * ? " < > \|` | Windows 建文件直接报错 | 统一替换为空格，同时截断到 80 字符 |
| 分页终止 | 只拿到第一页就停 | 终止条件用「本页数量 < page_size」，`total` 只作参考 |

## 隐私边界（务必执行）

- Cookie / sid **只走环境变量或 `_cookie.txt`**，`.gitignore` 必须包含 `_cookie.txt`、`*.json` 数据文件
- 导出结果含个人多年生活记录：**不要 push 到公开仓库**，本地或私有库留存
- 若要二次利用（比如生成年度纪实、写进博客），先过一遍脱敏：手机号、邮箱、账号口令、
  身份证、公司内部系统名 —— 脱敏规则见 `references/privacy.md`
- 记事里出现过的明文口令建议顺手改掉（它已经在腾讯服务器上躺了很多年）

## 验收清单

- [ ] `qq_notes_raw.json` 条数与网页版记事总数一致
- [ ] `_manifest.json` 成功率 > 90%（外站死链不可控，记事本自带图应接近 100%）
- [ ] 体检报告「本地图缺链」= 0
- [ ] 随机抽 3 篇 md 在 Typora / Obsidian 里能正常显示图片
- [ ] `git status` 里没有任何 `*_cookie*` 或 `qq_notes_*.json`

## 参考

- `references/api.md` —— webnote 接口字段、返回结构、错误码
- `references/pitfalls.md` —— 踩坑的完整复盘（含失败 URL 分布统计）
- `references/privacy.md` —— 脱敏正则与检查脚本
