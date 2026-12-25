# -*- coding: utf-8 -*-
"""资讯蹲点：把 RSS 拉一遍，写日报 + 去重。

从原来的 fetch_feeds.py 迁进来的，行为保持：日报追加、seen.json 记已见链接。
"""
import json
import os
from datetime import datetime

from . import rss

def _data_dir():
    """日报和去重表放 AstrBot 的插件数据目录，不写进插件目录本身。

    这个脚本是被当工具包用子进程跑的（cwd 可能是它自己的目录），
    所以按自己的位置往上找插件目录：tools/search/search_toolkit/digest.py
    → 插件目录 <...>/plugins/astrbot_plugin_life → <data>/plugin_data/astrbot_plugin_life。
    """
    env = os.environ.get("LIFE_DATA_DIR")
    if env:
        return env
    here = os.path.abspath(__file__)
    plugin = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(here))))
    data = os.path.dirname(os.path.dirname(plugin))
    name = os.path.basename(plugin)
    return os.path.join(data, "plugin_data", name, "search")


DATA_DIR = _data_dir()
OUT_DIR = os.path.join(DATA_DIR, "out")
SEEN_FILE = os.path.join(DATA_DIR, "seen.json")
SEEN_MAX = 4000


def load_seen():
    if os.path.exists(SEEN_FILE):
        try:
            with open(SEEN_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return []


def save_seen(links):
    links = list(dict.fromkeys(links))[-SEEN_MAX:]
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(links, f, ensure_ascii=False, indent=1)


def run(groups=None, limit=8, new_only=False, save=True):
    """返回 (report, errors, new_count)。report: {分组: [条目]}"""
    os.makedirs(OUT_DIR, exist_ok=True)
    seen = set(load_seen())
    report, errors, all_links, new_count = {}, [], [], 0

    for group in (groups or list(rss.FEEDS)):
        rows, errs = rss.fetch_group(group, limit)
        errors += errs
        kept = []
        for it in rows:
            key = it.get("link") or it["title"]
            all_links.append(key)
            is_new = key not in seen
            if is_new:
                new_count += 1
            if new_only and not is_new:
                continue
            kept.append(it)
        report[group] = kept

    if save:
        path = os.path.join(OUT_DIR, "日报_%s.md" % datetime.now().strftime("%Y%m%d"))
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n\n## %s 抓取\n" % datetime.now().strftime("%Y-%m-%d %H:%M"))
            for group, rows in report.items():
                if not rows:
                    continue
                f.write("\n### %s\n" % group)
                for it in rows:
                    f.write("- **%s** (%s)\n" % (it["title"], it.get("_src", "")))
                    if it.get("link"):
                        f.write("  - %s\n" % it["link"])
                    if it.get("desc"):
                        f.write("  - %s\n" % it["desc"][:200])

    save_seen(list(seen) + all_links)
    return report, errors, new_count
