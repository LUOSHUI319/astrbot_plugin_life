"""Standalone loopback preview, isolated from AstrBot's database."""
import argparse
from pathlib import Path
from datetime import datetime, timedelta

from .api import create_app
from .core import LifeCore
from .domain import ADMIN, local_day
from .journal_media import DATA_DIR
from .storage import Store


def default_database(demo=False):
    """独立预览用的库放在 AstrBot 的插件数据目录里，不往插件目录旁边写。

    <data>/plugins/astrbot_plugin_life → <data>/plugin_data/astrbot_plugin_life/
    """
    return DATA_DIR / ('demo.sqlite3' if demo else 'life.sqlite3')


def seed_demo(core):
    with core.store.read() as db:
        if db.execute("SELECT 1 FROM metadata WHERE key='demo_seeded'").fetchone(): return
        if db.execute('SELECT 1 FROM records LIMIT 1').fetchone():
            raise RuntimeError('Refusing to seed demo into a non-empty database')
    p = core.profile()
    core.configure(ADMIN, {'tier': 2, 'enabled': False}, p['revision'], 'demo-profile')
    day = local_day(core.clock())
    yesterday = (datetime.fromisoformat(day) - timedelta(days=1)).date().isoformat()
    for i, (title, topic, action, at, status, note) in enumerate([
        ('挑一张旧唱片', 'music', 'listen', '09:30', 'done', '把片尾那一小段存进了收藏。'),
        ('读完夹着书签的那一章', 'novel', 'search', '15:00', 'planned', '从上次停下的段落接着看。'),
        ('整理没下完的棋局', 'go', 'game', '19:30', 'planned', '看看第 42 手还有没有别的走法。')]):
        core.put(ADMIN, 'schedule', {'day': day, 'title': title, 'topic_id': topic, 'action_id': action,
            'minutes': 10, 'at': at, 'status': status, 'note': note, 'done_note': note}, 'demo-plan-' + str(i))
    for i, (when, body, care) in enumerate([
        (yesterday, '在书里捡到一张旧车票。上面的站名，已经快看不清了。', '翻翻那条旧线路的地图'),
        (day, '唱片快放完的时候，有一声很轻的咔嗒。我倒回去听了两遍，像有人在很远的地方关上了门。', '下次听听另一面的开头')]):
        core.put(ADMIN, 'journal', {'day': when, 'level':'note','text':body, 'unfinished':care}, 'sample-'+str(i))
    with core.store.transaction() as db:
        db.execute("INSERT OR REPLACE INTO metadata VALUES('demo_seeded','1')")


def main():
    parser = argparse.ArgumentParser(description='生活插件本地管理页')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--database', type=Path)
    parser.add_argument('--demo', action='store_true')
    args = parser.parse_args()
    path = args.database or default_database(args.demo)
    core = LifeCore(Store(path))
    if args.demo: seed_demo(core)
    with core.store.read() as db:
        demo_marker = db.execute("SELECT 1 FROM metadata WHERE key='demo_seeded'").fetchone()
    if bool(demo_marker) != args.demo: raise RuntimeError('Demo database requires --demo; never present samples as real memories')
    import uvicorn
    uvicorn.run(create_app(core, demo=args.demo, worker=True), host='127.0.0.1', port=args.port, access_log=False)


if __name__ == '__main__': main()
