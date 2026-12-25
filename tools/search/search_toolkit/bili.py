# -*- coding: utf-8 -*-
"""B站：搜索 + 各类榜单。

搜索接口不需要 wbi 签名，但必须带 Cookie（buvid3/b_nut），否则 HTTP 412。
"""
import json
import re
import urllib.parse

from .core import fetcher

HOME = "https://www.bilibili.com/"
API = "https://api.bilibili.com"


def _warm():
    fetcher.warmup(HOME)


def _clean(s):
    if not s:
        return ""
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"\s+", " ", s)
    return (s.replace("&quot;", '"').replace("&amp;", "&")
             .replace("&lt;", "<").replace("&gt;", ">").replace("&#39;", "'")).strip()


# ---------------------------------------------------------------- 搜索
def search_video(keyword, limit=10, page=1):
    """搜视频。返回 (rows, 命中总数)。

    rows: [{title, author, bvid, duration, play, danmaku, pubdate, link, desc}]
    """
    _warm()
    q = urllib.parse.quote(keyword)
    url = ("%s/x/web-interface/search/type?search_type=video&page=%d&keyword=%s"
           % (API, page, q))
    d = fetcher.get_json(url, referer="https://search.bilibili.com/all?keyword=" + q)
    if d.get("code") != 0:
        raise RuntimeError("搜索失败 code=%s msg=%s" % (d.get("code"), d.get("message")))
    data = d.get("data") or {}
    rows = []
    for v in (data.get("result") or [])[:limit]:
        rows.append({
            "title": _clean(v.get("title")),
            "author": v.get("author", ""),
            "bvid": v.get("bvid", ""),
            "duration": v.get("duration", ""),
            "play": v.get("play", 0),
            "danmaku": v.get("danmaku", 0),
            "pubdate": v.get("pubdate", 0),
            "link": "https://www.bilibili.com/video/" + str(v.get("bvid", "")),
            "desc": _clean(v.get("description"))[:150],
        })
    return rows, data.get("numResults", 0)


# ---------------------------------------------------------------- 榜单
def _video_rows(items):
    rows = []
    for v in items:
        rows.append({
            "title": _clean(v.get("title")),
            "author": v.get("owner", {}).get("name", ""),
            "bvid": v.get("bvid", ""),
            "duration": "",
            "play": v.get("stat", {}).get("view", 0),
            "link": "https://www.bilibili.com/video/" + str(v.get("bvid", "")),
            "desc": v.get("tname", ""),
        })
    return rows


def ranking(limit=10, rid=0):
    """排行榜。rid=0 全站，4 游戏，1 动画，3 音乐，188 数码。"""
    _warm()
    d = fetcher.get_json("%s/x/web-interface/ranking/v2?rid=%d&type=all" % (API, rid),
                         referer=HOME)
    return _video_rows((d.get("data", {}).get("list") or [])[:limit])


def popular(limit=10):
    """综合热门。"""
    _warm()
    d = fetcher.get_json("%s/x/web-interface/popular?ps=%d&pn=1" % (API, limit), referer=HOME)
    return _video_rows((d.get("data", {}).get("list") or [])[:limit])


def bangumi_rank(limit=10):
    """番剧榜（3 日）。"""
    _warm()
    d = fetcher.get_json("%s/pgc/web/rank/list?day=3&season_type=1" % API, referer=HOME)
    rows = []
    for v in ((d.get("result") or {}).get("list") or [])[:limit]:
        rows.append({
            "title": v.get("title", ""),
            "author": v.get("sub_title", ""),
            "bvid": "",
            "duration": "",
            "play": 0,
            "link": v.get("url", ""),
            "desc": v.get("sub_title", ""),
        })
    return rows


def timeline(limit=10):
    """番剧更新表：今天起每天更新什么。"""
    _warm()
    d = fetcher.get_json("%s/pgc/web/timeline?types=1&before=0&after=0" % API, referer=HOME)
    rows = []
    for day in (d.get("result") or [])[:3]:
        for ep in (day.get("episodes") or []):
            link = ep.get("link") or ""
            if link.startswith("//"):
                link = "https:" + link
            rows.append({
                "title": ep.get("title", ""),
                "author": "",
                "bvid": "",
                "duration": "",
                "play": 0,
                "link": link,
                "desc": "%s · %s" % (ep.get("pub_index", ""), day.get("date", "")),
            })
            if len(rows) >= limit:
                return rows
    return rows


def hotwords(limit=10):
    """热搜词。"""
    _warm()
    d = fetcher.get_json("%s/x/web-interface/search/square?limit=10" % API, referer=HOME)
    rows = []
    for v in (((d.get("data") or {}).get("trending") or {}).get("list") or [])[:limit]:
        kw = v.get("keyword") or v.get("show_name") or ""
        rows.append({
            "title": kw,
            "author": "",
            "bvid": "",
            "duration": "",
            "play": 0,
            "link": "https://search.bilibili.com/all?keyword=" + urllib.parse.quote(kw),
            "desc": v.get("show_name", "") if v.get("show_name") != kw else "",
        })
    return rows


KINDS = {
    "all": lambda n: ranking(n, 0),
    "game": lambda n: ranking(n, 4),
    "anime": lambda n: ranking(n, 1),
    "music": lambda n: ranking(n, 3),
    "digital": lambda n: ranking(n, 188),
    "popular": popular,
    "bangumi": bangumi_rank,
    "timeline": timeline,
    "hotword": hotwords,
}


def by_kind(kind, limit=10):
    if kind not in KINDS:
        raise KeyError("未知榜单类型 %s，可选：%s" % (kind, ", ".join(KINDS)))
    return KINDS[kind](limit)
