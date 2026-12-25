"""Offline 0.3 migration runner. Not registered in the plugin startup path.
Only reviewed, single-statement transactional schema changes belong in a Step.
"""
import hashlib
import sqlite3
from dataclasses import dataclass
from pathlib import Path
import time

class Incompatible(RuntimeError):
    pass

@dataclass(frozen=True)
class Step:
    version: int
    statements: tuple[str, ...]

    @property
    def digest(self):
        return hashlib.sha256('\0'.join(self.statements).encode()).hexdigest()


def inspect_baseline(db, steps):
    if [s.version for s in steps] != list(range(1, len(steps)+1)):
        raise Incompatible('migration steps must be consecutive')
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    required={'profile','records','revisions','wakes','sessions','messages','activities','requests','budgets','metadata'}
    if not required <= tables:
        raise Incompatible('missing legacy tables')
    columns = {
        'metadata': 'key value', 'profile': 'id life_id tier enabled revision timezone max_calls max_seconds max_cost',
        'records': 'id kind revision archived', 'revisions': 'record_id version payload author',
        'wakes': 'id source dedupe due_at window_end status lease_until owner',
        'sessions': 'id wake_id status frame', 'messages': 'id session_id kind payload',
        'activities': 'id status checkpoint', 'requests': 'id status input_hash',
        'budgets': 'day used_cost held_cost used_calls held_calls used_seconds held_seconds',
    }
    for table, keys in columns.items():
        actual = {row[1] for row in db.execute(f'PRAGMA table_info({table})')}
        if not set(keys.split()) <= actual:
            raise Incompatible(f'incomplete legacy table: {table}')
    if not any(row[2:5] == ('wakes','wake_id','id') for row in db.execute('PRAGMA foreign_key_list(sessions)')):
        raise Incompatible('missing sessions/wakes relationship')
    if not any([r[2] for r in db.execute('SELECT * FROM pragma_index_info(?)',(idx[1],))] == ['dedupe']
               for idx in db.execute('pragma index_list(wakes)') if idx[2] and not idx[4]):
        raise Incompatible('missing wake deduplication key')
    version=db.execute("SELECT value FROM metadata WHERE key='schema_version'").fetchone()
    if not version or version[0]!='1':
        raise Incompatible('unsupported legacy schema')
    if db.execute('PRAGMA foreign_key_check').fetchone() or db.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:
        raise Incompatible('legacy integrity failure')
    if 'life3_migrations' not in tables:
        if any(t.startswith('life3_') for t in tables):
            raise Incompatible('untracked migration')
        return 0
    rows=db.execute('SELECT version,checksum FROM life3_migrations ORDER BY version').fetchall()
    if rows!=[(s.version,s.digest) for s in steps[:len(rows)]]:
        raise Incompatible('unknown step, gap or checksum mismatch')
    return len(rows)


def migrate_fixture(path, steps):
    # Hard stop outside a disposable test root. No caller-supplied SQL from web or models.
    import os
    root=Path(os.environ['ASTRBOT_ROOT']).resolve(strict=True)
    path=Path(path).resolve(strict=True)
    if not (root.name.startswith('offline_') and root.parent==Path(__file__).resolve().parents[2]/'sandbox' and path.is_relative_to(root)):
        raise Incompatible(('fixture database required',str(root),str(path),str(Path(__file__).resolve().parents[2])))
    steps=tuple(steps)
    uri=path.as_uri()
    db=sqlite3.connect(uri+'?mode=ro',uri=True)
    try:
        start=inspect_baseline(db,steps)
    finally:db.close()
    if start==len(steps):return 0
    db=sqlite3.connect(uri+'?mode=rw',uri=True,isolation_level=None,timeout=.25)
    try:
        db.execute('PRAGMA foreign_keys=ON')
        for step in steps[start:]:
            db.execute('BEGIN IMMEDIATE')
            try:
                if inspect_baseline(db,steps)!=step.version-1:
                    raise Incompatible('concurrent migration')
                db.execute('CREATE TABLE IF NOT EXISTS life3_migrations(version INTEGER PRIMARY KEY,checksum TEXT NOT NULL,applied_ms INTEGER NOT NULL,build TEXT NOT NULL)')
                for sql in step.statements: db.execute(sql)
                db.execute('INSERT INTO life3_migrations VALUES(?,?,?,?)',(step.version,step.digest,time.time_ns()//1000000,'offline-preflight'))
                if inspect_baseline(db,steps)!=step.version:raise Incompatible('migration postcheck failed')
                db.commit()
            except BaseException:
                db.rollback();raise
    finally:db.close()
    return len(steps)-start


def check_existing(path):
    path = Path(path).resolve()
    if not path.exists():
        if any(Path(str(path)+ext).exists() for ext in ('-wal','-shm','-journal')):
            raise Incompatible('orphan database files')
        return
    db = sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)
    try:
        from .shadow_review import STEPS, verify
        count = inspect_baseline(db, STEPS)
        if count:
            verify(db, count)
    finally:
        db.close()
