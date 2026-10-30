# 踩坑复盘：815 条记事、1283 张图的那次迁移

真实项目数据（2026-10）：815 条记事，2016-05 ~ 2026-03，504 个有记事的日期；
正文里 1283 个唯一图片 URL，最终落地 **1203 张 / 116.4 MB**，221 条记事带图，
md 里 1229 个本地图片链接全部可解析。下面每个坑都真的debug过。

## 一、`&not` 不是实体

```python
html.unescape("...&notekey=abc")   # -> "...¬ekey=abc"
```

`&not` 是合法的 HTML 实体（¬）。记事本图片 URL 恰好长这样：

```
https://iwx.mail.qq.com/note/viewfile?sid=...&notekey=xxx&name=1.jpg
```

一次 `html.unescape()` 把 `&notekey` 变成 `¬ekey`，服务端返回 `token not valid`，
**全部 359 张记事本图片同时失效**，而且报错信息完全看不出是编码问题。

正确做法：

```python
u = raw.replace("&amp;", "&").replace("&quot;", '"')
```

只还原这两种（属性值里真正会出现的），别用通用 unescape。

## 二、子串替换拼出畸形路径

```python
content.replace("//img-blog.csdnimg.cn/xxx.gif", "qq_notes_images/_external/xxx.gif")
```

同一篇记事里同时存在 `//host/x.gif`（协议相对）和 `https://host/x.gif` 时，
后者的子串会被命中，结果变成：

```
https:qq_notes_images/_external/x.gif
```

图片全裂，而且只在**部分文章**出现，很难复现。改成按属性逐处替换：

```python
IMG_SRC = re.compile(r'(<img\b[^>]*?\bsrc=")([^"]+)(")', re.I)
new = IMG_SRC.sub(repl, content)
```

关键是 `repl` 每次都用 `norm_url(原始 src)` 去清单里查，**从 raw 重建**，
所以脚本天然幂等，跑 N 次结果一致。

## 三、括号会把 Markdown 图片语法截断

文件名 `252(1).jpg` 生成 `![](path/252(1).jpg)`，Markdown 解析器在第一个 `)` 处结束，
链接断掉、后缀变成正文。非法字符集必须是：

```python
ILLEGAL = re.compile(r'[\\/:*?"<>|\r\n\t()\[\]]')
```

同理 `[]` 也要处理（标题里常见 `[2023]` 年度总结）。

## 四、防盗链与"假 200"

外站图片失败率 6.2%（80/1283），分布：

| 站点 | 数量 | 实际返回 |
|---|---|---|
| 51cto | 23 | HTTP 567 + 反爬 HTML |
| 稀土掘金 xitu | 14 | 502 |
| yiibai / csdn | 12 | 404（原文已删） |
| sohu `p*.itc.cn` | ~20 | 403（Referer 校验） |
| `file://localhost/...` | 2 | 手机本地路径，原图不可得 |

两个教训：

1. **只判断状态码会存下 HTML**。反爬页经常是 `200 + text/html`，必须连 `Content-Type` 一起判
2. 三级退避能救回 94 张：
   - 无 Referer → 站点根 Referer → 去 query（OSS 图片的水印/裁剪参数常触发 567）→ http↔https

```python
cands = [url, url.split("?")[0], swap_scheme(url)]
refs  = [None, origin, "https://wx.mail.qq.com/"]
```

## 五、附件预览图注定救不回来

`wx.mail.qq.com/attach/preview?...` 里的 sid 是**会话级**的。
cookie 过期后它返回 `200` + 0 字节，重试 100 次也没用。
策略：识别出来直接跳过，写进 `_skipped_login.json` 留档，别混进失败率里污染统计。

## 六、`.heic` 在阅读器里是死图

iPhone 拍的图存成 `.heic`，Typora / Obsidian / GitHub 全都不渲染。
Windows 上装依赖要注意 venv 里可能没有 pip：

```bash
uv pip install --python .venv/Scripts/python.exe pillow pillow-heif
```

转换后要**同时更新清单里的 `path` / `size` / `type`**，否则回写正文仍然指向已删除的 .heic。

## 七、分页的终止条件

`total_affected_count` 只在部分请求里出现。第一版用 `len(all) >= total` 判断，
结果 `total` 为 0 时死循环 / 提前退出各来一次。可靠写法：

```python
if len(batch) < page_size:  break     # 唯一可靠终止条件
```

## 八、别在 `_cookie.txt` 上翻车

- 脚本要支持「环境变量优先，文件兜底」，方便 CI / 手动两种场景
- `.gitignore` 必须有 `_cookie.txt`、`qq_notes_*.json`、`qq_notes_images/`
- 提交前 `grep -riE "skey|p_skey|sid=" .` 扫一遍，确认没有凭证进 git

## 九、数字对不上的时候

原始 815 条 vs 网页显示条数偶尔差几条，通常是：草稿箱 / 已删除 / 其他分类（`func` 参数不同）。
本 skill 只拉 `func=1` 的默认列表。要全量需按 `cataid` 逐个分类拉一遍，脚本未实现 —— 按需扩展。

## 十、性能参考

| 环节 | 规模 | 耗时 |
|---|---|---|
| 拉列表（17 页） | 815 条 | ~10s |
| 拉正文（8 线程） | 815 条 | ~50s |
| 图片下载（8 线程） | 1283 URL / 116 MB | ~6min |
| md 转换 | 815 篇 | ~3s |

图片环节是瓶颈，且受对方站点限速影响；增量清单能把二次运行压到秒级。
