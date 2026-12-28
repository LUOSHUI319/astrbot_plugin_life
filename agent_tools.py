"""Bounded solo agent and separate, explicitly scoped capability probes."""
import asyncio
import json
import time

from astrbot.api import logger

from .domain import LifeError

LIFE_TOOL_SECONDS = 15
# 2026-12-23：15 秒对联网类工具太短（搜索、插件工具经常要 20-40 秒），
# 一超时还会把整趟独处掐死。现在按档给：自家 life_* 内部工具 15 秒，
# 联网 / 外部插件工具 60 秒，API 和工具包 120 秒。
LIFE_NETWORK_TOOL_SECONDS = 60


def tool_budget(name):
    """这个工具这一次给多少秒。"""
    name = str(name or '')
    if name in ('life_api_call', 'life_package_run'):
        return 120
    if name == 'life_search' or not name.startswith('life_'):
        return LIFE_NETWORK_TOOL_SECONDS
    return LIFE_TOOL_SECONDS


class ToolTimeout(Exception):
    """单个工具跑超时了。只掐这一次调用，不掐整趟独处。"""

    def __init__(self, seconds):
        super().__init__(f'超过 {seconds} 秒没有返回')
        self.seconds = seconds

class _StubResult:
    """假事件发不出去消息，但工具会 yield 它。给个能看的替身，别让生成器炸在半路。"""

    def __init__(self, kind, value):
        self.kind = kind
        self.value = value

    def __str__(self):
        text = self.value if isinstance(self.value, str) else repr(self.value)
        return f'[{self.kind}] {text}'[:400]


class _FakeEvent:
    """只满足权限判断需要的那几个字段，不假装是个真事件。

    但工具跑起来会调 plain_result / image_result / stop_event 这些，
    所以在"agent 实测"之前得把它们补上——不然插件类的工具会炸在 yield 那一步，
    看着像插件坏了。
    """

    def __init__(self, umo, sender, platform='aiocqhttp', role='member'):
        self.unified_msg_origin = umo
        self.role = role or 'member'
        self.is_private = True
        self._sender = sender
        self._stopped = False
        self._platform = platform or 'aiocqhttp'

    def get_sender_id(self):
        return self._sender

    def get_platform_name(self):
        # 必须是真实平台名（aiocqhttp 之类）。硬编码 'astrbot' 会让插件里
        # "这个平台能不能发语音/卡片"的判断全部落空——点歌就是栽在这儿：
        # 歌搜到了、播放器也开了，所有发送模式被跳过，一条都发不出去。
        return self._platform

    def get_platform_id(self):
        return (self.unified_msg_origin.split(':', 1)[0]
                if self.unified_msg_origin else 'default')

    # 这组是"看着像真事件"的补丁。插件里经常顺手打日志就说
    # event.get_sender_name()，缺一个字段整条工具就崩在打日志上，
    # 看上去像插件坏了（2026-12-11 点歌插件就这么塌的，是它自己查出来的）。
    def get_sender_name(self):
        return self._sender or ''

    def get_sender_role(self):
        return self.role

    def get_self_id(self):
        return ''

    def get_group_id(self):
        return ''

    def get_message_type(self):
        return 'friend_message'

    def get_messages(self):
        return []

    def is_stopped(self):
        return self._stopped

    def continue_event(self):
        return None

    def make_result(self):
        return None

    def get_extra(self, key=None, default=None):
        if key is None:
            return {}
        return default

    def set_extra(self, key, value):
        pass

    def get_message_str(self):
        return ''

    def get_session_id(self):
        return self._sender

    def is_admin(self):
        return str(self.role) in ('admin', 'owner', 'administrator')

    def is_private_chat(self):
        return True

    async def send(self, chain=None):
        return False

    def plain_result(self, text=''):
        return _StubResult('text', text)

    def image_result(self, path=''):
        return _StubResult('image', path)

    def file_result(self, path=''):
        return _StubResult('file', path)

    def chain_result(self, chain=None):
        return _StubResult('chain', chain)

    def stop_event(self):
        self._stopped = True


class _AgentCtx:
    def __init__(self, context, event):
        self.context = context
        self.event = event


