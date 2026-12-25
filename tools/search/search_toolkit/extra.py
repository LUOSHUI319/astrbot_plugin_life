# -*- coding: utf-8 -*-
"""其他检索接口：图站标签搜索、音乐榜单、天气。"""
import re
import urllib.parse

from .core import fetcher


# ---------------------------------------------------------------- 图站
def safebooru(tags="", limit=10):
    """Safebooru 图站按标签搜索（DAPI，XML）。

    tags 用 Boo ru 语法，空格分隔表示 AND：
        "1girl cat_ears"        → 同时含这两个标签
        "blue_eyes -animal_ears" → 含前者不含后者
    注意：这个站本身是 rating:safe/questionable 混合站，explicit 内容别往这里传。
    """
    url = ("https://safebooru.org/index.php?page=dapi&s=post&q=index&limit=%d" % limit)
    if tags:
        url += "&tags=" + urllib.parse.quote(tags)
    xml = fetcher.get(url)
    rows = []
    for m in re.finditer(r"<post\b([^>]*)/?>", xml):
        attrs = dict(re.findall(r'(\w+)="([^"]*)"', m.group(1)))
        if not attrs.get("id"):
            continue
        rows.append({
            "id": attrs["id"],
            "tags": attrs.get("tags", ""),
            "rating": attrs.get("rating", ""),
            "size": "%sx%s" % (attrs.get("width", "?"), attrs.get("height", "?")),
            "page": "https://safebooru.org/index.php?page=post&s=view&id=" + attrs["id"],
            "image": attrs.get("file_url", ""),
            "preview": attrs.get("preview_url", ""),
        })
        if len(rows) >= limit:
            break
    return rows


# ---------------------------------------------------------------- 音乐
def netease_hot(limit=10, playlist_id=3778678):
    """网易云榜单，默认热歌榜。必须带 Referer，否则 403。"""
    d = fetcher.get_json("https://music.163.com/api/playlist/detail?id=%d" % playlist_id,
                         referer="https://music.163.com/")
    rows = []
    for t in ((d.get("result") or {}).get("tracks") or [])[:limit]:
        rows.append({
            "title": t.get("name", ""),
            "artist": "/".join(a.get("name", "") for a in (t.get("artists") or [])),
            "album": (t.get("album") or {}).get("name", ""),
            "link": "https://music.163.com/song?id=%s" % t.get("id", ""),
        })
    return rows


# ---------------------------------------------------------------- 天气
def weather(city_code="101010100"):
    """中国天气网实况。city_code 就是常见的 9 位城市码。"""
    d = fetcher.get_json("http://www.weather.com.cn/data/sk/%s.html" % city_code)
    info = d.get("weatherinfo") or {}
    return {
        "city": info.get("city", ""),
        "temp": info.get("temp", ""),
        "humidity": info.get("SD", ""),
        "wind": "%s %s" % (info.get("WD", ""), info.get("WS", "")),
        "time": info.get("time", ""),
    }
