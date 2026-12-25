# -*- coding: utf-8 -*-
"""RSS 资讯源：全部实测可用，按分组管理。

失效的源别往回加：联合早报(地址废)、36Kr(要cookie)、V2EX(墙)、知乎/微博(403)、
虎嗅/澎湃/BBC/NYT/GitHub/HF/bgm.tv(墙)、数字尾巴(403)、煎蛋/果壳/indienova(404)、
什么值得买(空响应)、新浪科技(2018年僵尸源)。
"""
import html
import re

from .core import fetcher

FEEDS = {
    "科技产业": [
        ("少数派", "https://sspai.com/feed"),
        ("爱范儿", "https://www.ifanr.com/feed"),
        ("极客公园", "https://www.geekpark.net/rss"),
        ("IT之家", "https://www.ithome.com/rss/"),
    ],
    "技术": [
        ("开源中国", "https://www.oschina.net/news/rss"),
        ("InfoQ", "https://www.infoq.cn/feed"),
        ("掘金", "https://juejin.cn/rss"),
    ],
    "游戏": [
        ("机核", "https://www.gcores.com/rss"),
        ("触乐", "https://www.chuapp.com/feed"),
        ("游研社", "https://www.yystv.cn/rss/feed"),
        ("Steam周销榜", "https://store.steampowered.com/feeds/weeklytopsellers.xml"),
        ("Steam新品", "https://store.steampowered.com/feeds/newreleases.xml"),
    ],
    "潮流消费": [
        ("理想生活实验室", "https://www.toodaylab.com/feed"),
    ],
    "时事民生": [
        ("中新网-滚动", "https://www.chinanews.com.cn/rss/scroll-news.xml"),
        ("中新网-社会", "https://www.chinanews.com.cn/rss/society.xml"),
        ("界面新闻", "https://a.jiemian.com/index.php?m=article&a=rss"),
    ],
}

ITEM_RE = re.compile(r"<(item|entry)\b.*?</\1>", re.S)


def clean(s, limit=None):
    """去 CDATA、去标签、反转义。
    顺序很重要：先 unescape 再去标签，否则被转义的 HTML 会原样漏出来。"""
    if not s:
        return ""
    s = re.sub(r"<!\[CDATA\[|\]\]>", "", s)
    s = html.unescape(s)
    s = re.sub(r"<(script|style).*?</\1>", "", s, flags=re.S)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\u00a0]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    return s[:limit] if limit else s


def one(pattern, text):
    m = re.search(pattern, text, re.S)
    return m.group(1) if m else ""


def parse_feed(xml_text, limit=8):
    """解析 RSS/Atom，返回 [{title, author, link, date, desc}]"""
    rows = []
    for m in ITEM_RE.finditer(xml_text):
        block = m.group(0)
        title = clean(one(r"<title[^>]*>(.*?)</title>", block))
        if not title:
            continue
        link = clean(one(r"<link[^>]*>(.*?)</link>", block)) \
            or one(r'<link[^>]*href="([^"]+)"', block)
        date = clean(one(r"<(?:pubDate|published|updated|dc:date)[^>]*>(.*?)</", block))
        desc = (clean(one(r"<description[^>]*>(.*?)</description>", block), 300)
                or clean(one(r"<summary[^>]*>(.*?)</summary>", block), 300)
                or clean(one(r"<content:encoded[^>]*>(.*?)</content:encoded>", block), 300))
        author = clean(one(r"<dc:creator[^>]*>(.*?)</dc:creator>", block))
        rows.append({"title": title, "author": author, "link": link,
                     "date": date, "desc": desc})
        if len(rows) >= limit:
            break
    return rows


def fetch_group(group, limit=8):
    """抓一个分组。返回 (rows, errors)。"""
    if group not in FEEDS:
        raise KeyError("未知分组 %s，可选：%s" % (group, ", ".join(FEEDS)))
    rows, errors = [], []
    for name, url in FEEDS[group]:
        try:
            items = parse_feed(fetcher.get(url), limit)
            for it in items:
                it["_src"] = name
                it["_group"] = group
            rows += items
        except Exception as e:
            errors.append("%s: %s %s" % (name, type(e).__name__, e))
    return rows, errors


def fetch_url(url, limit=10):
    """抓任意 RSS/Atom 地址。给的就是 feed 本体，不需要分组。"""
    return parse_feed(fetcher.get(url), limit)


def fetch(groups=None, limit=8):
    """抓多个分组（默认全部）。返回 (rows, errors)。"""
    groups = groups or list(FEEDS)
    rows, errors = [], []
    for g in groups:
        r, e = fetch_group(g, limit)
        rows += r
        errors += e
    return rows, errors
