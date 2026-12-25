"""Free-time selection is pure. Only successful first responses count as exposure."""
import re


def pick(frame, limit=2):
    focus, seen = frame.get('focus',{}), frame.get('seen',{})
    pool = []
    for row in frame.get('recent',[]):
        b, rid = row['payload'], row['id']
        if focus.get(rid,{}).get('mode','open')!='open' or seen.get(rid,0)>=2: continue
        if row['kind']=='schedule':
            if b.get('status')!='planned': continue
            if b.get('day')!=frame['today']:
                # Only explicit continuations can cross a date boundary.
                if rid not in focus: continue
            elif b.get('at'):
                from datetime import datetime
                from zoneinfo import ZoneInfo
                moment = datetime.fromisoformat(b['day']+'T'+b['at']).replace(tzinfo=ZoneInfo(frame['profile']['timezone']))
                if moment.timestamp()*1000>frame['now']: continue
        elif b.get('source')=='system_fact': continue
        pool.append(row)
    pool.sort(key=lambda r:(seen.get(r['id'],0),-r['written_at']))
    picked, fingerprints = [], []
    for row in pool:
        body = row['payload']
        raw = str(body.get('unfinished') or body.get('title') or body.get('text') or '')
        sig = re.sub(r'[^\w]+','',raw).casefold()[:28]
        if not sig or any(sig in old or old in sig for old in fingerprints): continue
        if picked and picked[0]['kind']==row['kind'] and body['day']==picked[0]['payload']['day']: continue
        picked.append(row)
        fingerprints.append(sig)
        if len(picked)>=limit: break
    return picked


def mark(core,wake_id,ids):
    with core.store.transaction() as db:
        db.executemany('INSERT OR IGNORE INTO focus_shown VALUES(?,?,?)',
                       [(wake_id,rid,core.clock()) for rid in ids])