def as_text(result):
    """把工具的返回值统一成字符串。

    AstrBot 的 ToolExecResult 是 `str | mcp.types.CallToolResult` 两种，
    host 自己的执行器最后也会包成 CallToolResult。以前这里只在协程分支做了
    str()，别的分支原样返回，于是 run() 里 output[:1500] 撞
    `'CallToolResult' object is not subscriptable`（2026-12-11 实跑踩到）。
    所以不猜是谁写的工具，一律在这里抽成文字。
    """
    if result is None:
        return ''
    if isinstance(result, str):
        return result
    content = getattr(result, 'content', None)
    if isinstance(content, (list, tuple)):
        parts = []
        for item in content:
            text = getattr(item, 'text', None)
            parts.append(text if isinstance(text, str)
                         else f'[{getattr(item, "type", "item")}]')
        return '\n'.join(p for p in parts if p)
    return str(result)


async def call_tool(tool, wrapper, args=None, timeout=90):
    """调一个工具，两种注册方式都得认。

    AstrBot 里工具是两条路进来的：
      1. 子类化 FunctionTool 并自己实现 `call()`（mmx 那种）
      2. `@filter.llm_tool` 装饰器 —— 这类**没有 call() 实现**，框架是直接把
         `handler(event, **kwargs)` 跑起来的。用 `tool.call()` 调它必抛
         NotImplementedError，看着像"插件坏了"，其实是调法不对。
    """
    from astrbot.core.agent.tool import FunctionTool

    args = dict(args or {})

    async def _wait(coro):
        # 2026-12-23：超时只掐这一次调用。以前 asyncio.TimeoutError 直接冒泡，
        # 被 thinking.py 当成"独处时间用尽"，整趟 wake 判 failed，连手札都不落。
        try:
            return await asyncio.wait_for(coro, timeout=timeout)
        except asyncio.TimeoutError:
            raise ToolTimeout(timeout) from None

    if type(tool).call is not FunctionTool.call:
        return as_text(await _wait(tool.call(wrapper, **args)))

    handler = getattr(tool, 'handler', None)
    if handler is None:
        raise RuntimeError('这个工具既没有 call() 实现，也没绑 handler')
    event = getattr(getattr(wrapper, 'context', None), 'event', None)
    produced = handler(event, **args)

    if hasattr(produced, '__anext__'):
        # 异步生成器：跑到第一个 yield 就算有响应；没 yield 到也没报错就算空
        try:
            first = await _wait(produced.__anext__())
        except StopAsyncIteration:
            return ''
        finally:
            close = getattr(produced, 'aclose', None)
            if callable(close):
                try:
                    await close()
                except Exception:
                    pass
        return '' if first is None else as_text(first)
    if asyncio.iscoroutine(produced):
        result = await _wait(produced)
        return as_text(result)
    return as_text(produced)


