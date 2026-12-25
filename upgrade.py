from contextlib import closing
from pathlib import Path
import sqlite3
import uuid

def snapshot(path):
    """Snapshot old Life databases before the first write, including WAL data."""
    path=Path(path)
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='journal_owner'").fetchone():return
        folder=path.parent/'backups'
        folder.mkdir(exist_ok=True)
        dest=folder/('before-040-'+uuid.uuid4().hex+'.sqlite3')
        with closing(sqlite3.connect(dest)) as out:
            db.backup(out)
            if out.execute('PRAGMA quick_check').fetchone()!=('ok',):raise RuntimeError('生活备份校验失败')
