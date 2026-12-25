# -*- coding: utf-8 -*-
"""通用搜索：任意关键词搜全网 + 任意网页取正文。

不依赖任何付费搜索 API。

实测结论（2026-12-11，本机网络）：
- cn.bing.com  可用，但**中文多词查询会退化**：搜"黑喂狗 鬼畜"它给你"黑"字的百科
- so.com(360)  可用，结构稳定，h3 上带 data-mdurl 就是真实地址
- baidu.com    能抓，但反爬时灵时不灵，h3 结构会变，只作兜底
- 搜狗/百度移动/DDG/Brave/DuckDuckGo 全都不行（反爬或超时）

所以 search() 默认 auto：按 bing → 360 → baidu 顺序试，
用"关键词命中率"判断结果跑没跑偏，跑偏就换下一个引擎。
"""
import base64
import html
import re
import urllib.parse

from .core import fetcher

BING = "https://cn.bing.com/search?q=%s&first=%d"
SO360 = "https://www.so.com/s?q=%s&pn=%d"
BAIDU = "https://www.baidu.com/s?wd=%s&pn=%d"

ZH_HEADERS = {"Accept-Language": "zh-CN,zh;q=0.9"}


def _strip(s):
    if not s:
        return ""
    s = re.sub(r"<!\[CDATA\[|\]\]>", "", s)
    s = html.unescape(s)
    s = re.sub(r"<(script|style|noscript).*?</\1>", "", s, flags=re.S)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = s.replace("\u200b", "").replace("\xa0", " ")
    return re.sub(r"\s+", " ", s).strip()


# ---------------------------------------------------------------- 各引擎
def _unwrap_bing_link(url):
    """Bing 有时给 /ck/a?...u=a1<base64> 的跳转链。"""
    if "/ck/a" not in url:
        return url
    m = re.search(r"[?&]u=a1([A-Za-z0-9_\-=]+)", url)
    if not m:
        return url
    raw = m.group(1).replace("-", "+").replace("_", "/")
    raw += "=" * (-len(raw) % 4)
    try:
        return base64.b64decode(raw).decode("utf-8", "ignore")
    except Exception:
        return url


