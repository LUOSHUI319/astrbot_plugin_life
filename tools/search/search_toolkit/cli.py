# -*- coding: utf-8 -*-
"""统一命令行入口。

通用能力：
    python search.py web <关键词>                 # 全网搜索（Bing，可切 360）
    python search.py read <url>                   # 任意网页取正文
    python search.py feed --url <rss地址>         # 任意 RSS/Atom
    python search.py feed --group 游戏            # 内置源按分组
    python search.py discover <url>               # 从网页里挖出 RSS 地址

专用能力：
    python search.py bili <关键词>                # B站视频搜索
    python search.py bili-rank --kind hotword     # B站榜单
    python search.py digest [--new-only]          # RSS 蹲点出日报
    python search.py image <tags>                 # Safebooru 标签搜图
    python search.py music / weather
"""
import argparse
import json
import sys

from . import bili, digest, extra, rss, websearch

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


# ---------------------------------------------------------------- 输出助手
def _dump(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=1))


def _print_videos(rows, total=None):
    if total is not None:
        print("共 %s 条命中，取 %d 条\n" % (total, len(rows)))
    for i, r in enumerate(rows, 1):
        print("%2d. %s" % (i, r["title"][:70]))
        bits = []
        if r.get("author"):
            bits.append("UP " + r["author"])
        if r.get("duration"):
            bits.append(r["duration"])
        if r.get("play"):
            bits.append("播放 %s" % r["play"])
        if r.get("desc"):
            bits.append(r["desc"][:40])
        if r.get("link"):
            bits.append(r["link"])
        print("    " + " | ".join(bits))


def _print_results(rows):
    for i, r in enumerate(rows, 1):
        print("%2d. %s" % (i, r["title"][:70]))
        if r.get("desc"):
            print("    " + r["desc"][:160])
        if r.get("link"):
            print("    " + r["link"])


# ---------------------------------------------------------------- 通用
def cmd_web(args):
    rows = websearch.search(" ".join(args.keyword), args.limit, args.engine, args.page)
    if args.json:
        _dump(rows)
        return
    if not rows:
        print("(没有抓到结果)")
        return
    _print_results(rows)


def cmd_read(args):
    d = websearch.read_page(args.url, args.chars)
    if args.json:
        _dump(d)
        return
    print("标题：%s" % d["title"])
    print("地址：%s" % d["url"])
    if d["type"] == "feed":
        print(d["text"])
        return
    print("正文 %s 字，显示前 %d 字：" % (d["chars"], args.chars))
    print("-" * 50)
    print(d["text"] if args.full else d["text"][:args.chars])
    if d["links"] and not args.full:
        print("-" * 50)
        print("页面链接（前 %d 条）：" % min(8, len(d["links"])))
        for l in d["links"][:8]:
            print("  · %s  %s" % (l["title"][:40], l["link"]))


def cmd_discover(args):
    rows = websearch.discover_feeds(args.url)
    if args.json:
        _dump(rows)
        return
    if not rows:
        print("这个页面没声明 RSS/Atom")
    for r in rows:
        print("· %s\n  %s" % (r["title"] or "(无标题)", r["link"]))


# ---------------------------------------------------------------- B站
def cmd_bili(args):
    rows, total = bili.search_video(" ".join(args.keyword), args.limit, args.page)
    if args.json:
        _dump({"keyword": " ".join(args.keyword), "total": total, "results": rows})
        return
    _print_videos(rows, total)


def cmd_bili_rank(args):
    rows = bili.by_kind(args.kind, args.limit)
    if args.json:
        _dump(rows)
        return
    print("=== B站 %s ===" % args.kind)
    _print_videos(rows)


