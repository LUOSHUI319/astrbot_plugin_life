from dataclasses import dataclass
from typing import Literal
from datetime import datetime, time
from zoneinfo import ZoneInfo
import json

NAMES = ['事实记录', '自由随记', '自选日程', '自订规则', '自主唤醒', '例外提议']

class LifeError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        self.code, self.message, self.status = code, message, status
        super().__init__(message)

@dataclass(frozen=True)
class Autonomy:
    journal_owner: str
    choice_owner: str
    rule_owner: str
    allow_self_wake: bool
    boundary_owner: str

    @classmethod
    def for_tier(cls, tier):
        if type(tier) is not int or tier not in range(6):
            raise LifeError('INVALID_TIER', '档位必须为 0–5')
        return cls('template' if tier == 0 else 'bot', 'preset' if tier < 2 else 'bot',
                   'preset' if tier < 3 else 'bot', tier >= 4, 'policy')

@dataclass(frozen=True)
class Actor:
    role: Literal['admin', 'bot', 'system']

ADMIN, BOT, SYSTEM = Actor('admin'), Actor('bot'), Actor('system')

def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)

def valid_day(value):
    try:
        parsed = datetime.strptime(value, '%Y-%m-%d')
        if parsed.strftime('%Y-%m-%d') != value: raise ValueError()
    except (ValueError, TypeError):
        raise LifeError('INVALID_DATE', '日期必须为 YYYY-MM-DD')
    return value

def local_day(ms, tz='Asia/Shanghai'):
    return datetime.fromtimestamp(ms / 1000, ZoneInfo(tz)).date().isoformat()

def quiet_at(ms, tz, start, end):
    current = datetime.fromtimestamp(ms / 1000, ZoneInfo(tz)).time().replace(tzinfo=None)
    a, b = time.fromisoformat(start), time.fromisoformat(end)
    if a == b: return False
    return a <= current < b if a < b else current >= a or current < b

def text(value, name, maximum=8000):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise LifeError('INVALID_TEXT', f'{name}不能为空且不能超过{maximum}字')
    return value.strip()
