# -*- coding: utf-8 -*-
"""资讯蹲点：把 RSS 拉一遍，写日报 + 去重。

从原来的 fetch_feeds.py 迁进来的，行为保持：日报追加、seen.json 记已见链接。
"""
import json
import os
from datetime import datetime

from . import rss

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "out")
SEEN_FILE = os.path.join(ROOT, "seen.json")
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
