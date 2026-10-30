# webnote 接口说明（wx.mail.qq.com）

网页版记事本用的私有接口，**没有官方文档**，以下全部由抓包 + 实测得出（2026-10 验证有效）。
它属于网页版内部协议，可能随版本变化；脚本里所有路径都集中在 `BASE` 常量，改起来只改一处。

## 通用约定

- 域名：`https://wx.mail.qq.com`
- 方法：`POST`，`Content-Type: application/x-www-form-urlencoded`
- 公共表单字段：

| 字段 | 值 | 说明 |
|---|---|---|
| `sid` | 会话 id | 从浏览器请求里复制，过期即失效 |
| `r` | `毫秒时间戳 + 5 位随机数` | 防缓存；缺失时偶发返回空 body |
| `language` | `zh` | 界面语言，影响返回文案不影响结构 |

- 鉴权只靠请求头 `Cookie`（`skey` / `p_uin` / `p_skey` 那串）。
- 统一返回结构：`{"head": {"ret": 0, ...}, "body": {...}}`，`ret == 0` 且 `body` 非空才算成功。

## POST /webnote/list —— 分页列表

请求表单（在公共字段之外）：

```json
{"func": 1, "page_now": 0, "page_size": 50, "sort_direction": 2, "sort_field": 1}
```

- `page_now` 从 **0** 开始
- `sort_field=1` 按创建时间，`sort_direction=2` 倒序（要正序改成 1）
- `func=1` 表示普通列表（不区分分类）

返回 `body`：

| 字段 | 说明 |
|---|---|
| `infos[]` | 当前页记事元数据数组 |
| `total_affected_count` | 总条数，**可能只在第 0 页给出**，不要用它做唯一终止条件 |

`infos[]` 每一项（实测字段）：

| 字段 | 示例 | 说明 |
|---|---|---|
| `noteid` | `_8734` | 记事唯一 id，`read` 的入参 |
| `subject` | `订阅地址` | 标题 |
| `digest` | 正文前若干字符 | 摘要，纯文本 |
| `cataid` / `cata_name` | `1` / `未分类` | 所属分类 |
| `is_star` | `0` / `1` | 是否星标 |
| `ctime` / `utime` | `1773798191` | 创建 / 更新时间（秒级 Unix 时间戳） |
| `sequence` / `content_seq` | 同上 | 排序用序列号 |
| `size` | `659` | 内容字节数 |

> 排序建议：以 `ctime` 为时间线主轴；`ctime` 缺失的极少，兜底用 `utime`。

## POST /webnote/read —— 单条正文

```json
{"noteid": "_8734"}
```

返回 `body.list[0]`，含完整 `content`：

- `content` 是 **HTML 片段**，不是纯文本，常见标签：
  `<div style=...>`（外层带内联字体样式）、`<p>`、`<br>`、`<img>`、
  `<strong>`/`<b>`、`<span style=...>`、`<ul>/<ol>/<li>`、`<pre>`、`<a>`
- 正文里的图片有两种宿主：
  1. 记事本自带：`https://iwx.mail.qq.com/note/viewfile?...&notekey=...&name=xxx.jpg`
  2. 外站粘贴：`https://img-blog.csdnimg.cn/...`、`https://pic*.zhimg.com/...` 等
- 附件预览图：`https://wx.mail.qq.com/attach/preview?...` —— 绑定当前会话，cookie 过期后返回空 200

## 图片下载

`iwx.mail.qq.com/note/viewfile` 的关键点：**只要 URL 完整（`notekey` 不能损坏）就不依赖登录态**，
可以在无 cookie 的裸请求下取到图。反之 `notekey` 被 HTML 实体化破坏后，
服务端返回 `token not valid` —— 这就是不能 `html.unescape()` 的原因。

## 错误与判断

| 现象 | 原因 | 处理 |
|---|---|---|
| `head.ret != 0` | sid / cookie 过期，或表单缺字段 | 重新复制凭证 |
| `body == null` | 同上，或 `r` 参数缺失 | 加 `r`，重试 3 次 |
| 列表第一页正常、第二页空 | 已到末页 | 正常终止 |
| 图片 200 但 `Content-Type: text/html` | 反爬页（51cto 567、sohu 403 常见） | 判失败，别存成图片 |

## 稳定性建议

- 并发 8 线程、单请求超时 30s：实测 815 条正文约 1 分钟拉完，没有触发风控
- 请求间不要加 0 延迟的密集重试；失败退避 `1s, 2s, 3s` 足够
- 拉完先落盘再处理：后续任何环节出错都不用重新请求（数据不会再变，但请求次数有限）