def bing_search(query, limit=10, page=1):
    url = BING % (urllib.parse.quote(query), (page - 1) * 10 + 1)
    text = fetcher.get(url, headers=ZH_HEADERS)
    rows = []
    for block in re.findall(r'<li class="b_algo".*?</li>', text, re.S):
        m = re.search(r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not m:
            continue
        desc = ""
        p = re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
        if p:
            desc = _strip(p.group(1))
        if not desc:
            d = re.search(r'<div class="b_caption"[^>]*>(.*?)</div>', block, re.S)
            if d:
                desc = _strip(d.group(1))
        desc = re.sub(r"阅读更多$", "", desc).strip()
        rows.append({
            "title": _strip(m.group(2)),
            "link": _unwrap_bing_link(html.unescape(m.group(1))),
            "desc": desc[:220],
            "engine": "bing",
        })
        if len(rows) >= limit:
            break
    return rows


def so360_search(query, limit=10, page=1):
    url = SO360 % (urllib.parse.quote(query), page)
    text = fetcher.get(url, headers=ZH_HEADERS)
    rows = []
    blocks = re.split(r'<li class="res-list', text)[1:]
    for block in blocks:
        h = re.search(r"<h3[^>]*>(.*?)</h3>", block, re.S)
        if not h:
            continue
        head = h.group(1)
        real = re.search(r'data-mdurl="([^"]+)"', head)
        href = re.search(r'href="([^"]+)"', head)
        link = (real.group(1) if real else (href.group(1) if href else ""))
        title = _strip(re.sub(r"<a\b[^>]*>|</a>", " ", head))
        d = re.search(r'class="res-desc"[^>]*>(.*?)</p>', block, re.S) \
            or re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
        rows.append({
            "title": title,
            "link": html.unescape(link),
            "desc": _strip(d.group(1))[:220] if d else "",
            "engine": "360",
        })
        if len(rows) >= limit:
            break
    return rows


def baidu_search(query, limit=10, page=1):
    """百度兜底。先访问首页拿 BAIDUID，否则容易拿到验证页。"""
    fetcher.warmup("https://www.baidu.com/")
    url = BAIDU % (urllib.parse.quote(query), (page - 1) * 10)
    text = fetcher.get(url, headers=ZH_HEADERS)
    rows = []
    for block in re.findall(r'<div[^>]*class="result[^"]*".*?</div>\s*</div>', text, re.S)[:limit * 2]:
        h = re.search(r"<h3[^>]*>(.*?)</h3>", block, re.S)
        if not h:
            continue
        head = h.group(1)
        href = re.search(r'href="([^"]+)"', head)
        title = _strip(head)
        d = re.search(r'class="[^"]*c-abstract[^"]*"[^>]*>(.*?)</', block, re.S) \
            or re.search(r"<span[^>]*>(.*?)</span>", block, re.S)
        rows.append({
            "title": title,
            "link": html.unescape(href.group(1)) if href else "",
            "desc": _strip(d.group(1))[:220] if d else "",
            "engine": "baidu",
        })
        if len(rows) >= limit:
            break
    return rows


ENGINES = {"bing": bing_search, "360": so360_search, "baidu": baidu_search}
AUTO_ORDER = ["bing", "360", "baidu"]
THRESHOLD = 0.6


# ---------------------------------------------------------------- 相关性
def relevance(rows, query):
    """关键词命中率：查询里每个词是否出现在结果的标题/摘要里。
    返回 0~1。用来判断这次结果跑没跑偏。"""
    toks = [t for t in re.split(r"\s+", query.strip()) if len(t) >= 2]
    if not rows or not toks:
        return 0.0
    hit = 0
    for t in toks:
        if any(t in (r["title"] + " " + r["desc"]) for r in rows):
            hit += 1
    return hit / len(toks)


def search(query, limit=10, engine="auto", page=1, explain=False):
    """通用搜索。

    engine: auto / bing / 360 / baidu
    auto 模式按 bing→360→baidu 试，取第一个命中率达标的；
    全都不达标就返回结果最多那个（通常还是有点用）。
    """
    if engine != "auto":
        if engine not in ENGINES:
            raise KeyError("未知引擎 %s，可选：auto, %s" % (engine, ", ".join(ENGINES)))
        return ENGINES[engine](query, limit, page)

    best, best_score, log = None, -1.0, []
    for name in AUTO_ORDER:
        try:
            rows = ENGINES[name](query, limit, page)
        except Exception as e:
            log.append("%s: 失败 %s" % (name, type(e).__name__))
            continue
        score = relevance(rows, query)
        log.append("%s: %d 条，命中率 %.2f" % (name, len(rows), score))
        if explain:
            print("  [engine] " + log[-1])
        if score >= THRESHOLD:
            return rows
        weighted = score * 10 + min(len(rows), 10) / 100.0
        if weighted > best_score:
            best, best_score = rows, weighted
    if explain:
        print("  [engine] 都不达标：" + " | ".join(log))
    return best or []


# ---------------------------------------------------------------- 任意网页正文
BLOCK_TAGS = ("p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "article",
              "section", "blockquote", "pre")


def read_page(url, limit=2000):
    """抓任意网页，抽标题 + 正文 + 摘要 + 链接。

    启发式做法（不引第三方库）：去掉脚本/样式/导航/页脚等噪音，
    块级标签变换行，压掉空行。够读新闻和博客，别指望它解析 SPA。
    """
    text = fetcher.get(url, timeout=15)
    head = text.lstrip()[:2000]
    if head.startswith("<?xml") or "<rss" in head or "<feed" in head:
        return {"url": url, "type": "feed", "title": "", "excerpt": "",
                "text": "(这是 RSS/Atom，用 `feed --url` 解析)", "chars": 0, "links": []}

    title = ""
    m = re.search(r"<title[^>]*>(.*?)</title>", text, re.S)
    if m:
        title = _strip(m.group(1))

    links = []
    for href, label in re.findall(r'<a\b[^>]*href="([^"#]+)"[^>]*>(.*?)</a>', text, re.S)[:60]:
        label = _strip(label)
        if label and href.startswith("http"):
            links.append({"title": label[:60], "link": href})

    body = re.sub(r"<(script|style|noscript|svg|iframe|form|nav|header|footer|aside)\b.*?</\1>",
                  " ", text, flags=re.S | re.I)
    body = re.sub(r"<!--.*?-->", " ", body, flags=re.S)
    for tag in BLOCK_TAGS:
        body = re.sub(r"</?%s\b[^>]*>" % tag, "\n", body, flags=re.I)
    body = re.sub(r"<[^>]+>", " ", body)
    body = html.unescape(body).replace("\u200b", "").replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in body.split("\n")]
    lines = [ln for ln in lines if len(ln) >= 12]
    plain = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))

    excerpt = next((ln[:200] for ln in lines if len(ln) >= 40), "")

    return {
        "url": url,
        "type": "html",
        "title": title,
        "excerpt": excerpt,
        "text": plain[:limit],
        "chars": len(plain),
        "links": links[:20],
    }


def discover_feeds(url):
    """给一个网页地址，挖出它声明的 RSS/Atom（<link rel=alternate>）。"""
    text = fetcher.get(url, timeout=15)
    out = []
    for m in re.finditer(r'<link[^>]+type="application/(?:rss|atom)\+xml"[^>]*>', text, re.I):
        tag = m.group(0)
        href = re.search(r'href="([^"]+)"', tag)
        if not href:
            continue
        link = href.group(1)
        if link.startswith("//"):
            link = "https:" + link
        elif link.startswith("/"):
            p = urllib.parse.urlparse(url)
            link = "%s://%s%s" % (p.scheme, p.netloc, link)
        title = re.search(r'title="([^"]*)"', tag)
        out.append({"link": link, "title": title.group(1) if title else ""})
    return out
