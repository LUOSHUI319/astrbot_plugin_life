"""让唤醒时的"我"能自己写手札。

life 的核心是"安排 → 真做过 → 记下来"。前两步现在能走了，
最后一步之前没有口子——模型只能在自己的思考里说"今天读了点什么"，
那些话进不了手札，页面也就看不到。

这个工具补上这一步：它直接往 records 里写一条 `note` 级手札，
写完立刻出现在生活页面的「手札」里。

刻意不做成"想好了自动落盘"：
写不写、写什么，得是它自己按下那个键。
"""
import asyncio
import uuid
from dataclasses import dataclass, field
from typing import Any

from astrbot.core.agent.tool import FunctionTool

from .domain import BOT, LifeError, local_day


@dataclass
class JournalTool(FunctionTool):
    name: str = 'life_write_journal'
    description: str = (
        '往生活插件里写一条手札，写完立刻出现在生活页面的「生活记忆」里，'
        '也会同步给「从绫开始」当作你自己的记忆。'
        '有真正想留下来的事、或者一句没头没尾的感想，就用它。'
        '这是写给自己的，不是汇报，别写"我已完成任务"这种话。'
        '一天里可以写多条。'
        'importance 是这条在你心里的分量，1 很轻 / 3 平常 / 5 记牢——自己定级，别一律填 3。'
        'tool / topic 是标签：这条写的事用到了什么本事、属于哪个主题，填得上就填。'
        'media 是这条的附件：自己画的图、刚做好的视频，把本地绝对路径填进来；'
        '想留一个网址也放这儿。图会收进生活插件里，在页面上跟着手札一起显示。'
        '要改旧的那条，填 record_id（life_board 里的本次编号）；不填就是新写一条。'
    )
    parameters: dict = field(default_factory=lambda: {
        'type': 'object',
        'properties': {
            'record_id': {
                'type': 'string',
                'description': '要修改的旧手札编号（life_board 给出的那个）。不填就是新写一条',
            },
            'text': {
                'type': 'string',
                'description': (
                    '手札正文，第一人称，别超过 2000 字。'
                    '想配图的话，在正文里写 {{1}}、{{2}}（就是第几个附件），图会落在那个位置：'
                    '标记单独占一行＝整段的大图；写在某一句话后面＝贴在那一句边上的小图；'
                    '{{1,2}} 写在同一处＝两张并排。不写标记，附件就排在正文最后。'
                ),
            },
            'unfinished': {
                'type': 'string',
                'description': '还惦记着、没做完的事。可以不填',
            },
            'importance': {
                'type': 'integer',
                'minimum': 1,
                'maximum': 5,
                'description': '这条手札的重要程度，1 很轻 / 3 平常 / 5 记牢。自己定级，别一律填 3',
            },
            'tool': {
                'type': 'string',
                'description': '工具标签：这条写的事用到了什么本事（能力名，多个用逗号）。可不填',
            },
            'topic': {
                'type': 'string',
                'description': '主题标签：这条写的事属于哪个主题（主题名或编号）。可不填',
            },
            'media': {
                'type': 'array',
                'items': {'type': 'string'},
                'description': (
                    '这条手札的配图 / 视频 / 链接，最多 6 个。'
                    '填本地文件的绝对路径（图片或视频），或者一个 http(s) 网址。'
                    '可以带一句说明：写成 "路径 | 说明"。可不填。'
                ),
            },
        },
        'required': [],
    })
    core: Any = None

    @staticmethod
    def _media_entries(raw):
        """模型给的附件可能是一串、一段换行文本，也可能带 "路径 | 说明"。"""
        if raw in (None, '', []):
            return []
        if isinstance(raw, str):
            raw = [line for line in raw.splitlines() if line.strip()]
        if not isinstance(raw, list):
            raw = [raw]
        entries = []
        for item in raw:
            if isinstance(item, dict):
                entries.append(item)
                continue
            text = str(item or '').strip()
            if not text:
                continue
            path, _, caption = text.partition('|')
            path, caption = path.strip(), caption.strip()
            if not path:
                continue
            entries.append({'path': path, 'caption': caption} if caption else {'path': path})
        return entries

    async def call(self, context, **kwargs) -> str:
        text = str(kwargs.get('text') or '').strip()
        tag = str(kwargs.get('record_id') or kwargs.get('tag') or '').strip()
        if not text and not tag:
            return '正文是空的，没写。'
        if self.core is None:
            return '生活核心没接上，写不了。'
        # 重要程度是「让 bot 自己定」，但不强制：没填就留空（从绫那边显示"未标"）。
        # 硬要求必填会把一次正常的写手札拖成两步（先被拒、再补字段），
        # 而 tick 唤醒的步数上限本来就紧。填了就必须是 1–5。
        importance = kwargs.get('importance')
        if importance is not None and (type(importance) is not int or not 1 <= importance <= 5):
            return '重要程度要给 1–5 的整数（1 很轻、5 记牢），或者先不填。'
        unfinished = str(kwargs.get('unfinished') or '').strip()[:4000]
        tag_tool = str(kwargs.get('tool') or '').strip()[:200]
        raw_topic = str(kwargs.get('topic') or '').strip()[:80]
        notice = ''
        topic_id = ''
        if raw_topic:
            def _look():
                with self.core.store.read() as db:
                    hit = db.execute('SELECT id FROM topics WHERE id=? OR name=?',
                                     (raw_topic, raw_topic)).fetchone()
                return hit[0] if hit else ''
            try:
                topic_id = await asyncio.to_thread(_look)
            except Exception:
                topic_id = ''
            if not topic_id:
                notice = f'（主题「{raw_topic}」没找到，这条没标主题）'
        # 附件：路径或网址，可以写 "路径 | 一句说明"。文件在 journal_media 里落盘收好。
        media, media_notes = [], []
        raw_media = kwargs.get('media')
        try:
            entries = self._media_entries(raw_media)
            if entries:
                from .journal_media import normalise
                media, media_notes = await asyncio.to_thread(normalise, entries)
        except LifeError as exc:
            return f'附件没收：{exc.message}'
        except Exception as exc:
            media_notes.append(f'附件没收成：{type(exc).__name__}')
        extra = ''.join(' ' + n for n in media_notes if n)
        if media:
            from .journal_media import describe
            media_note = '，附了' + describe(media)
        else:
            media_note = ''

        # 改旧的那条：编号来自 life_board，解析成 (record_id, revision) 再回写。
        if tag:
            from .board_tools import resolve
            key = resolve(context, tag)
            if not key:
                return f'编号 {tag} 对不上，先 life_board 看一眼再来改。'
            try:
                def revise():
                    with self.core.store.read() as db:
                        row = self.core._record(db, key[0])
                    if row['kind'] != 'journal' or row['archived']:
                        raise LifeError('INVALID_RECORD', '不是可改的手札')
                    body = dict(row['payload'])
                    if text: body['text'] = text[:8000]
                    if 'unfinished' in kwargs: body['unfinished'] = unfinished
                    if importance is not None: body['importance'] = importance
                    if tag_tool: body['tool'] = tag_tool
                    if topic_id: body['topic'] = topic_id
                    if media:
                        merged = list(body.get('media') or [])
                        seen = {x.get('src') or x.get('url') for x in merged}
                        for item in media:
                            key_ = item.get('src') or item.get('url')
                            if key_ in seen: continue
                            seen.add(key_); merged.append(item)
                        body['media'] = merged[:6]
                    if not str(body.get('text') or '').strip():
                        raise LifeError('INVALID_RECORD', '手札正文不能是空的')
                    return self.core.put(BOT, 'journal', body,
                                         'bot-note-' + uuid.uuid4().hex[:12], key[0], key[1])
                row = await asyncio.to_thread(revise)
                tail = f"，重要度 {importance}" if importance is not None else ""
                layout = ''
                if (row.get('payload') or {}).get('media'):
                    from .journal_media import review
                    layout = review(str((row.get('payload') or {}).get('text') or ''),
                                    len(row['payload']['media']))
                return (f"改好了（手札 {row['id'][:8]}，第 {row['revision']} 版{tail}{media_note}）。"
                        + notice + extra + (('\n' + layout) if layout else ''))
            except LifeError as exc:
                return f'没改成：{exc.message}'
            except Exception as exc:
                return f'没改成：{exc!r}'[:200]

        try:
            profile = await asyncio.to_thread(self.core.profile)
            day = local_day(self.core.clock(), profile['timezone'])
            payload = {
                'day': day,
                'level': 'note',
                'text': text[:8000],
                'unfinished': unfinished,
                'checkpoint': {},
                'selected': False,
            }
            if importance is not None: payload['importance'] = importance
            if tag_tool: payload['tool'] = tag_tool
            if topic_id: payload['topic'] = topic_id
            if media: payload['media'] = media
            row = await asyncio.to_thread(
                lambda: self.core.put(BOT, 'journal', payload,
                                      'bot-note-' + uuid.uuid4().hex[:12]))
            tail = f"，重要度 {importance}" if importance is not None else ""
            layout = ''
            if media:
                from .journal_media import review
                layout = review(text, len(media))
            return (f"记下了（{day}，手札 {row['id'][:8]}{tail}{media_note}）。"
                    + notice + extra + (('\n' + layout) if layout else ''))
        except LifeError as exc:
            return f'没写成：{exc.message}'
        except Exception as exc:
            return f'没写成：{exc!r}'[:200]
