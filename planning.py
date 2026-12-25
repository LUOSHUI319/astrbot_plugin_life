"""Pure calendar planning shared by the worker and the panel. All times are ms."""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo
import random
from .domain import LifeError, canonical, quiet_at


def minute(value):
    try:
        t = time.fromisoformat(value)
        if t.strftime('%H:%M') != value:
            raise ValueError
        return t.hour * 60 + t.minute
    except (ValueError, TypeError):
        raise LifeError('INVALID_TIME', '请输入 HH:MM 时间')


def bounds(spec):
    start, end = minute(spec.get('start', '00:00')), minute(spec.get('end', '00:00'))
    return start, end if end > start else end + 1440


def slots(p, day):
    mode, spec = p['wake_mode'], p['wake_spec']
    if mode == 'off':
        return []
    tz = ZoneInfo(p['timezone'])
    origin = datetime.combine(day, time.min)
    start, end = bounds(spec)
    if mode == 'fixed':
        offsets = [minute(t) for t in spec['times']]
    elif mode == 'interval':
        offsets = range(start, end, spec['minutes'])
    else:
        offsets = range(start, end)
    times = set()
    for offset in offsets:
        naive = origin + timedelta(minutes=offset)
        dt = naive.replace(tzinfo=tz)
        stamp = int(dt.timestamp()*1000)
        if datetime.fromtimestamp(stamp/1000, tz).replace(tzinfo=None) != naive:
            continue
        if not quiet_at(stamp,p['timezone'],p['quiet_start'],p['quiet_end']):
            times.add(stamp)
    result = sorted(times)
    if mode != 'random':
        return result
    # Latest feasible choice for each remaining slot, even across quiet gaps.
    gap = spec.get('gap',5)*60000
    if type(gap) is not int or not 60000 <= gap <= 86400000:
        raise LifeError('INVALID_GAP','最短间隔应为 1–1440 分钟')
    latest = []
    for t in reversed(result):
        if not latest or latest[-1]-t >= gap:
            latest.append(t)
    count = spec['count']
    if count > len(latest):
        raise LifeError('WINDOW_FULL',f'{day} 可用时段最多容纳 {len(latest)} 次，请调整窗口、安静时段或最短间隔')
    rng = random.Random(canonical([p['life_id'], str(day), start, end, gap, count,p['timezone'],p['quiet_start'],p['quiet_end']]))
    chosen = []
    for n in range(count,0,-1):
        valid = [t for t in result if t <= latest[n-1] and (not chosen or t-chosen[-1]>=gap)]
        # Prefer one stratum per slot. Fall back to all feasible candidates.
        lo = (count-n)*len(result)//count
        hi = (count-n+1)*len(result)//count
        chosen.append(rng.choice([t for t in valid if result[lo]<=t<=result[hi-1]] or valid))
    return chosen


def plan(p, now):
    tz = ZoneInfo(p['timezone'])
    today = datetime.fromtimestamp(now/1000,tz).date()
    return [{'day':str(day),'times':slots(p,day)} for day in (today,today+timedelta(days=1))]
