# 隐私与脱敏

导出的内容是一个人 10 年的私人记录，误发一次就收不回来。下面这套规则是实盘用过、
在 802 条记事上跑过一遍（命中并替换了手机号、邮箱、明文口令若干）的版本。

## 分层原则

| 场景 | 处理 |
|---|---|
| 只在自己电脑上阅读 | 原样保留，但**不要 push 到公开仓库** |
| 同步到私有仓库 / 云盘 | 保留原文，仓库必须 private，且 `.gitignore` 掉 cookie |
| 二次利用（年度总结、博客、给 AI 分析） | **必须脱敏**，用 `scripts/sanitize.py` 过一遍 |

## 必须脱敏的五类

1. **账号口令**：正文里常有「密码 xxx」「授权码 xxx」「wifi 密码 xxx」这种裸文本
2. **手机号 / 邮箱**：留着就是精准诈骗素材
3. **身份证 / 银行卡 / 长数字串**：≥15 位连续数字
4. **订阅链接 / token**：`?token=...`、`/api/v1/client/subscribe?...` 这类本身就是凭据
5. **域名与内网地址**：`*.internal`、`192.168.*`、`10.*`、公司系统名

## 正则清单

```python
PHONE   = r'(?<!\d)1[3-9]\d{9}(?!\d)'
EMAIL   = r'[\w.+-]+@[\w-]+\.[\w.]+'
IDCARD  = r'(?<!\d)\d{17}[\dXx](?!\d)'
LONGNUM = r'(?<!\d)\d{15,}(?!\d)'
TOKEN   = r'(?i)(token|secret|access_key|password|passwd|pass|pwd|授权码|密码)\s*[=:：]\s*\S+'
SUBURL  = r'https?://[^\s"\'<>]*(?:subscribe|token=|auth=)[^\s"\'<>]*'
```

## 裸口令（最容易被漏掉的一类）

QQ 记事里大量「随手记一下」的内容长这样：

```
某某网站 1813310-.Lqy
wifi: xiaomi_5G / 12345678
服务器 root  Abc@2024#xyz
```

它们的共同特征：**短、含大小写+数字+符号、出现在「账号/密码/wifi/授权码」标题下**。
判定函数（实测误报很低）：

```python
def is_cred(text, subject=""):
    t = (text or "").strip()
    if not t or len(t) > 64:
        return False
    if re.search(r'\s', t):                      # 带空格的是句子，不是口令
        return False
    has_sym = bool(re.search(r'[-_.@#$%^&*+=!~]', t))
    has_dig = bool(re.search(r'\d', t))
    has_alpha = bool(re.search(r'[A-Za-z]', t))
    looks = has_sym and has_dig and has_alpha and len(t) >= 8
    ctx = re.search(r'密码|口令|授权码|账号|帐号|用户|wifi|wi-fi|token|secret', subject, re.I)
    return bool(looks or (ctx and len(t) >= 6 and (has_dig or has_sym)))
```

小心两个坑：

- `.xx` 形态像域名/包名（`com.example.app`），不要因为「含点」就判成口令 —— 会误伤正文
- 纯数字 8 位（日期、金额、编号）不要命中，所以要同时要求字母和符号

## 替换策略

不要直接删成空白（会破坏语义），统一替换成可读占位：

```
138****5678        -> 手机号
a***@qq.com        -> 邮箱
（账号/凭据类信息，已省略）  -> 裸口令、token
```

## 用脚本做

```bash
python scripts/sanitize.py --src qq_notes_local.json --out qq_notes_public.json
python scripts/sanitize.py --md qq_notes_md --out qq_notes_md_public   # 直接处理 md 目录
```

跑完必须人工抽查：随机抽 5 篇，用浏览器 Ctrl+F 搜 `@`、`密码`、`1[3-9]`，
确认没有漏网的。机器规则永远有长尾。

## 提交前自检

```bash
grep -rIn -E "skey|p_skey|QQ_NOTE_COOKIE|sid=|1[3-9][0-9]{9}" . --exclude-dir=.git
```

输出为空才允许 `git push`。