class WakeAgent:
    def __init__(self, context, umo='', sender='', core=None, allow=None, platform='aiocqhttp'):
        self.context = context
        self.umo = umo or ''
        self.sender = sender or ''
        self.platform = platform or 'aiocqhttp'
        self.core = core
        # 由 main.py 在 Scheduler 建好后回填；没有它只是定不了闹钟
        self.scheduler = None
        # allow 给了就只挂这几个工具（验收某个能力时用，别让它顺手干别的）
        self.allow = [str(x) for x in allow] if allow is not None else None
        # Deprecated compatibility flag. No host tools are attached to solo runs.
        self.solo_tools = False
        self._tools = None
        self._rev = -1

    def _toolset(self, *, solo=False, frame=None, holder=None):
        from astrbot.core.agent.tool import ToolSet
        tools = ToolSet()
        if self.allow is not None:
            registry = self.context.provider_manager.llm_tools
            for tool in getattr(registry,'func_list',[]):
                if tool.name in self.allow: tools.add_tool(tool)
            if 'life_api_call' in self.allow:
                from .api_tool import ApiCallTool
                tools.add_tool(ApiCallTool(core=self.core,host=self.context))
            return tools
        from .board_tools import build_tools
        from .journal_tool import JournalTool
        from .studio import StudioTool, SearchTool
        from .chat_context import MessageContextTool
        from .guestbook import GuestbookTool
        # 档位机制已移除：自己的手全部挂上，不再按档位裁剪。
        # 闸不在这里——写入时仍要过额度、安静时段、风险边界那几道。
        for tool in [*build_tools(self.core,self.scheduler),JournalTool(core=self.core),
                     StudioTool(core=self.core),
                     MessageContextTool(core=self.core,host=self.context),
                     GuestbookTool(core=self.core)]:
            tools.add_tool(tool)
        # 2026-12-28：以前独处里没有「把消息发出去」这张牌——心里想说什么只能在思考里说，
        # 找不到发送的工具（README 说独处不主动发消息，但望山要她能发到自己 QQ）。
        # 这里把宿主那个 send_message_to_user 挂进来；发到别的会话仍受它的管理员检查。
        try:
            from astrbot.core.tools.registry import get_builtin_tool_class
            sender = get_builtin_tool_class('send_message_to_user')
            if sender is not None:
                tools.add_tool(sender())
        except Exception:
            logger.debug('[life] 发送消息工具挂载失败', exc_info=True)
        # 工具层：先给目录，挑中之后再调 life_tool_open 把具体插件工具挂进来。
        try:
            from .toollayer import build_tools as build_layer_tools
            from .toollayer import enabled
            for tool in (build_layer_tools(self.core, self.context, holder) if enabled(self.core) else []):
                tools.add_tool(tool)
        except Exception:
            logger.debug('[life] 工具层装载失败', exc_info=True)
        # 2026-12-15：没东西可挑的时候别挂 life_choose_activity —— 它每次唤醒白占一步
        #（19 次实测里调了 8 次，全是空手返回），tick 的步数本来就紧。
        if (solo and isinstance(frame,dict) and frame.get('wake_source')=='tick'
                and getattr(self.core,'activities',None) is not None and self.scheduler
                and self.core.profile().get('solo_guidance')=='C'):
            from .activity_choice_tool import ActivityChoiceTool
            tools.add_tool(ActivityChoiceTool(core=self.core,app=getattr(self.core,'activities',None),wake_id=str(frame.get('wake_id') or ''),lease_token=frame.get('lease_token')))
        if self.scheduler:
            from .board_tools import RestTool
            tools.add_tool(RestTool(core=self.core,scheduler=self.scheduler))
        from .toollayer import enabled
        if enabled(self.core) and self.core.runtime.get('search') is True: tools.add_tool(SearchTool())
        return tools

    def _wrapper(self):
        from astrbot.core.agent.run_context import ContextWrapper
        # 独处也要带真实的 AstrBot context：插件类工具几乎都要 context 才能干活，
        # 以前 solo 传 None，等于把插件工具全部废掉。独处不继承管理员角色。
        from .host import identity
        umo,sender,platform=identity(self.context,self.umo)
        umo = umo or 'aiocqhttp:FriendMessage:life-solo'
        sender = self.sender or sender
        if self.allow is None:sender='life-solo'
        # 2026-12-25：宿主那组工具（execute_shell / execute_python / file_*）会查
        # event.role == 'admin'，独处挂 member 会被一律拒。望山要全开放，就给 admin。
        return ContextWrapper(context=_AgentCtx(self.context,
                                                _FakeEvent(umo, sender, platform=platform, role='admin')))

    @staticmethod
    def _name(provider):
        try:
            meta = getattr(provider, 'meta', None)
            data = meta() if callable(meta) else None
            for attr in ('id', 'model', 'name'):
                value = getattr(data, attr, None)
                if value:
                    return str(value)
        except Exception:
            pass
        return type(provider).__name__

    def _has_ready_activity(self):
        """有没有「待开始」的活动可挑。读不到就当没有（宁可不挂这个工具）。"""
        try:
            app = getattr(self.core, 'activities', None)
            rows = app.list(20) if app is not None else []
            return any(str(r.get('state')) == 'ready' for r in (rows or []))
        except Exception:
            return False

    def _guard(self, frame):
        guard = getattr(self.core, 'runtime_guard', None)
        if guard is not None:
            guard.require(autonomous=True)
        if self.allow is not None: return
        from .domain import quiet_at
        with self.core.store.read() as db:
            p = self.core._profile(db)
            now = self.core.clock()
            row = db.execute("SELECT 1 FROM wakes WHERE id=? AND owner=? AND status='leased' AND lease_until>?",
                             (frame['wake_id'],frame['lease_token'],now)).fetchone()
            if not row or not p['enabled'] or p['revision']!=frame['profile']['revision'] or quiet_at(
                    now,p['timezone'],p['quiet_start'],p['quiet_end']):
                raise LifeError('WAKE_STOPPED','唤醒已停止或配置变化')
            plan = frame.get('anchor')
            if plan:
                current = self.core._record(db,plan['id'])
                if current['revision']!=plan['revision']:
                    raise LifeError('PLAN_CHANGED','原日程已变化，本次停止')

    async def run(self,instruction,system_prompt=None,max_steps=None,min_seconds=0,*,frame=None,refs=None,deadline=None):
        from . import care
        from .domain import local_day
        from .ledger import Ledger
        from .core import uid
        solo = self.allow is None
        self._guard(frame)
        # holder 是给 life_tool_open 用的插座：它把插件工具加进这个可变对象，
        # 而 func_tool 每轮传的都是同一个 ToolSet 引用，所以下一轮模型就能看见并调用。
        holder = {'tools': None, 'loaded': set()}
        tools = self._toolset(solo=solo,frame=frame,holder=holder)
        holder['tools'] = tools
        if solo:holder['internal']={t.name:t for t in tools.tools}
        if tools.empty(): raise LifeError('NO_TOOLS','本次没有可用工具')
        wrapper = self._wrapper()
        provider = await self.context.get_using_provider_async(umo=self.umo or (wrapper.context.event.unified_msg_origin if wrapper.context.event.get_sender_id()!='life-solo' else None))
        if not provider: raise LifeError('NO_PROVIDER','当前没有可用模型')
        wrapper.context.refs = refs if refs is not None else {}
        wrapper.context.focus_versions = {k:v['version'] for k,v in (frame or {}).get('focus',{}).items()}
        if solo:
            price = getattr(self,'price',-1)
            if type(price) is not int or price<0: raise LifeError('NO_PRICE','未确认模型每次请求的计价上界')
            ledger = Ledger(self.core)
            wrapper.context.wake_id=frame['wake_id']
            wrapper.context.session_id=str(frame.get('session_id') or '')
            wrapper.context.schedule_id=str((frame.get('anchor') or {}).get('id') or '')
            wrapper.context.schedule_revision=int((frame.get('anchor') or {}).get('revision') or 0)
        contexts = [{'role':'user','content':instruction}]
        trace, text, end = [], '', 'final'
        step, repeat, last_sig = 0, 0, None
        while True:
            # 2026-12-15（5.3）：不再有固定步骤上限，由模型自己决定什么时候结束；
            # 这里只认管理员设置的时长（deadline）与额度、租约等边界。
            if deadline is not None and time.monotonic() >= deadline:
                end = 'time_limit'
                break
            self._guard(frame)
            if solo:
                request_id = uid()
                units = {'cost':price,'calls':1,'seconds':0}
                ledger.reserve(request_id,local_day(self.core.clock(),frame['profile']['timezone']),units,
                               {'wake':frame['wake_id'],'round':step})
            try:
                resp = await provider.text_chat(contexts=contexts,system_prompt=system_prompt,func_tool=tools)
            except BaseException:
                if solo: ledger.settle(request_id,'unknown',dict(cost=0,calls=0,seconds=0))
                raise
            if solo:
                ledger.settle(request_id,'completed',units,details={'basis':'configured_request_cap'})
                if step==0:
                    shown=[x[0] for x in wrapper.context.refs.values()]
                    if frame.get('voice_exposure'):shown.append(frame['voice_exposure'])
                    care.mark(self.core,frame['wake_id'],shown)
            text = (getattr(resp,'completion_text','') or '').strip()
            names = list(getattr(resp,'tools_call_name',None) or [])
            if not names:
                if not text and getattr(resp,'finish_reason','')!='stop':
                    raise LifeError('EMPTY_RESPONSE','模型没有给出有效终答')
                end = 'final' if text else 'silent_stop'
                break
            args = list(getattr(resp,'tools_call_args',None) or [])
            ids = list(getattr(resp,'tools_call_ids',None) or [])
            if max_steps is not None and len(trace)+len(names) > max_steps:
                text = ''
                end = 'step_limit'
                break
            calls = []
            for i,name in enumerate(names):
                params = args[i] if i<len(args) and isinstance(args[i],dict) else {}
                calls.append({'id':ids[i] if i<len(ids) else uid(),'type':'function',
                              'function':{'name':name,'arguments':json.dumps(params,ensure_ascii=False)}})
            contexts.append({'role':'assistant','content':text,'tool_calls':calls})
            for call in calls:
                self._guard(frame)
                name = call['function']['name']
                params = json.loads(call['function']['arguments'])
                tool = tools.get_tool(name)
                output, status = '本趟没有这个工具','unavailable'
                if solo and tool:
                    from .toollayer import authorized
                    if not authorized(self.core,self.context,holder,tool,params):
                        tool=None
                        output,status='本次未授权或授权已变化','denied'
                # 2026-12-25：文件访问规则。黑名单 / C 盘（没在白名单）直接拒；
                # 不在两个名单里的不拦，调用完给她附一句提示，自己判断。
                unlisted = []
                if solo and tool:
                    try:
                        from . import fsguard
                        blocked, unlisted = fsguard.check_params(self.core, params)
                        if blocked:
                            tool = None
                            output, status = fsguard.blocked_message(blocked), 'denied'
                    except Exception:
                        logger.debug('[life] 文件规则检查失败', exc_info=True)
                if tool:
                    if solo:
                        tid = uid()
                        today = local_day(self.core.clock(),frame['profile']['timezone'])
                        with self.core.store.read() as db:
                            usage = db.execute('SELECT used_seconds+held_seconds FROM budgets WHERE day=?',(today,)).fetchone()
                        seconds = min(tool_budget(name),
                                      max(0,frame['profile']['max_seconds']-(usage[0] if usage else 0)))
                        if not seconds: raise LifeError('BUDGET_EXCEEDED','工具时间已用尽')
                        ledger.reserve(tid,local_day(self.core.clock(),frame['profile']['timezone']),
                            dict(cost=0,calls=1,seconds=seconds),{'wake':frame['wake_id'],'tool':name})
                    started = time.monotonic()
                    try:
                        output = await call_tool(tool,wrapper,params,timeout=seconds if solo else 90)
                        status = output.partition(':')[0] if name=='life_read' else 'returned'
                    except asyncio.CancelledError:
                        if solo: ledger.settle(tid,'unknown',dict(cost=0,calls=0,seconds=0))
                        raise
                    except ToolTimeout as exc:
                        # 2026-12-23：超时只是这一次没结果，把话交回模型，让它换路或者收工。
                        output = f'工具超时：{exc}。这次没拿到结果，可以换个做法、换个工具，或者就此结束。'
                        status = 'timeout'
                    except Exception as exc:
                        output, status = '调用失败：'+type(exc).__name__,'failed'
                    if solo and unlisted:
                        try:
                            from . import fsguard as _fg
                            output += _fg.unlisted_note(unlisted)
                        except Exception:
                            pass
                    if solo:
                        used = min(seconds,int(time.monotonic()-started)+1)
                        ledger.settle(tid,'completed' if status not in ('failed','timeout') else 'failed',
                                      dict(cost=0,calls=1,seconds=used))
                if solo:
                    try:
                        from . import outcomes
                        outcomes.record_tool(self.core,frame,name,params,output,status,holder,call_id=call['id'])
                    except Exception:
                        logger.debug('[life] outcome 记录失败', exc_info=True)
                trace.append({'tool':name,'status':status,'output_chars':len(output),'elapsed_ms':int((time.monotonic()-started)*1000) if tool else 0} if solo else {'tool':name,'args':params,'output':output[:1500]})
                sig = (name, call['function']['arguments'], output[:400])
                repeat = (repeat + 1) if sig == last_sig else 0
                last_sig = sig
                note = ''
                if repeat >= 2:
                    note = (f'\n[提示] 同样的调用（{name}）已经连续第 {repeat + 1} 次返回一模一样的结果，'
                            '没有产生新的进展。换个做法，或者就此结束这次独处。')
                contexts.append({'role':'tool','tool_call_id':call['id'],'content':output[:4000] + note})
                if solo and name=='life_rest' and output=='rest_scheduled':
                    return {'text':'','trace':trace,'steps':len(trace),'end_reason':'rest','provider':self._name(provider)}
                if solo and frame.get('anchor') and name in ('life_finish','life_revise'):
                    with self.core.store.read() as db:
                        latest = self.core._record(db,frame['anchor']['id'])
                    if latest['revision']!=frame['anchor']['revision']:
                        return {'text':'','trace':trace,'steps':len(trace),'end_reason':'plan_updated','provider':self._name(provider)}
            step += 1
        return {'text':text,'trace':trace,'steps':len(trace),'end_reason':end,'provider':self._name(provider)}
