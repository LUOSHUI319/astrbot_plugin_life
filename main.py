"""AstrBot adapter. Installs no web server and calls no LLM/tool/provider."""
import asyncio
from pathlib import Path

from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, StarTools, register

from .dev_runtime import validate_root
from .core import LifeCore, uid
from .domain import ADMIN, LifeError
from .scheduler import Scheduler
from .storage import Store
from .runtime_guard import RuntimeGuard
from .migration_preflight import check_existing


@register('astrbot_plugin_life', '洛水 & 望山', '自有日常：日程、手札与自主唤醒', '0.6.0')
class LifePlugin(Star):
    def __init__(self, context: Context, config=None):
        super().__init__(context)
        self.config = config or {}
        self.core = None
        self.scheduler = None
        self.worker = None
        self.runtime_guard = None
        self._lifecycle = asyncio.Lock()
        self.shadow_bridge = None  # no automatic binding or observer enablement

    async def initialize(self):
        async with self._lifecycle:
            await self._start()

    async def _start(self):
        root = validate_root()
        self.dev_paused = root is not None
        path = Path(StarTools.get_data_dir('astrbot_plugin_life')) / 'life.sqlite3'
        if self.dev_paused:
            if not path.resolve().is_relative_to(root):
                raise RuntimeError('Life dev11 database outside sandbox')
            self.config = {'heartbeat':False, 'initial_enabled':False}
        guard = RuntimeGuard(path).acquire()
        self.runtime_guard = guard
        boot = asyncio.create_task(self._boot(path, guard))
        try:
            await asyncio.shield(boot)
        except BaseException:
            guard.stopping = True
            if not boot.done():
                await asyncio.gather(boot, return_exceptions=True)
            await guard.close()
            self.core = self.worker = None
            raise

    async def _boot(self, path, guard):
        await asyncio.to_thread(check_existing, path)
        if path.exists():
            from .upgrade import snapshot
            await asyncio.to_thread(snapshot,path)
        if self.dev_paused and path.exists():
            from .legacy_backup import before_upgrade
            await asyncio.to_thread(before_upgrade, path)
        self.core = await asyncio.to_thread(lambda: LifeCore(Store(path)))
        self.config={**dict(self.config),**self.core.overrides()}
        from .activity_app import ActivityApp
        self.core.diary_persona = self.diary_persona
        self.core.activities = ActivityApp(self.core.store, self.core.clock)
        await asyncio.to_thread(self.core.activities.recover)
        guard.store = self.core.store
        self.core.store.runtime_guard = guard
        self.core.runtime_guard = guard
        # 工具层不在这里实现：读文章、搜索这些由宿主 agent 用自己的工具去做，
        # 插件只负责安排和记账。端口留空，免得两边各写一套抓取逻辑。
        from .execution import Execution
        await asyncio.to_thread(Execution(self.core).recover)
        profile = self.core.profile()
        if self.dev_paused:
            guard.paused = True
            self.core.dev_paused = True
            if profile['enabled']:
                await asyncio.to_thread(self.core.configure, ADMIN, {'enabled':False}, profile['revision'], uid())
                profile = self.core.profile()
        # Schema config supplies installation defaults; persisted admin changes win thereafter.
        if profile['revision'] == 1:
            # 档位不再初始化：运行期固定完全模式（core._profile 里统一覆盖）。
            await asyncio.to_thread(self.core.configure, ADMIN,
                {'enabled': bool(self.config.get('initial_enabled', False))},
                profile['revision'], 'host-initial-config')
        # 2026-12-15（5.3）：旧的独立心跳开关已并入「间隔唤醒」。只有旧心跳、普通排程是关的，
        # 才把它当成间隔唤醒接上，别让原来一直醒着的她忽然不醒了；其它情况不去改管理员设置。
        if (not self.dev_paused and profile['wake_mode'] == 'off'
                and self.config.get('heartbeat') is True):
            try:
                secs = int(self.config.get('heartbeat_interval', 60) or 60)
            except Exception:
                secs = 60
            if secs >= 60 and secs % 60 == 0:
                try:
                    await asyncio.to_thread(self.core.configure, ADMIN,
                        {'wake_mode': 'interval',
                         'wake_spec': {'start': '00:00', 'end': '00:00', 'minutes': secs // 60}},
                        profile['revision'], 'heartbeat-compat')
                    profile = self.core.profile()
                except LifeError:
                    pass
        from .agent_tools import WakeAgent
        from .thinking import Thinker
        from .host import identity,persona
        umo=identity(self.context,str(self.config.get('owner_umo') or ''))[0]
        try:self.core.resolved_persona=(await persona(self.context,self.config,umo or None) or {}).get('name')
        except Exception:self.core.resolved_persona=None
        self.core.collab_state=self.collab_state
        agent = WakeAgent(self.context, umo=umo, core=self.core)
        # 计价上界：默认 0 = 不按微元扣账（能跑起来优先），要真控成本就填具体微元；
        # 填 -1 是"未确认"，会让每次唤醒死在 NO_PRICE。
        agent.price = self.config.get('request_cap_micros', 0)
        agent.search_enabled = self.config.get('solo_search',False) is True
        agent.solo_tools = self.config.get('solo_tools') is True
        self.config['owner_umo']=umo
        self.core.runtime = {'mode':'host','request_cap_micros':agent.price,'search':agent.search_enabled,
                             'solo_tools':agent.solo_tools,
                             # 2026-12-15：独处工具层白名单。空串不开放外部工具。
                             'tool_allow':str(self.config.get('solo_tool_allow') or ''),
                             'solo_prompt':str(self.config.get('solo_prompt') or ''),
                             'solo_activity_hints':str(self.config.get('solo_activity_hints') or ''),
                             'solo_show_activity_hints':self.config.get('solo_show_activity_hints', True) is not False,
                             # 2026-12-25：独处的文件访问规则（默认不动 C 盘 / 黑白名单 / 自定义规则）
                             'fs_block_c':self.config.get('fs_block_c', True) is not False,
                             'fs_allow':str(self.config.get('fs_allow') or ''),
                             'fs_deny':str(self.config.get('fs_deny') or ''),
                             'fs_rules':str(self.config.get('fs_rules') or ''),
                             'heartbeat':bool(self.config.get('heartbeat')),
                             'peer_enabled':bool(self.config.get('use_congling')),
                             # 2026-12-15 设置页「唤醒调试」要用的：间隔、当前唤醒管理员、可选管理员名单
                             'heartbeat_interval':int(self.config.get('heartbeat_interval',60) or 60),
                             'owner_umo':umo,
                             'admins':self._admin_options()}
        thinker = Thinker(self.context,self.core,agent,config=self.config)
        thinker.umo=umo or None
        self.scheduler = Scheduler(self.core, thinker)
        # 心跳：一直醒着，每分钟一拍。关掉就退回"到点才醒"。
        self.scheduler.heartbeat_on = self.config.get('heartbeat',False) is True
        try:
            self.scheduler.heartbeat_interval = max(5, int(self.config.get('heartbeat_interval',60) or 60))
        except (TypeError, ValueError):
            self.scheduler.heartbeat_interval = 60
        # Scheduler 比 agent 晚建，回填一下：没有它 agent 只定不了闹钟，别的栏照样能写
        agent.scheduler = self.scheduler
        if self.dev_paused:
            self.core.runtime.update(mode='dev11-paused', autonomous=False, dispatch=False)
        else:
            self.worker = guard.spawn(self.scheduler.run, 'life-persistent-wakes')
        # 把管理页接口挂到 AstrBot 面板（前端在 pages/manage/，靠 bridge 调用）
        try:
            from .api import register_routes
            from .outbox import Delivery
            count = register_routes(self.context, self.core, self.scheduler, Delivery(self.core),
                                    plugin_config=self.config, apply_config=self.apply_runtime_config)
            if not count:
                raise RuntimeError('生活面板接口注册失败')
        except Exception as exc:
            if self.dev_paused:
                raise
            from astrbot.api import logger
            logger.warning(f'[life] 挂载面板接口失败: {exc!r}')

    async def candidates(self, platform_id='offline', *, page_size=40, max_pages=10):
        if self.shadow_bridge is None:return {'items':[],'partial':False}
        return await self.shadow_bridge.list_candidates(platform_id,page_size,max_pages)

    async def attach_shadow_fixture(self, instance, clock):
        if self.dev_paused: raise RuntimeError('Fixture disabled in dev2')
        # Tests only: no web route, startup flag or automatic permission changes.
        from .shadow_store import ShadowStore
        from .shadow_bridge import ShadowBridge
        async with self._lifecycle:
            if self.core is None or self.runtime_guard is None:
                raise RuntimeError('plugin is not active')
            self.runtime_guard.require()
            if self.core.profile()['enabled']:
                raise RuntimeError('stop the legacy scheduler before shadow tests')
            journal = await asyncio.to_thread(ShadowStore.offline, self.core.store, instance, clock)
            self.runtime_guard.require()
            self.shadow_bridge = ShadowBridge(self.context, journal)
            self.core.shadow_bridge = self.shadow_bridge
            return self.shadow_bridge

    @filter.on_llm_response()
    async def observe_generated(self, event: AstrMessageEvent, response):
        bridge=self.shadow_bridge
        if bridge and getattr(response,'completion_text',None):
            await bridge.observe_stage(event,'generated')

    @filter.after_message_sent()
    async def observe_send_flow(self, event: AstrMessageEvent):
        bridge=self.shadow_bridge
        if bridge: await bridge.observe_stage(event,'send_flow')

    def _admin_options(self):
        """AstrBot 的管理员名单（admins_id）→ 每个管理员一个私聊 UMO 候选。

        唤醒时用的「管理员身份」就从这里挑。UMO 按 AstrBot 的默认平台前缀拼
        （default:FriendMessage:<id>），跟 owner_umo 现有的写法一致。
        """
        from .host import options
        return options(self.context,str(self.config.get('owner_umo') or ''))

    async def apply_runtime_config(self):
        """设置页改完唤醒规则（间隔 / 管理员）之后，立刻让内存里的调度器跟上。"""
        cfg = self.config
        cfg.update(self.core.overrides())
        from .host import identity,persona
        umo=identity(self.context,cfg.get('owner_umo',''))[0]
        cfg['owner_umo']=umo
        try:self.core.resolved_persona=(await persona(self.context,cfg,umo or None) or {}).get('name')
        except Exception:self.core.resolved_persona=None
        try:
            if self.scheduler is not None:
                self.scheduler.heartbeat_on = cfg.get('heartbeat', False) is True
                self.scheduler.heartbeat_interval = max(5, int(cfg.get('heartbeat_interval', 60) or 60))
                thinker = getattr(self.scheduler, 'thinker', None)
                if thinker is not None:
                    thinker.umo = str(cfg.get('owner_umo') or '') or None
                agent = getattr(thinker, 'agent', None)
                if agent is not None:
                    agent.umo = str(cfg.get('owner_umo') or '') or None
        except Exception:
            pass
        if self.core is not None and isinstance(getattr(self.core, 'runtime', None), dict):
            self.core.runtime['heartbeat'] = bool(cfg.get('heartbeat'))
            self.core.runtime['heartbeat_interval'] = int(cfg.get('heartbeat_interval', 60) or 60)
            self.core.runtime['owner_umo'] = str(cfg.get('owner_umo') or '')
            self.core.runtime['admins'] = self._admin_options()
            self.core.runtime['peer_enabled']=bool(cfg.get('use_congling'))
            # 2026-12-15：这两个以前切换后不跟手（要等重启），现在面板一存就生效。
            self.core.runtime['solo_tools'] = cfg.get('solo_tools') is True
            self.core.runtime['search'] = (cfg.get('solo_search', False) is True)
            self.core.runtime['tool_allow'] = str(cfg.get('solo_tool_allow') or '')
            self.core.runtime['solo_prompt'] = str(cfg.get('solo_prompt') or '')
            self.core.runtime['solo_activity_hints'] = str(cfg.get('solo_activity_hints') or '')
            self.core.runtime['solo_show_activity_hints'] = cfg.get('solo_show_activity_hints', True) is not False
            self.core.runtime['fs_block_c'] = cfg.get('fs_block_c', True) is not False
            self.core.runtime['fs_allow'] = str(cfg.get('fs_allow') or '')
            self.core.runtime['fs_deny'] = str(cfg.get('fs_deny') or '')
            self.core.runtime['fs_rules'] = str(cfg.get('fs_rules') or '')
            agent0 = getattr(getattr(self.scheduler, 'thinker', None), 'agent', None)
            if agent0 is not None:
                agent0.solo_tools = self.core.runtime['solo_tools']
                agent0.search_enabled = self.core.runtime['search']

    def diary_persona(self):
        from .peer_read11 import current_persona
        return getattr(self.core,'resolved_persona',None) or current_persona(self.context, self.config)

    async def collab_state(self):
        from .peer_read11 import active
        peer=active(self.context,'astrbot_plugin_congling')
        fn=getattr(peer,'life_collab_v2',None)
        if not fn:return {'connected':False}
        return await asyncio.wait_for(fn(self.diary_persona()),2)

    async def life_overview_v2(self,name):
        core=self.core
        if not core or not name or name!=self.diary_persona() or not self.config.get('use_congling'):return {}
        def overview():
            with core.store.read() as db:
                p=core._profile(db)
                wake=db.execute("SELECT min(due_at) FROM wakes WHERE status='pending' AND window_end>?",(core.clock(),)).fetchone()[0]
                return {'enabled':bool(p['enabled']),'next_at':wake if p['enabled'] else None,'timezone':p['timezone'],'heartbeat':self.scheduler.heartbeat_on}
        return await asyncio.to_thread(overview)

    async def life_memory_export_v2(self,name,after=0,limit=500):
        core=self.core
        def allowed():return core is not None and self.core is core and name and self.diary_persona()==name and self.config.get('use_congling') is True
        if not allowed() or type(after)!=int or after<0 or type(limit)!=int or not 1<=limit<=1000:return {'ok':False}
        page=await asyncio.to_thread(core.export_page,name,after,limit)
        return page if allowed() else {'ok':False}

    def life_diary_status_v1(self):
        return {'v': 1, 'persona': self.diary_persona(),
                'enabled': self.core is not None and self.config.get('use_congling') is True}

    async def life_day_view(self, name, start_ms, end_ms, check=None):
        empty = False if check is not None else []
        try:
            core = self.core
            def allowed():
                return (core is not None and self.core is core and name and self.diary_persona() == name
                        and self.config.get('use_congling') is True)
            if not allowed() or type(start_ms) is not int or type(end_ms) is not int or start_ms >= end_ms:
                return empty
            if check is not None and (not isinstance(check, list) or not 1 <= len(check) <= 3
                                      or not all(isinstance(x, str) and x for x in check)):
                return empty
            result = await asyncio.to_thread(core.shared_notes, start_ms, end_ms, check, name)
            return result if allowed() else empty
        except Exception:
            return empty

    async def life_memory_export_v1(self, name, since_ms=0, limit=500):
        """给「从绫开始」拉手札（生活记忆）的只读出口。

        2026-12-14 望山定的：生活插件不做检索，手札全量同步进从绫，检索归从绫。
        门禁跟 life_day_view 同一套：use_congling 开着 + 独处人格同名。
        只读、不写库、不发消息、不改任何授权。读不到就返回空表，不能把对面搞挂。
        """
        empty = {'items': [], 'valid_refs': [], 'now': 0}
        try:
            core = self.core
            def allowed():
                return (core is not None and self.core is core and name and self.diary_persona() == name
                        and self.config.get('use_congling') is True)
            if not allowed() or type(since_ms) is not int or since_ms < 0:
                return empty
            if type(limit) is not int or not 1 <= limit <= 2000:
                limit = 500
            result = await asyncio.to_thread(core.export_notes, since_ms, limit,False,name)
            return result if allowed() else empty
        except Exception:
            return empty

    def _owner_identity(self, event):
        """只管身份：绑定的那个管理员私聊。跟生活是否暂停没关系。"""
        try:
            bound = str(self.config.get('owner_umo') or '').strip()
            return bool(bound and self.core and event.is_private_chat()
                        and not event.get_group_id() and event.unified_msg_origin == bound
                        and bound.split(':',2)[-1] == str(event.get_sender_id()) and event.is_admin())
        except Exception:
            return False

    def _owner_chat(self, event):
        """身份对了 + 生活是开着的。"""
        try:
            return self._owner_identity(event) and bool(self.core.profile()['enabled'])
        except Exception:
            return False

    @filter.on_llm_request()
    async def inject_recent(self, event: AstrMessageEvent, request):
        """每轮把"我最近独自醒着做过什么"挂到当前消息末尾。

        挂在 extra_user_content_parts，并且 mark_as_temp：不进历史、不改
        system_prompt（那会打断前缀缓存）。私聊才挂，群聊里不把自己的
        手札摊给一屋子人看。
        """
        if self.core is None:
            return
        if self.shadow_bridge is not None:
            bridge=self.shadow_bridge
            status=await bridge.observe(event, request)
            session=getattr(bridge,'fixture_session',None)
            if session is not None:
                if status in ('recorded','duplicate') and bridge is self.shadow_bridge:
                    try:await asyncio.wait_for(session.observe(event,request,status),.35)
                    except Exception:
                        session.fail()
                        bridge.stats['session_unavailable']+=1
                return
            exercise=getattr(bridge,'fixture_activity',None)
            if exercise is not None:
                if status in ('recorded','duplicate') and bridge is self.shadow_bridge:
                    try:
                        await asyncio.wait_for(exercise.inject(event,request),.2)
                    except Exception:
                        bridge.stats['progress_unavailable']+=1
                return
        try:
            # 唤醒自己也会跑到这儿，但那份材料里已经有手札了，别重复塞
            from .wake_context import WakeEvent
            if isinstance(event, WakeEvent):
                return
            # 自己发出去过的消息，它的来路跟着这一轮一起被看到（只给自己看，不进历史）
            await self._attach_chat_context(event, request)
            message_text = event.get_message_str()
            from .recall import PROGRESS_WORDS
            wants_recent = any(w in message_text for w in ('最近','今天','手札','安排','做了什么','在忙'))
            wants_progress = any(w in message_text for w in PROGRESS_WORDS)
            if not self._owner_chat(event) or not (wants_recent or wants_progress):
                return
            from .peer_read11 import current_persona
            from .host import resolve_persona
            wanted = self.diary_persona()
            if not wanted:
                return
            _, selected, _, _ = await resolve_persona(self.context, event.unified_msg_origin,
                getattr(getattr(request,'conversation',None),'persona_id',None),
                event.get_platform_name())
            if not selected or selected.get('name')!=wanted: return
            from .recall import progress_block, recent_block
            block = await asyncio.to_thread(recent_block, self.core) if wants_recent else ''
            progress = await asyncio.to_thread(progress_block, self.core) if wants_progress else ''
            if not block and not progress:
                return
            parts = getattr(request, 'extra_user_content_parts', None)
            if not isinstance(parts, list):
                return
            try:
                from astrbot.core.agent.message import TextPart
                # 同一轮只挂一次：钩子可能被重复调用，靠标记去重，不靠调用次数
                existing = ''.join(str(getattr(x, 'text', '') or '') for x in parts)
                if block and '<!--life:recent-->' not in existing and '【生活手札 ·' not in existing:
                    parts.append(TextPart(text=block).mark_as_temp())
                if progress and '<!--life:progress-->' not in existing:
                    parts.append(TextPart(text=progress).mark_as_temp())
            except Exception:
                return
        except Exception as exc:
            from astrbot.api import logger
            logger.debug(f'[life] 近况注入失败: {exc!r}')

    async def _attach_chat_context(self, event, request):
        """把「这条消息当初为什么发」挂进这一轮请求。

        聊天窗口里只有图和那一两句话；这几行只给模型看——
        挂在 extra_user_content_parts 上并且 mark_as_temp：不进历史，
        也不改 system_prompt，不会打断前缀缓存。
        """
        try:
            from . import chat_context
            umo = str(getattr(event, 'unified_msg_origin', '') or '')
            if not umo:
                return
            rows = await asyncio.to_thread(chat_context.pending, self.core, umo)
            if not rows:
                return
            parts = getattr(request, 'extra_user_content_parts', None)
            if not isinstance(parts, list):
                return
            from astrbot.core.agent.message import TextPart
            existing = ''.join(str(getattr(x, 'text', '') or '') for x in parts)
            if '<!--life:msgctx-->' in existing:
                return
            parts.append(TextPart(text=chat_context.render(rows)).mark_as_temp())
        except Exception as exc:
            from astrbot.api import logger
            logger.debug(f'[life] 消息来路挂载失败: {exc!r}')

    async def terminate(self):
        async with self._lifecycle:
            session=getattr(self.shadow_bridge,'fixture_session',None)
            self.shadow_bridge = None
            if session is not None:await session.close()
            if self.runtime_guard is not None:
                await self.runtime_guard.close()
            self.core = self.worker = None

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.command('生活状态')
    async def status(self, event: AstrMessageEvent):
        if self.core is None:
            yield event.plain_result('生活核心尚未初始化。')
            return
        p = await asyncio.to_thread(self.core.profile)
        yield event.plain_result(f"生活：{'已启用' if p['enabled'] else '已暂停'} · {p['tier_name']}\n独处时默认不向聊天发送消息。")

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.command('生活档位')
    async def tier(self, event: AstrMessageEvent, tier: int = 0):
        # 档位机制已移除：所有唤醒按完全模式跑，不再按档位裁剪工具和材料。
        yield event.plain_result('档位机制已移除，现在固定为「完全模式」：\n'
                                 '所有生活工具都能用，材料给半量，闸只剩额度、安静时段和风险边界。')

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.command('生活开关')
    async def enabled(self, event: AstrMessageEvent, state: str):
        if self.dev_paused:
            yield event.plain_result('隔离开发版未开放此操作')
            return
        if state not in ('开', '关'):
            yield event.plain_result('用法：生活开关 开 / 关')
            return
        p = self.core.profile()
        await asyncio.to_thread(self.core.configure, ADMIN, {'enabled': state == '开'}, p['revision'], uid())
        yield event.plain_result('生活已启用。' if state == '开' else '生活已暂停，记录保留。')

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.command('生活手札')
    async def journal(self, event: AstrMessageEvent):
        # 2026-12-15：先判身份，再看暂停——两件事混在一个判断里会串味
        #（上一版把「不是主人」也当成「暂停了」回了话）。
        if not self._owner_identity(event):
            return
        try:
            enabled = (await asyncio.to_thread(self.core.profile))['enabled']
        except Exception:
            yield event.plain_result('暂时读不到生活状态，请稍后重试。')
            return
        if not enabled:
            yield event.plain_result('生活现在是暂停的，手札还在。要看的话先发一句：生活开关 开')
            return
        rows = await asyncio.to_thread(self.core.records, 'journal')
        content = '\n\n'.join(r['payload']['day'] + ' · ' + r['payload']['text'] for r in rows[-3:])
        yield event.plain_result(content or '还没有手札。')
