# search_toolkit — 搜索工具包

一个包，**通用搜索 + 专用站点**，零第三方依赖（纯标准库）。

## 入口

```powershell
python search.py <子命令> ...
```

双击用 `search.bat`（内置 chcp 65001，中文不乱码）。

> 别用 `python -m search_toolkit.cli`：本机 Python 是嵌入式发行版，
> `python310._pth` 锁死了 sys.path（里面的 `.` 相对解释器目录而非当前目录），
> `-m` 和 `PYTHONPATH` 都绕不过去。所以入口脚本里手动 `sys.path.insert` 了一下。

## 通用能力（不绑定任何站）

| 命令 | 干什么 | 例子 |
|---|---|---|
| `web` | **任意关键词搜全网** | `python search.py web AstrBot 插件 开发` |
| `read` | **任意网页取正文** | `python search.py read https://sspai.com/post/120372` |
| `discover` | 从网页挖出 RSS 地址 | `python search.py discover https://sspai.com` |
| `feed --url` | **任意 RSS/Atom** | `python search.py feed --url https://www.gcores.com/rss` |

`web` 支持 `--engine auto|bing|360|baidu`、`--limit`、`--page`、`--json`。
`read` 支持 `--chars N`（默认 2000）、`--full`（不截断）、`--json`。
`discover` 读页面里 `<link rel="alternate" type="application/rss+xml">` 这类声明。

## 专用能力

| 命令 | 干什么 | 例子 |
|---|---|---|
| `bili` | B站视频搜索 | `python search.py bili 伊丽莎白鼠 黑喂狗` |
| `bili-rank` | B站榜单 | `python search.py bili-rank --kind hotword` |
| `feed --group` | 内置 RSS 分组 | `python search.py feed --group 游戏 --limit 5` |
| `digest` | 抓全部 RSS 写日报 + 去重 | `python search.py digest --new-only` |
| `image` | Safebooru 标签搜图 | `python search.py image 1girl cat_ears` |
| `music` | 网易云榜单 | `python search.py music --limit 10` |
| `weather` | 中国天气网实况 | `python search.py weather 101010100` |

`bili-rank --kind`：`all` `game` `anime` `music` `digital` `popular` `bangumi` `timeline` `hotword`
`feed --group`：`科技产业` `技术` `游戏` `潮流消费` `时事民生`

## 包结构

```
search_toolkit/
├── core.py       网络层：带 cookie 的 Fetcher，解 gzip、重试、宽松 SSL、cookie 预热
├── websearch.py  通用：多引擎搜索 + 相关性回退 + 任意网页正文 + RSS 发现
├── bili.py       B站：搜索 + 9 种榜单
├── rss.py        RSS：17 个实测可用的源 + 解析器
├── extra.py      图站标签搜索 / 网易云 / 天气
├── digest.py     蹲点日报 + seen.json 去重
└── cli.py        命令行入口
```

## 通用搜索的引擎策略（重点）

**不能只赌一个引擎**，实测情况：

| 引擎 | 状态 | 说明 |
|---|---|---|
| cn.bing.com | ✅ 主力 | 结果干净，但**中文多词会退化**：搜"黑喂狗 鬼畜"它返回"黑"字的百科 |
| so.com (360) | ✅ 备用 | 结构稳定，`h3` 上的 `data-mdurl` 直接就是真实地址 |
| baidu.com | ⚠️ 兜底 | 先访问首页拿 BAIDUID 能抓，但结构会变、时灵时不灵 |
| 搜狗 / DDG / Brave / Google | ❌ | 反爬或超时 |

所以 `search(engine="auto")` 的做法是：**按 bing → 360 → baidu 顺序试，
用"关键词命中率"判断这次结果跑没跑偏，跑偏就换下一个引擎。**

命中率 = 查询里每个词（长度 ≥2）是否出现在结果的标题/摘要中，取比例，
阈值 0.6。全都不达标就返回结果最多那个。

实测：

```
搜"伊丽莎白鼠"          → bing 命中率 1.00，直接用
搜"黑喂狗 鬼畜"         → bing 0.00（跑偏）→ 360 1.00，采用
搜"AstrBot 插件 开发"   → bing 0 条      → 360 1.00，采用
```

想看它换了哪个引擎：`search(..., explain=True)`。

## 三个必须记住的坑

**1. B站搜索必须带 Cookie**
裸请求 `search/type` → HTTP 412。先访问 `https://www.bilibili.com/` 拿到 `buvid3` / `b_nut`，
同一个 opener 带着它再请求就是 code 0。**不需要 wbi 签名**，跟 wbi 是两回事。

**2. gzip 问都不问就压**
联合早报、36Kr 这类 CDN 站，你没发 `Accept-Encoding: gzip` 它照回 gzip 内容。
不解压就是 `\x1f\x8b\x08...`，正则匹配 0 条，看起来特别像"这源没内容"。

**3. HTML 实体转义的顺序**
很多源把正文转义成 `&lt;p&gt;`。先删标签再 unescape 是错的 —— 那时标签还只是纯文本。
正确：去 CDATA → unescape → 删 script/style → 删标签 → 再 unescape。

## 加源

**RSS**：`rss.FEEDS` 里加一行 `("名字", "url")`。

**JSON 接口**：写个函数返回 `list[dict]`，用 `core.fetcher.get_json()`。
统一字段（能对上的话）：`title` `author` `link` `desc` `play` `bvid`。

**新搜索引擎**：写个 `xxx_search(query, limit, page) -> list[dict]`，
挂进 `websearch.ENGINES` 和 `AUTO_ORDER` 就行。

## 已验证失效、别再试

联合早报 RSS（地址废，返回假 XML 错误页）、36Kr feed（要 cookie）、V2EX（墙）、
知乎热榜 / 微博热搜（403）、虎嗅 / 澎湃 / BBC中文 / 纽约时报中文 / GitHub trending /
HuggingFace / bgm.tv / Danbooru / Yande.re（墙）、数字尾巴（403）、
煎蛋 / 果壳 / indienova（404）、什么值得买（空响应）、
B站 UP主投稿与评论接口（要 wbi + 设备指纹）。

**新浪科技 RSS 是个陷阱**：HTTP 200、格式合法、能解析 15 条，但日期全是 2018 年的。
判断源是否健康必须看发布日期，不能只看条目数。
