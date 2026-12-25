"""把一次唤醒伪装成真实会话，让所有插件都有机会往提示词里写东西。

为什么要伪装：唤醒不是消息，没有事件。但 AstrBot 的提示词是**插件一层层加上去**的
（从绫的感知/记忆/人格三段注入、长夜时段提示、空间提示……），直接拿 provider 说话，
等于把这些全部跳过了，醒过来的那个东西就只是个裸模型。

所以这里造一个最小的事件替身，按 `default:FriendMessage:<管理员ID>` 的身份，
把 `on_llm_request` 钩子挨个跑一遍，把它们写进 `system_prompt` 和
`extra_user_content_parts` 的内容原样收下来。

只读不写：这个替身事件不会进队列、不会产生消息、不会落库。
"""
import logging

logger = logging.getLogger(__name__)


class _NoTrace:
    """事件轨迹的哑对象。call_event_hook 会往里记东西，这里全吞掉。"""

    def record(self, *args, **kwargs):
        return None

    def __getattr__(self, name):
        return lambda *args, **kwargs: None


class WakeEvent:
    """够用的假事件：只实现插件判断"这是谁、在哪个平台、是不是私聊"要的接口。"""

    def __init__(self, umo='', sender='', platform='aiocqhttp', text=''):
        self.unified_msg_origin = umo
        self.role = 'admin'
        self.is_private = True
        self.is_at_or_wake_command = False
        self.is_wake = False
        self.message_str = text
        self.plugins_name = None
        self.session_id = str(sender) if sender else ''
        self.trace = _NoTrace()
        self._sender = str(sender) if sender else ''
        self._platform = platform
        self._extras = {}

    # —— 身份 ——
    def get_platform_name(self):
        return self._platform

    def get_platform_id(self):
        return self.unified_msg_origin.split(':', 1)[0] if self.unified_msg_origin else 'default'

    def get_sender_id(self):
        return self._sender

    def get_sender_name(self):
        return ''

    def get_sender_role(self):
        return 'admin'

    def get_self_id(self):
        return ''

    def get_session_id(self):
        return self.session_id

    def get_group_id(self):
        return ''

    def is_admin(self):
        return True

    # —— 消息 ——
    def get_message_str(self):
        return self.message_str

    def get_messages(self):
        return []

    def get_message_type(self):
        return 'friend_message'

    # —— 杂项，插件偶尔会碰 ——
    def get_extra(self, key=None, default=None):
        if key is None:
            return dict(self._extras)
        return self._extras.get(key, default)

    def set_extra(self, key, value):
        self._extras[key] = value

    def is_stopped(self):
        return False

    def stop_event(self):
        return None

    def continue_event(self):
        return None

    def plain_result(self, text):
        return text

    def make_result(self):
        return None


class WakeRequest:
    """伪造的 LLM 请求：插件往这两个字段里写，我们把结果收下来。"""

    def __init__(self, prompt=''):
        self.system_prompt = ''
        self.prompt = prompt
        self.contexts = []
        self.extra_user_content_parts = []
        self.func_tool = None
        self.image_urls = []
        self.audio_urls = []
        self.conversation = None
        self.session_id = ''


def parts_text(parts):
    """把临时内容块拼成一段文本。"""
    out = []
    for part in parts or []:
        if isinstance(part, dict):
            text = part.get('text') or part.get('content')
        else:
            text = getattr(part, 'text', None) or getattr(part, 'content', None)
        if text:
            out.append(str(text).strip())
    return '\n\n'.join(x for x in out if x)


async def collect(event, prompt=''):
    """跑一遍所有 on_llm_request 钩子。

    Returns:
        (req, applied)：req 里是拼好的 system_prompt 和临时块；
        applied 是成功注入的钩子名，用于确认到底谁写了东西。
    """
    req = WakeRequest(prompt)
    applied = []
    try:
        from astrbot.core.star.star_handler import EventType, star_handlers_registry
    except Exception as exc:
        logger.warning(f'[life] 拿不到钩子注册表: {exc!r}')
        return req, applied
    try:
        handlers = list(star_handlers_registry.get_handlers_by_event_type(
            EventType.OnLLMRequestEvent))
    except Exception as exc:
        logger.warning(f'[life] 枚举 on_llm_request 钩子失败: {exc!r}')
        return req, applied
    for handler in handlers:
        fn = getattr(handler, 'handler', None)
        if fn is None:
            continue
        name = getattr(handler, 'handler_name', '') or ''
        try:
            result = fn(event, req)
            if hasattr(result, '__await__'):
                await result
            applied.append(name)
        except Exception as exc:
            # 单个插件注入失败不该拖垮整次唤醒
            logger.debug(f'[life] 注入钩子 {name} 失败: {exc!r}')
    return req, applied
