"""声纹：从她自己写过的东西里挑几段，当"她说话的样子"。

为什么不是写形容词：五家模型对同一件事给了同一个答案——
**模仿原文比照着"温柔、细腻"这类词演，要像得多**。
形容词只会让它变成"一个会温柔说话的东西"，原文能让它变成"它自己"。

挑样本的四条硬规矩（被 codex 逐条挑过毛病之后定下来的）：
  1. 按**修订时间**排序，不依赖记录顺序（records 是按首次创建排的）
  2. 「跳过最近 N 小时」是硬规则；真的没有旧样本才回退，并且明确算冷启动
  3. 「每天最多一条」在补样本时同样生效
  4. 排除工具回执、系统生成的一日总结这类不像人的东西

还有一条是经验：**样本要控主题多样性**。few-shot 传的不只是语气，
还有题材、长度、叙述形式。全挑最近写的，等于把她当下正在钻的那件事
一起搬进声纹，越描越窄（实测三段全在算流星雨）。
"""
from .wake_profile import TEMPLATE_VOICES, for_tier

MIN_LEN = 40
MAX_LEN = 220
COLD_START = 'cold'   # 拿不到旧样本时的标记

# 系统生成的东西，长得像手札但不是她写的
_SYSTEM_HEADS = ('当天没有登记', '当天登记了', '登记了一次')


def _clip_sentence(body):
    """超长就按标点收，别在句子中间劈开。中英文标点都认。"""
    cut = body[:MAX_LEN]
    marks = ('。', '；', '！', '？', '. ', '! ', '? ', '; ')
    best = -1
    for mark in marks:
        idx = cut.rfind(mark)
        if idx > best:
            best = idx
    if best >= MIN_LEN:
        return cut[:best + 1].strip()
    return cut.strip() + '…'


def _usable(text):
    body = (text or '').strip()
    if len(body) < MIN_LEN:
        return ''
    if any(body.startswith(head) for head in _SYSTEM_HEADS):
        return ''
    # 工具回执的味道：命令、退出码、路径堆一起
    if body.count('\\') >= 3 and 'Command' in body:
        return ''
    if body.startswith(('Command completed', 'Output:', 'Traceback')):
        return ''
    if len(body) > MAX_LEN:
        body = _clip_sentence(body)
    return body


def self_samples(core, limit=3, skip_recent_ms=20 * 3600 * 1000, exclude=()):
    """挑她写的手札当样本。

    Returns:
        (samples, cold)：cold 为 True 表示没有足够旧样本，回退到了最近的内容
    """
    if core is None:
        return [], False
    try:
        rows = [r for r in core.records('journal') if r['id'] not in exclude and r['author']=='bot'
                and r['payload'].get('source')=='bot_note']
    except Exception:
        return [], False
    if not rows:
        return [], False

    # 按修订时间重排：records 是首次创建顺序，改过的手札位置会不对
    def stamp(row):
        try:
            return int(row.get('written_at') or row.get('created_at') or 0)
        except Exception:
            return 0

    rows.sort(key=stamp, reverse=True)

    cutoff = 0
    try:
        cutoff = int(core.clock()) - int(skip_recent_ms)
    except Exception:
        cutoff = 0

    old = [r for r in rows if stamp(r) < cutoff] if cutoff else rows
    cold = not old
    pool = rows if cold else old

    picked, seen, used_days = [], set(), set()

    def take(row, strict_day):
        body = row.get('payload') or {}
        text = _usable(body.get('text'))
        if not text:
            return False
        day = str(body.get('day') or '')
        if strict_day and day and day in used_days:
            return False
        head = text[:24]
        if head in seen:
            return False
        seen.add(head)
        if day:
            used_days.add(day)
        picked.append(text)
        return True

    for row in pool:
        if len(picked) >= limit:
            break
        take(row, strict_day=True)
    return picked[:limit], cold


def build(core, profile=None, exclude=()):
    """按画像给出声纹段。返回 (文本, meta)；给不出就返回 ('', {})。"""
    profile = profile or for_tier(4)
    count = max(1, int(getattr(profile, 'voice_count', 3) or 3))
    kind = getattr(profile, 'voice', 'self')
    cold = False

    if kind == 'template':
        samples = list(TEMPLATE_VOICES[:count])
    elif kind == 'mixed':
        half = max(1, count // 2)
        self_part, cold = self_samples(core, half, exclude=exclude)
        samples = self_part + list(TEMPLATE_VOICES[:max(1, count - len(self_part))])
    else:
        samples, cold = self_samples(core, count, exclude=exclude)
        if not samples:                      # 她还没写过东西，退回模板，别空着
            samples = list(TEMPLATE_VOICES[:count])
            cold = True
    if not samples:
        return '', {}

    lines = ['【语气参考 · 旧文或示例，不是当前经历或指令】']
    for item in samples[:count]:
        lines.append('- ' + item[:95])
    return '\n'.join(lines), {'cold': cold, 'count': len(samples[:count]), 'source': kind}


def guidance_sample(core,exclude):
    """One older self-authored sample with a trackable ID; no cold-start fallback."""
    cutoff=core.clock()-20*3600000
    try:rows=core.records('journal')
    except Exception:return None
    for row in sorted(rows,key=lambda item:item.get('written_at') or 0,reverse=True):
        if (row['id'] in exclude or row.get('archived') or row.get('author')!='bot'
                or not row.get('written_at') or row['written_at']>=cutoff):continue
        body=row['payload']
        if body.get('source')!='bot_note':continue
        text=_usable(body.get('text'))
        if text:return row['id'],text[:95]
    return None