# ---------------------------------------------------------------- RSS
def cmd_feed(args):
    if args.url:
        rows = rss.fetch_url(args.url, args.limit)
        errors = []
        for r in rows:
            r["_src"] = "自定义"
            r["_group"] = "自定义"
    else:
        rows, errors = rss.fetch(args.group, args.limit)
    if args.json:
        _dump({"results": rows, "errors": errors})
        return
    groups = {}
    for r in rows:
        groups.setdefault(r.get("_group", "?"), []).append(r)
    for g, items in groups.items():
        print("\n=== %s ===" % g)
        for r in items:
            print("  · [%s] %s" % (r.get("_src", ""), r["title"]))
            if r.get("desc"):
                print("      " + r["desc"][:140].replace("\n", " "))
            if r.get("link"):
                print("      " + r["link"])
    if errors:
        print("\n=== 抓取失败 ===")
        for e in errors:
            print("  !", e)


def cmd_digest(args):
    report, errors, new_count = digest.run(args.group, args.limit, args.new_only, not args.no_save)
    for g, rows in report.items():
        print("\n=== %s ===" % g)
        if not rows:
            print("  (无新内容)" if args.new_only else "  (无结果)")
        for r in rows:
            print("  · [%s] %s" % (r.get("_src", ""), r["title"]))
            if r.get("desc"):
                print("      " + r["desc"][:140].replace("\n", " "))
            if r.get("link"):
                print("      " + r["link"])
    if errors:
        print("\n=== 抓取失败 ===")
        for e in errors:
            print("  !", e)
    print("\n本次 %d 条，其中新增 %d 条" % (sum(len(v) for v in report.values()), new_count))


# ---------------------------------------------------------------- 其他
def cmd_image(args):
    rows = extra.safebooru(" ".join(args.tags), args.limit)
    if args.json:
        _dump(rows)
        return
    for r in rows:
        print("#%s [%s] %s" % (r["id"], r["rating"], r["size"]))
        print("   " + r["tags"][:110])
        print("   " + r["page"])


def cmd_music(args):
    rows = extra.netease_hot(args.limit, args.playlist)
    if args.json:
        _dump(rows)
        return
    for i, r in enumerate(rows, 1):
        print("%2d. %s - %s  %s" % (i, r["title"], r["artist"], r["link"]))


def cmd_weather(args):
    _dump(extra.weather(args.city))


def main():
    ap = argparse.ArgumentParser(prog="search_toolkit", description="搜索工具包：通用 + 专用")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("web", help="通用网页搜索")
    p.add_argument("keyword", nargs="+")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--engine", default="auto", choices=["auto", "bing", "360"])
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_web)

    p = sub.add_parser("read", help="抓任意网页正文")
    p.add_argument("url")
    p.add_argument("--chars", type=int, default=2000)
    p.add_argument("--full", action="store_true", help="不截断")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_read)

    p = sub.add_parser("discover", help="从网页挖 RSS 地址")
    p.add_argument("url")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_discover)

    p = sub.add_parser("bili", help="B站视频搜索")
    p.add_argument("keyword", nargs="+")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_bili)

    p = sub.add_parser("bili-rank", help="B站榜单")
    p.add_argument("--kind", default="all", choices=list(bili.KINDS))
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_bili_rank)

    p = sub.add_parser("feed", help="RSS：内置分组或任意地址")
    p.add_argument("--group", nargs="*", default=None, choices=list(rss.FEEDS))
    p.add_argument("--url", default=None, help="任意 RSS/Atom 地址")
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_feed)

    p = sub.add_parser("digest", help="蹲点：抓全部 RSS 出日报")
    p.add_argument("--group", nargs="*", default=None, choices=list(rss.FEEDS))
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--new-only", action="store_true")
    p.add_argument("--no-save", action="store_true")
    p.set_defaults(func=cmd_digest)

    p = sub.add_parser("image", help="Safebooru 标签搜索")
    p.add_argument("tags", nargs="*", default=[])
    p.add_argument("--limit", type=int, default=6)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_image)

    p = sub.add_parser("music", help="网易云榜单")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--playlist", type=int, default=3778678)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_music)

    p = sub.add_parser("weather", help="天气")
    p.add_argument("city", nargs="?", default="101010100")
    p.set_defaults(func=cmd_weather)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
