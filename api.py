"""Loopback administration UI. Actor identity never comes from JSON."""
from contextlib import asynccontextmanager
from pathlib import Path
import asyncio
import hmac
import secrets
import json
import os
import re
import time

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from .domain import ADMIN, LifeError
from .scheduler import Scheduler
from .outbox import Delivery


class StrictBody(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class WriteBody(StrictBody):
    kind: str = Field(max_length=20)
    payload: dict
    op_id: str = Field(min_length=1, max_length=100)
    record_id: str | None = Field(default=None, max_length=100)
    expected_revision: int = Field(default=0, ge=0)


class DiaryGrant(StrictBody):
    record_id: str = Field(min_length=1,max_length=100)
    expected_revision: int = Field(ge=1)
    enabled: bool
    op_id: str = Field(min_length=1,max_length=100)


class DraftQuery(StrictBody):
    title: str = Field(min_length=1,max_length=80)


class GuestbookBody(StrictBody):
    body: str = Field(min_length=1, max_length=2000)


class GuestbookDeleteBody(StrictBody):
    id: str = Field(min_length=1, max_length=80)


class CollectionSeenBody(StrictBody):
    id: str = Field(min_length=1, max_length=80)


class MediaDataBody(StrictBody):
    src: str = Field(min_length=1, max_length=200)


class WakeLogBody(StrictBody):
    limit: int = Field(default=30, ge=1, le=100)
    offset: int = Field(default=0, ge=0)
    source: str = Field(default='', max_length=20)


class FocusBody(StrictBody):
    record_id: str = Field(min_length=1, max_length=100)
    mode: str = Field(pattern='^(open|waiting|parked|closed)$')
    resume_ms: int | None = None
    expected_revision: int = Field(ge=1)
    focus_version: int = Field(ge=0)
    op_id: str = Field(min_length=1, max_length=100)


class ActivityCreateBody(StrictBody):
    title: str = Field(min_length=1,max_length=100)
    op_id: str = Field(min_length=1,max_length=100)

class ActivityTransitionBody(StrictBody):
    action: str = Field(pattern='^(start|checkpoint|pause|resume|continue|complete|abandon)$')
    expected_revision: int = Field(ge=1)
    op_id: str = Field(min_length=1,max_length=100)
    checkpoint: dict | None = None

class ConfigBody(StrictBody):
    patch: dict
    expected_revision: int = Field(ge=1)
    op_id: str = Field(min_length=1, max_length=100)


class RuntimeBody(StrictBody):
    """设置页「唤醒调试」保存：总开关 + 唤醒规则（管理员 / 间隔 / 在线时长）。"""
    expected_revision: int = Field(ge=1)
    op_id: str = Field(min_length=1, max_length=100)
    enabled: bool | None = None
    awake_minutes: int | None = None
    heartbeat_interval_min: int | None = None
    owner_admin_id: str | None = None


class ArchiveBody(StrictBody):
    expected_revision: int = Field(ge=1)
    archived: bool
    op_id: str = Field(min_length=1, max_length=100)


class StartBody(StrictBody):
    expected_revision: int = Field(ge=1)
    op_id: str = Field(min_length=1, max_length=100)


class WakeBody(StrictBody):
    due_at: int
    reason: str = Field(min_length=1, max_length=500)
    op_id: str = Field(min_length=1, max_length=100)


class TopicBody(StrictBody):
    name: str = Field(min_length=1, max_length=80)
    op_id: str = Field(min_length=1, max_length=100)

class TopicRenameBody(StrictBody):
    id: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=80)
    op_id: str = Field(min_length=1, max_length=100)


class TopicDeleteBody(StrictBody):
    id: str = Field(min_length=1, max_length=100)
    op_id: str = Field(min_length=1, max_length=100)


class ApiBody(StrictBody):
    """API 注入的配置。key 只进不出。"""
    source: str = Field(default='astrbot', pattern='^(astrbot|custom)$')
    provider_id: str = Field(default='', max_length=200)
    provider_label: str = Field(default='', max_length=200)
    base_url: str = Field(default='', max_length=800)
    api_key: str = Field(default='', max_length=800)
    model: str = Field(default='', max_length=200)
    api_type: str = Field(default='openai', max_length=40)


class BindingBody(StrictBody):
    """指向一条：四种模式各带各的料。"""
    mode: str = Field(pattern='^(manual|plugin|toolkit|api)$')
    ref: str = Field(default='', max_length=1200)
    flow: str = Field(default='', max_length=8000)
    label: str = Field(default='', max_length=120)
    tools: list[str] = Field(default_factory=list, max_length=60)
    api: ApiBody | None = None
    op_id: str = Field(min_length=1, max_length=100)


class RootsBody(StrictBody):
    """工具白名单：固定一个是插件内 tools/，另外两个由管理员填。"""
    roots: list[str] = Field(default_factory=list, max_length=2)


class ListBody(StrictBody):
    mode: str = Field(default='toolkit', pattern='^(plugin|toolkit)$')
    ref: str = Field(default='', max_length=1200)


class ScanBody(StrictBody):
    """AI 扫一遍：从哪个目录开始、往下几层、只找一个能力还是全都认。"""
    root: str = Field(min_length=1, max_length=1200)
    depth: int = Field(default=2, ge=1, le=4)
    action_id: str = Field(default='', max_length=100)


class ApplyItem(StrictBody):
    action_id: str = Field(min_length=1, max_length=100)
    mode: str = Field(pattern='^(plugin|toolkit)$')
    ref: str = Field(min_length=1, max_length=1200)
    tools: list[str] = Field(default_factory=list, max_length=20)


class ApplyBody(StrictBody):
    items: list[ApplyItem] = Field(default_factory=list, max_length=40)


class ProbeBody(StrictBody):
    """auto = 先普通检测，没过自动上 agent 复检；static/agent = 只跑一种。"""
    strategy: str = Field(default='auto', pattern='^(auto|static|agent)$')


class DraftBody(StrictBody):
    action_id: str = Field(min_length=1, max_length=100)
    goal: str = Field(min_length=1, max_length=2000)


class NewActionBody(StrictBody):
    """自定义能力：起个英文名 + 中文名 + 描述，登记上去，再走四种指向接。

    这里刻意不写 pattern / min_length：pydantic 的校验报错是英文的
    （实测输入 "codex brige" 弹的是 `2 validation errors for NewActionBody…`），
    给用户看等于没说。校验与清洗都放在 create_action 里，用中文说清哪里不对。
    """
    action_id: str = Field(default='', max_length=2000)
    name: str = Field(default='', max_length=2000)
    desc: str = Field(default='', max_length=2000)


class DeleteBody(StrictBody):
    """批量删除注册的工具。内置那 15 项不能删（seed 会补回来）。"""
    ids: list[str] = Field(default_factory=list, max_length=200)


class DraftSaveBody(StrictBody):
    action_id: str = Field(min_length=1, max_length=100)
    slug: str = Field(default='tool', max_length=60)
    code: str = Field(min_length=1, max_length=25000)
    readme: str = Field(default='', max_length=4000)


class PickBody(StrictBody):
    title: str = Field(default='选择文件夹', max_length=120)


def _resolve_media(explicit=None):
    """定位插画目录与清单。找不到清单就视为素材不可用，不抛异常。"""
    if explicit:
        roots = [Path(explicit).resolve()]
    else:
        plugin_root = Path(__file__).resolve().parent
        roots = [(plugin_root / 'pages' / 'manage' / 'media').resolve(),
                 (plugin_root.parent / '素材图片库gpt生成').resolve()]
    root = next((item for item in roots if (item / '_manifest.json').is_file()), roots[0])
    files = {}
    manifest_file = root / '_manifest.json'
    if manifest_file.is_file():
        try:
            entries = json.loads(manifest_file.read_text(encoding='utf-8'))
            review_file = root / '_review.json'
            redraw = set(json.loads(review_file.read_text(encoding='utf-8')).get('redraw', {})) if review_file.is_file() else set()
            for item in entries:
                image_id = str(item.get('num', ''))
                declared = Path(item.get('file', ''))
                candidate = (declared if declared.is_absolute() else root / declared).resolve()
                if not candidate.is_file():
                    candidate = (root / (image_id + '.png')).resolve()
                if image_id not in redraw and re.fullmatch(r'\d{2}', image_id) and candidate.is_relative_to(root) and candidate.name in (image_id+'.png',image_id+'.webp') and candidate.is_file():
                    files[image_id] = {'path': candidate, 'title': str(item.get('title', '场景插画')), 'group': str(item.get('sec', '其它'))}
        except (OSError, ValueError, TypeError):
            files = {}
    return root, files


def create_app(core, demo=False, worker=False, media_root=None):
    token = secrets.token_urlsafe(32)
    scheduler, delivery = Scheduler(core), Delivery(core)

    @asynccontextmanager
    async def lifespan(app):
        if worker:
            from .execution import Execution
            await asyncio.to_thread(Execution(core).recover)
        task = asyncio.create_task(scheduler.run()) if worker else None
        yield
        if task:
            task.cancel()
            try: await task
            except asyncio.CancelledError: pass

    app = FastAPI(title='生活 · 本地管理', docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.core, app.state.scheduler = core, scheduler
    if getattr(core, 'activities', None) is None:
        from .activity_app import ActivityApp
        core.activities = ActivityApp(core.store, core.clock)

    @app.middleware('http')
    async def guard(request, call_next):
        host = request.headers.get('host', '')
        hostname = host.split(':')[0].lower()
        if hostname not in ('127.0.0.1', 'localhost'):
            return JSONResponse({'message': '仅允许本机访问'}, 403)
        if request.client and request.client.host not in ('127.0.0.1', '::1', 'testclient'):
            return JSONResponse({'message': '仅允许本机访问'}, 403)
        origin = request.headers.get('origin')
        if origin and origin != 'http://' + host:
            return JSONResponse({'message': '来源不匹配'}, 403)
        if request.headers.get('sec-fetch-site') == 'cross-site':
            return JSONResponse({'message': '禁止跨站请求'}, 403)
        if request.method not in ('GET', 'HEAD'):
            if not hmac.compare_digest(request.headers.get('x-life-token', ''), token):
                return JSONResponse({'message': '管理令牌无效，请刷新页面'}, 403)
            length = request.headers.get('content-length')
            if length and (not length.isdigit() or int(length) > 32768):
                return JSONResponse({'message': '请求过大'}, 413)
            if len(await request.body()) > 32768: return JSONResponse({'message': '请求过大'}, 413)
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        return response

    @app.exception_handler(LifeError)
    async def life_error(request, exc):
        return JSONResponse({'code': exc.code, 'message': exc.message}, exc.status)

    @app.exception_handler(RequestValidationError)
    async def bad_body(request, exc):
        """把 pydantic 那串英文校验错误收成一句中文。
        不处理的话，用户看到的就是 `2 validation errors for NewActionBody…`。
        """
        fields = []
        for err in (exc.errors() or []):
            loc = [str(x) for x in (err.get('loc') or []) if x != 'body']
            fields.append(' '.join(loc) or '内容')
        hint = '、'.join(dict.fromkeys(fields)) or '内容'
        return JSONResponse({'code': 'BAD_BODY', 'message': f'提交的内容格式不对（{hint}），检查一下再试'}, 422)

    @app.get('/api/bootstrap')
    def bootstrap(): return {'token': token, 'demo': demo, 'version': '0.6.0', 'tools': 'local', 'journal_media': '/api/journal-media/'}

    @app.get('/api/state')
    def state(): return core.snapshot()

    @app.get('/api/shadow')
    def observation_off(): return {'mode':'off','items':[]}

    @app.get('/api/activity-decisions')
    def activity_decisions(): return core.activities.decisions()

    @app.get('/api/activities')
    def activity_list(): return core.activities.list()

    @app.post('/api/activities')
    def activity_create(body: ActivityCreateBody): return {'id': core.activities.create(body.title, body.op_id)}

    @app.get('/api/activities/{activity_id}')
    def activity_history(activity_id: str): return core.activities.history(activity_id)

    @app.post('/api/activities/{activity_id}')
    def activity_transition(activity_id: str, body: ActivityTransitionBody):
        return core.activities.transition(activity_id, body.action, body.expected_revision, body.op_id, body.checkpoint)

    @app.get('/api/context')
    def context(): return core.context()

    @app.get('/api/media')
    def media():
        return {'available': bool(media_files), 'count': len(media_files),
                'items': [{'id': key, 'title': value['title'], 'group': value['group'], 'src': '/media/'+value['path'].name, 'alt': value['title'] + ' · 场景插画'}
                          for key, value in sorted(media_files.items())]}

    @app.get('/api/records/{record_id}/history')
    def history(record_id: str): return core.history(record_id)

    @app.get('/api/sessions/{session_id}/messages')
    def messages(session_id: str): return scheduler.messages(session_id)

    @app.post('/api/records')
    def write(body: WriteBody): return core.put(ADMIN, **body.model_dump())

    @app.post('/api/records/{record_id}/archive')
    def archive(record_id: str, body: ArchiveBody): return core.archive(ADMIN, record_id, **body.model_dump())

    @app.post('/api/diary-grant')
    def grant(body: DiaryGrant): return core.grant_diary(ADMIN,**body.model_dump())

    @app.post('/api/draft-history')
    def draft_history(body: DraftQuery): return core.draft_history(body.title)

    @app.post('/api/focus')
    def focus(body: FocusBody): return core.focus(ADMIN, **body.model_dump())

    @app.post('/api/config')
    def config(body: ConfigBody): return core.configure(ADMIN, **body.model_dump())

    @app.post('/api/forecast')
    def forecast(body: ConfigBody):return core.configure(ADMIN,preview=True,**body.model_dump())

    @app.get('/api/conditions/{record_id}')
    def condition(record_id: str):
        from .execution import Execution
        return Execution(core).condition(ADMIN, record_id)

    @app.post('/api/wakes')
    def wake(body: WakeBody): return scheduler.add(ADMIN, **body.model_dump())

    @app.post('/api/wake-log')
    def wake_log(body: WakeLogBody): return core.wake_log(**body.model_dump())

    @app.post('/api/collection/seen')
    def collection_seen(body: CollectionSeenBody): return core.see_collection(body.id)

    @app.post('/api/media-data')
    def media_data(body: MediaDataBody): return media_data_url(body.src)

    @app.post('/api/guestbook')
    def guestbook_add(body: GuestbookBody):
        from . import guestbook
        return guestbook.add(core, body.body)

    @app.post('/api/guestbook/delete')
    def guestbook_delete(body: GuestbookDeleteBody):
        from . import guestbook
        return guestbook.remove(core, body.id)

    @app.post('/api/wake-now')
    def now_wake():raise LifeError('NO_HOST','请在 AstrBot 内使用管理员唤醒')

    @app.post('/api/topics')
    def topic(body: TopicBody): return core.add_topic(ADMIN, **body.model_dump())

    @app.post('/api/topics/rename')
    def rename_topic(body: TopicRenameBody):
        return core.rename_topic(ADMIN, body.id, body.name, body.op_id)

    @app.post('/api/topics/delete')
    def delete_topic(body: TopicDeleteBody):
        return core.delete_topic(ADMIN, body.id, body.op_id)

    @app.post('/api/wakes/{wake_id}/cancel')
    def cancel(wake_id: str): return scheduler.cancel(ADMIN, wake_id)

    @app.post('/api/tick')
    async def tick(): return (await scheduler.tick_async()) or {'status': 'idle'}

    @app.post('/api/material/{day}')
    def material(day: str): return delivery.close_day(day)

    # 能力指向：独立预览没有 context，所以检测会直接被拒（预览只看界面）
    caps = CapabilityApi(core, context=None)

    @app.get('/api/capabilities')
    def capabilities(): return caps.meta()

    @app.post('/api/capabilities/{action_id}/binding')
    def bind(action_id: str, body: BindingBody):
        return caps.save(action_id, body.mode, body.ref, body.flow, body.label,
                         body.tools, body.api.model_dump() if body.api else None)

    @app.post('/api/capabilities/{action_id}/unbind')
    def unbind(action_id: str): return caps.unbind(action_id)

    @app.post('/api/capabilities/{action_id}/probe')
    def probe(action_id: str, body: ProbeBody = None):
        strategy = body.strategy if body is not None else 'static'
        return caps.start_probe(action_id, strategy)

    @app.get('/api/capabilities/{action_id}/probes')
    def probe_history(action_id: str): return caps.probes(action_id)

    @app.post('/api/fs/list')
    def fs_list(body: ListBody): return caps.list_dir(body.mode, body.ref)

    @app.post('/api/fs/browse')
    async def fs_browse(request: Request):
        data = await request.json()
        return browse_dirs((data or {}).get('path') or '')

    @app.get('/api/fs/roots/view')
    def fs_roots_view(): return caps.roots()

    @app.post('/api/fs/roots')
    def fs_roots(body: RootsBody): return caps.set_roots(body.roots)

    @app.post('/api/fs/pick')
    async def fs_pick(body: PickBody): return {'path': await pick_folder(body.title)}

    @app.get('/api/providers')
    def providers(): return caps.providers()

    @app.post('/api/fs/scan')
    def fs_scan(body: ListBody): return caps.scan_up(body.ref)

    @app.post('/api/scan/start')
    def scan_start(body: ScanBody):
        return caps.scan_start(body.root, body.depth, body.action_id)

    @app.get('/api/scan/state')
    def scan_state(): return caps.scan_view()

    @app.post('/api/scan/apply')
    def scan_apply(body: ApplyBody):
        return caps.apply_bindings([item.model_dump() for item in body.items])

    @app.post('/api/capabilities/{action_id}/fix')
    def fix_start(action_id: str): return caps.fix_start(action_id)

    @app.get('/api/capabilities/{action_id}/fix/view')
    def fix_view(action_id: str): return caps.fix_view(action_id)

    @app.post('/api/capabilities/{action_id}/fix/apply')
    async def fix_apply(action_id: str): return await caps.fix_apply(action_id)

    @app.get('/api/capabilities/{action_id}/fixes')
    def fix_history(action_id: str): return caps.fix_history(action_id)

    @app.get('/api/fixes')
    def fix_all(): return caps.fix_history('')

    @app.post('/api/tools/draft')
    def tool_draft(body: DraftBody):
        return caps.draft_start(body.action_id, body.goal)

    @app.get('/api/tools/draft/view')
    def tool_draft_view(): return caps.draft_view()

    @app.post('/api/tools/draft/save')
    def tool_draft_save(body: DraftSaveBody):
        return caps.draft_save(body.action_id, body.code, body.readme, body.slug)

    @app.post('/api/capabilities/delete')
    def delete_caps(body: DeleteBody):
        return caps.delete_actions(body.ids)

    @app.post('/api/capabilities/new')
    def new_action(body: NewActionBody):
        return caps.create_action(body.action_id, body.name, body.desc)

    assets = Path(__file__).with_name('pages') / 'manage'
    media_root, media_files = _resolve_media(media_root)

    @app.get('/')
    def index(): return FileResponse(assets / 'index.html')

    @app.get('/media/{filename}')
    def media_asset(filename: str):
        match = re.fullmatch(r'(\d{2})\.(?:png|webp)', filename)
        entry = media_files.get(match.group(1)) if match else None
        if not entry: return JSONResponse({'message': '图片不存在'}, 404)
        if entry['path'].name!=filename: return JSONResponse({'message':'图片不存在'},404)
        response = FileResponse(entry['path'])
        response.headers['Cache-Control'] = 'public, max-age=86400'
        return response

    @app.get('/api/journal-media/{filename}')
    @app.get('/media/journal/{filename}')
    def journal_media_asset(filename: str):
        # 手札自己带的配图 / 视频。文件放插件数据目录（data/plugin_data/…），不再放在页面目录里。
        from . import journal_media
        path = journal_media.file_of(filename)
        if path is None: return JSONResponse({'message': '附件不存在'}, 404)
        response = FileResponse(path)
        response.headers['Cache-Control'] = 'public, max-age=86400'
        return response

    @app.get('/{filename}')
    def asset(filename: str):
        if filename not in ('app.js', 'style.css', 'landscape.svg', 'shadow.css', 'shadow.js','live.js','live.css','theme.css','works.css','wake-log.css','diarybook.css','diarybook.js','guestbook.css','library.js','theme-boot.js'):
            return JSONResponse({'message': '页面不存在'}, 404)
        return FileResponse(assets / filename)

    return app


# ---------------------------------------------------------------------------
# AstrBot 面板模式：把同一批接口注册成插件的 Web API。
# 面板按 /api/v1/plugins/extensions/astrbot_plugin_life/api/... 转发进来，
# 所以 route 必须自带插件名前缀，前端一律经 bridge 调用。
# ---------------------------------------------------------------------------
def _wake_identity(context):
    """检测要伪造一个事件，得有个管理员身份和一个能解析的会话标识。"""
    umo, sender = '', ''
    try:
        cfg = context.get_config()
        admins = cfg.get('admins_id') or []
        if admins:
            sender = str(admins[0])
        for item in cfg.get('platform') or []:
            if item.get('enable') and item.get('id'):
                umo = f"{item['id']}:FriendMessage:{sender or 'astrbot'}"
                break
    except Exception:
        pass
    return umo or f"default:FriendMessage:{sender or 'astrbot'}", sender


class CapabilityApi:
    """能力指向的读写 + 检测调度。

    面板模式和独立预览共用这一份，别写两遍——写两遍迟早走岔。
    context 为 None（独立预览）时没有模型，检测直接说不行。
    """

    def __init__(self, core, context=None, binder=None):
        from .bindings import Binder, public_binding, public_probe
        self.core = core
        self.context = context
        self._pub_binding = public_binding
        self._pub_probe = public_probe
        self.binder = binder or (core.binder() if hasattr(core, 'binder') else Binder(core.store))
        self.tasks = {}
        self.scan = {'status': 'idle', 'stage': '', 'error': '', 'result': None}
        self.fixes = {}
        self.draft = {'status': 'idle', 'stage': '', 'error': '', 'item': None}
        self.prober = None
        if context is not None:
            from .prober import Prober
            from .host import identity
            umo,sender,_=identity(context,getattr(core,'runtime',{}).get('owner_umo',''))
            self.prober = Prober(context, core, self.binder, umo=umo, sender=sender)

    def meta(self):
        rows = self.binder.all()
        return {'bindings': {key: self._pub_binding(value) for key, value in rows.items()},
                'roots': self.binder.extra_roots(),
                'tools_dir': str(self.binder.tools_dir),
                'plugins_root': str(self.binder.plugins_root)}

    def save(self, action_id, mode, ref='', flow='', label='', tools=None, api=None):
        tools = list(tools or [])
        if mode == 'plugin' and not tools and self.context is not None:
            from .prober import live_tools
            tools = [item['name'] for item in live_tools(self.context, ref)]
        result = self.binder.save(action_id, mode, ref, flow, label, tools, api)
        self.core.touch_bindings()
        return self._pub_binding(result)

    def unbind(self, action_id):
        result = self.binder.clear(action_id)
        self.core.touch_bindings()
        return result

    def probes(self, action_id):
        return [self._pub_probe(row) for row in self.binder.probes(action_id)]

    def list_dir(self, mode, ref=''):
        data = self.binder.list_dir(mode, ref)
        if mode == 'plugin' and self.context is not None:
            from .prober import failed_plugins, live_tools
            failed = failed_plugins(self.context)
            if data.get('path'):
                data['load_error'] = failed.get(Path(data['path']).name)
                live = live_tools(self.context, data['path'])
                if live:
                    data['tools'] = live
                    data['tools_source'] = 'live'
                else:
                    data['tools_source'] = 'scan'
            for row in data.get('dirs') or []:
                hit = failed.get(row['name'])
                if hit:
                    row['load_error'] = {'name': hit['name'], 'error': hit['error']}
        # 指到的大目录里躺着小工具的话，顺手把候选带回去
        if mode == 'toolkit' and data.get('path'):
            data['suggest'] = self.binder.suggest_dir(data['path'])
        return data

    def scan_up(self, ref, levels=3):
        return {'candidates': self.binder.suggest_up(ref, levels)}

    def providers(self):
        from .prober import list_providers, API_PRESETS
        return {'providers': list_providers(self.context) if self.context is not None else [],
                'presets': [{'label': a, 'url': b} for a, b in API_PRESETS]}

    def roots(self):
        return {'roots': self.binder.extra_roots(), 'tools_dir': str(self.binder.tools_dir)}

    def set_roots(self, roots):
        saved = self.binder.set_extra_roots(roots)
        self.core.touch_bindings()
        return {'roots': saved, 'tools_dir': str(self.binder.tools_dir)}

    # ---- AI 扫一棵树：认工具、对能力、直接接 --------------------------------
    def _capability_rows(self):
        with self.core.store.read() as db:
            return [{'id': row['id'], 'name': row['name']}
                    for row in db.execute('SELECT id,name FROM catalog ORDER BY id')]

    def _background(self, factory, name):
        guard = getattr(self.core, 'runtime_guard', None)
        if guard is not None:
            return guard.spawn(factory, name)
        return asyncio.create_task(factory(), name=name)

    def scan_start(self, root, depth=2, action_id=''):
        if self.scan.get('status') == 'running':
            return {'status': 'running', 'stage': self.scan.get('stage', '')}
        if self.prober is None:
            raise LifeError('NO_PROVIDER', '这个运行形态下没有模型，扫不了', 503)
        # 先把目录校验掉，别让后台任务跑到一半才发现越界
        self.binder.check_root(root)
        self.scan = {'status': 'running', 'stage': '正在扫目录…', 'error': '',
                     'root': root, 'result': None}
        self._background(lambda: self._run_scan(root, depth, action_id), 'life-panel-scan')
        return {'status': 'running', 'stage': self.scan['stage']}

    def scan_view(self):
        return self.scan

    async def _run_scan(self, root, depth, action_id):
        from . import scanner
        try:
            candidates = await asyncio.to_thread(scanner.collect, self.binder, root, depth)
            self.scan['stage'] = f'扫到 {len(candidates)} 个候选，正在让模型认…'
            rows = await asyncio.to_thread(self._capability_rows)
            if action_id:
                one = next((row for row in rows if row['id'] == action_id), None)
                if one is None:
                    raise LifeError('BAD_ACTION', f'没有「{action_id}」这个能力')
                # 2026-12-15 修：这里以前传的是中文名，pick_one 直接把它当 action_id 用，
                # 结果绑定写成「搜索」这种中文 id，和 catalog 对不上（库里那条「发评论」就是这么来的）。
                hit = await scanner.pick_one(self.prober, one['id'], candidates, label=one['name'])
                items = [hit] if hit else []
            else:
                items = await scanner.match_all(self.prober, candidates, rows)
            bound = await asyncio.to_thread(self.binder.all)
            for item in items:
                old = bound.get(item['action_id'])
                item['current'] = ({'mode': old['mode'], 'ref': old['ref']} if old else None)
                item['action_name'] = next(
                    (row['name'] for row in rows if row['id'] == item['action_id']),
                    item['action_id'])
            self.scan = {'status': 'done', 'stage': '', 'error': '', 'root': root,
                         'result': {'scanned': len(candidates), 'items': items,
                                    'only': bool(action_id)}}
        except LifeError as exc:
            self.scan = {'status': 'error', 'stage': '', 'error': exc.message,
                         'root': root, 'result': None}
        except Exception as exc:
            self.scan = {'status': 'error', 'stage': '', 'error': repr(exc)[:300],
                         'root': root, 'result': None}

    def apply_bindings(self, items):
        """按认领结果一条条登记。单条失败不影响别的。"""
        results = []
        for item in items:
            action_id = str(item.get('action_id') or '')
            try:
                if item.get('mode') not in ('plugin', 'toolkit'):
                    raise LifeError('BAD_MODE', '自动接入只处理本地插件和路径工具包')
                row = self.save(action_id, item['mode'], item.get('ref', ''),
                                '', '', item.get('tools') or [], None)
                results.append({'action_id': action_id, 'status': 'ok',
                                'mode': row['mode'], 'ref': row['ref'],
                                'tools': row.get('tools') or []})
            except LifeError as exc:
                results.append({'action_id': action_id, 'status': 'error',
                                'message': exc.message})
            except Exception as exc:
                results.append({'action_id': action_id, 'status': 'error',
                                'message': repr(exc)[:200]})
        return {'results': results}

    # ---- AI 修一下 -------------------------------------------------------
    def fix_start(self, action_id):
        if self.prober is None:
            raise LifeError('NO_PROVIDER', '这个运行形态下没有模型，修不了', 503)
        state = self.fixes.get(action_id) or {}
        if state.get('status') == 'running':
            return {'status': 'running', 'stage': state.get('stage', '')}
        binding = self.binder.get(action_id)
        if not binding:
            raise LifeError('NO_BINDING', '这个能力还没有指向，先选个接入方式')
        probe = self.binder.latest_probe(action_id)
        self.fixes[action_id] = {'status': 'running', 'stage': '正在看现场…',
                                 'error': '', 'plan': None, 'bundle': None}
        self._background(lambda: self._run_fix(action_id, binding, probe), 'life-panel-fix')
        return {'status': 'running', 'stage': '正在看现场…'}

    def fix_view(self, action_id):
        state = dict(self.fixes.get(action_id) or {'status': 'idle'})
        state.pop('bundle', None)
        return state

    async def _run_fix(self, action_id, binding, probe):
        from . import fixer
        state = self.fixes[action_id]
        try:
            bundle = await asyncio.to_thread(
                fixer.gather, self.binder, self.context, binding, probe)
            state['stage'] = '正在想怎么修…'
            proposal = await fixer.propose(self.prober, bundle)
            plan = await asyncio.to_thread(fixer.validate, bundle, proposal)
            state.update({'status': 'ready' if plan['fixable'] else 'no_fix',
                          'stage': '', 'plan': plan, 'bundle': bundle,
                          'files': [item['path'] for item in bundle['files']]})
        except LifeError as exc:
            state.update({'status': 'error', 'stage': '', 'error': exc.message})
        except Exception as exc:
            state.update({'status': 'error', 'stage': '', 'error': repr(exc)[:300]})

    async def fix_apply(self, action_id):
        from . import fixer
        state = self.fixes.get(action_id) or {}
        plan, bundle = state.get('plan'), state.get('bundle')
        if not plan or not bundle:
            raise LifeError('NO_PLAN', '没有待应用的修复方案')
        backup_dir = Path(self.core.store.path).parent / 'fix_backups'
        result = await asyncio.to_thread(fixer.apply_patches, bundle, plan, backup_dir)
        if result['error']:
            return {'status': 'error', 'error': result['error'],
                    'applied': result['applied'], 'backup': result['backup']}

        notes = []
        if plan.get('base_url') and bundle['mode'] == 'api':
            self.binder.update_api_config(action_id, base_url=plan['base_url'])
            notes.append('地址改成 ' + plan['base_url'])
        if plan.get('flow') and bundle['mode'] == 'manual':
            self.binder.save(action_id, 'manual', flow=plan['flow'])
            notes.append('手写流程重写了')
        if notes:
            self.core.touch_bindings()

        reloaded = ''
        if plan.get('reload_plugin') and bundle['mode'] == 'plugin':
            reloaded = await self._reload_plugin(bundle['ref'])
            notes.append(reloaded)

        record = await asyncio.to_thread(
            self.binder.save_fix, action_id, bundle['mode'], bundle['ref'],
            plan.get('diagnosis') or '', plan, result['applied'],
            {'backup': result['backup'], 'reload': reloaded, 'status': 'applied'})
        self.fixes.pop(action_id, None)
        return {'status': 'ok', 'applied': result['applied'], 'backup': result['backup'],
                'notes': notes, 'record': record,
                'log_file': await asyncio.to_thread(self._write_fix_doc, record)}

    async def _reload_plugin(self, folder):
        manager = getattr(self.context, '_star_manager', None)
        name = Path(str(folder or '')).name
        if manager is None:
            return '跳过重载（拿不到插件管理器）'
        failed = getattr(manager, 'failed_plugin_dict', None) or {}
        try:
            if name in failed:
                ok, err = await manager.reload_failed_plugin(name)
                return '重载成功' if ok else f'重载失败：{err}'
            await manager.reload(specified_plugin_name=name)
            return '重载成功'
        except Exception as exc:
            return f'重载失败：{repr(exc)[:120]}'

    def _write_fix_doc(self, record):
        """把这条修复追加进一份人看得懂的 Markdown，方便回头对账。"""
        if not record:
            return ''
        path = Path(self.core.store.path).parent / 'AI修复记录.md'
        stamp = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(record['created_at'] / 1000))
        lines = [f"\n## {stamp} · {record['action_id']}（{record['mode']}）\n",
                 f"- 指向：`{record['ref']}`\n",
                 f"- 根因：{record['diagnosis'] or '（没写）'}\n"]
        for patch in record.get('patches') or []:
            lines.append(f"- 改了 `{patch['file']}`\n")
            lines.append("  ```diff\n")
            for row in (patch.get('before') or '').splitlines():
                lines.append(f"  - {row}\n")
            for row in (patch.get('after') or '').splitlines():
                lines.append(f"  + {row}\n")
            lines.append("  ```\n")
        for item in record.get('backups') or []:
            lines.append(f"- 备份：`{item}`\n")
        if record.get('dropped'):
            lines.append('- 没敢用的补丁：' + '；'.join(record['dropped']) + '\n')
        if record.get('reload'):
            lines.append(f"- {record['reload']}\n")
        try:
            if not path.exists():
                path.write_text('# AI 修复记录\n\n每次「AI 修一下」动了什么，都写在这儿。\n',
                                encoding='utf-8')
            with path.open('a', encoding='utf-8') as handle:
                handle.write(''.join(lines))
            return str(path)
        except OSError:
            return ''

    # ---- 新建工具：让模型写一个小工具出来 ---------------------------------
    # ---- 自定义能力 ------------------------------------------------------
    def create_action(self, action_id, name, desc=''):
        """登记一个自己起名的能力。之后跟内置那 15 个一模一样地接入。

        描述存进 `catalog.tool_ref`：那一列本来是"工具层＋名字"的占位，
        能力卡片上就展示它（app.js 里 `c.code` 那个位置），自建能力正好用来说清它是干什么的。
        不改表结构，也就不动迁移。
        """
        # 名称就是名称：填什么注册什么，不做格式规整、不做字符集校验。
        # 唯一的硬限制是"能放进地址里"——斜杠会切断路由，所以只拦那一个。
        action = str(action_id or '').strip()
        title = str(name or '').strip()
        note = str(desc or '').strip()[:200]
        if not action:
            raise LifeError('BAD_ACTION_ID', '还缺一个名字（英文名）')
        if len(action) > 64:
            raise LifeError('BAD_ACTION_ID', '名字最多 64 个字符')
        if '/' in action or '\\' in action:
            raise LifeError('BAD_ACTION_ID', '名字里不能有斜杠——它要放进地址里')
        if not title:
            raise LifeError('BAD_NAME', '得给它起个中文名')
        if len(title) > 40:
            raise LifeError('BAD_NAME', '中文名最多 40 个字')
        if not note:
            raise LifeError('BAD_DESC', '得写一句描述——它是干什么的')
        with self.core.store.transaction() as db:
            if db.execute('SELECT 1 FROM catalog WHERE id=?', (action,)).fetchone():
                raise LifeError('ACTION_EXISTS', f'已经有「{action}」这个能力了')
            db.execute('INSERT INTO catalog(id,name,tool_ref,state,risk,points,seconds) '
                       "VALUES(?,?,?,'unbound',0,1,300)", (action, title, note))
            db.execute('INSERT INTO audit(event,entity,actor,payload,created_at) '
                       "VALUES('capability.create',?,'admin',?,?)",
                       (action, json.dumps({'name': title, 'desc': note}, ensure_ascii=False),
                        self.core.clock()))
        self.core.touch_bindings()
        return {'id': action, 'name': title, 'desc': note}

    def delete_actions(self, action_ids):
        """删掉注册进来的工具（支持批量）。

        删的是**登记**，不是文件：catalog 那一行 + 四种指向 + 检测/修复记录一起清掉，
        目录里的东西一个字节都不动（指向从来是"只登记不复制"）。
        内置那 15 项不给删——seed() 每次启动都会把它们补回来，删了等于白删；
        要停用请用「取消接入」。
        """
        from .core import BUILTIN_ACTIONS
        ids = []
        for raw in (action_ids or []):
            name = str(raw or '').strip()
            if name and name not in ids:
                ids.append(name)
        if not ids:
            raise LifeError('NO_TARGET', '没选中要删的工具')
        locked = [name for name in ids if name in BUILTIN_ACTIONS]
        if locked:
            raise LifeError('BUILTIN_LOCKED',
                            '内置的删不得（下次启动会自动补回来）：' + '、'.join(locked)
                            + '。要停用请用「取消接入」。', 409)
        deleted, skipped = [], []
        with self.core.store.transaction() as db:
            rows = {r['id']: r['name'] for r in db.execute('SELECT id,name FROM catalog')}
            for action in ids:
                title = rows.get(action)
                if title is None:
                    skipped.append({'id': action, 'why': '本来就没有这一项'})
                    continue
                busy = db.execute('SELECT COUNT(*) FROM activities WHERE action_id=?',
                                  (action,)).fetchone()[0]
                if busy:
                    skipped.append({'id': action, 'why': f'还有 {busy} 条活动记录在用它'})
                    continue
                db.execute('DELETE FROM topic_actions WHERE action_id=?', (action,))
                db.execute('DELETE FROM capability_binding WHERE action_id=?', (action,))
                db.execute('DELETE FROM capability_api WHERE action_id=?', (action,))
                db.execute('DELETE FROM capability_probe WHERE action_id=?', (action,))
                db.execute('DELETE FROM capability_fix WHERE action_id=?', (action,))
                db.execute('DELETE FROM catalog WHERE id=?', (action,))
                db.execute('INSERT INTO audit(event,entity,actor,payload,created_at) '
                           "VALUES('capability.delete',?,'admin',?,?)",
                           (action, json.dumps({'name': title}, ensure_ascii=False),
                            self.core.clock()))
                deleted.append({'id': action, 'name': title})
        self.core.touch_bindings()
        return {'deleted': deleted, 'skipped': skipped}

    def draft_start(self, action_id, goal):
        """已停用：新建工具不再由模型写代码。

        2026-12 改：模型现写的工具落盘前没人读过、也没法当场验（toolsmith 那三道闸
        只能挡语法和危险调用，挡不住"写了一个其实没用的东西"）。
        现在统一走四种指向登记：manual / plugin / toolkit / api——只登记、不复制文件，
        撤销就是把那行删掉。
        """
        raise LifeError('TOOL_WRITE_REMOVED',
                        '新建工具已改为四种指向登记，不再由模型写代码。请选一种接入方式登记。', 410)

    def draft_view(self):
        return dict(self.draft)

    def draft_save(self, action_id, code, readme, slug='tool'):
        raise LifeError('TOOL_WRITE_REMOVED',
                        '不再把模型写的代码落到 tools/。要接入已有东西，走四种指向登记。', 410)

    def fix_history(self, action_id=''):
        if action_id:
            return {'items': self.binder.fixes(action_id)}
        return {'items': self.binder.all_fixes()}

    def start_probe(self, action_id, strategy='auto'):
        """检测要跑几十秒，立刻返回，活儿丢后台。"""
        running = self.tasks.get(action_id)
        if running is not None and not running.done():
            return {'status': 'running', 'action_id': action_id}
        if self.prober is None:
            raise LifeError('NO_PROVIDER', '这个运行形态下没有模型，检测得在 AstrBot 面板里跑', 503)
        name = self.core.action_name(action_id)
        stage = (f'正在实测（{name}能不能真用）' if strategy == 'agent'
                 else f'正在检测（{name}功能工具能否正常使用）')
        self.core.stages[action_id] = stage
        self.tasks[action_id] = self._background(lambda: self._run_probe(action_id, name, strategy), 'life-panel-probe')
        return {'status': 'started', 'action_id': action_id, 'stage': stage,
                'strategy': strategy}

    async def _run_probe(self, action_id, name, strategy='static'):
        try:
            await self.prober.probe(action_id, name, strategy)
            self.core.stage_errors.pop(action_id, None)
        except LifeError as exc:
            self.core.stage_errors[action_id] = exc.message
        except Exception as exc:
            self.core.stage_errors[action_id] = repr(exc)[:200]
        finally:
            self.tasks.pop(action_id, None)


def ok(data):
    return {'status': 'ok', 'data': data}


# 图片内容转成 data: URL 给页面。
# 为什么要有这一条：AstrBot 面板把插件页塞在 sandbox iframe 里（只有 allow-scripts），
# 页面是不透明源，<img src> 直连插件接口带不上登录态 —— 401 之后被浏览器当垃圾挡掉
# （ERR_BLOCKED_BY_ORB），图就是一块黑。页面那边改用 bridge.apiGet 走这条，
# 拿到 base64 再塞回 <img>。独立预览（没有 bridge）仍旧走 /api/journal-media/<名字>。
MEDIA_MIME = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
              '.webp': 'image/webp', '.gif': 'image/gif', '.avif': 'image/avif'}


def sniff_image_mime(path):
    """按文件头认图片格式。生图工具常把 JPEG 存成 .png，光看后缀会认错。"""
    try:
        with open(path, 'rb') as fh:
            head = fh.read(16)
    except OSError:
        return ''
    if head.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if head.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if head[:4] in (b'GIF87a', b'GIF89a'):
        return 'image/gif'
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'image/webp'
    if head[4:8] == b'ftyp' and head[8:12] in (b'avif', b'avis'):
        return 'image/avif'
    return ''


def media_data_url(src):
    from . import journal_media
    path = journal_media.file_of(src)
    if path is None:
        raise LifeError('NOT_FOUND', '图片不存在', 404)
    if path.suffix.lower() not in MEDIA_MIME:
        raise LifeError('MEDIA_TYPE', '这里只给图片', 415)
    mime = sniff_image_mime(path) or MEDIA_MIME.get(path.suffix.lower(), 'image/png')
    if path.stat().st_size > 16 * 1024 * 1024:
        raise LifeError('MEDIA_TOO_LARGE', '这张图太大了（16MB 以内）', 413)
    import base64
    return {'src': str(src), 'mime': mime,
            'data': 'data:%s;base64,%s' % (mime, base64.b64encode(path.read_bytes()).decode())}


# 系统文件夹对话框：浏览器没有这个能力，只能在跑着 AstrBot 的那台机器上弹。
# 没桌面的环境（服务、远程会话）会卡到超时，所以前端永远留一条"手动填路径"。
PICK_SCRIPT = r'''
Add-Type -AssemblyName System.Windows.Forms | Out-Null
$d = New-Object System.Windows.Forms.FolderBrowserDialog
$d.Description = "PICK_TITLE"
$d.ShowNewFolderButton = $false
if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $d.SelectedPath }
'''


def _decode_out(raw):
    for encoding in ('utf-8', 'gbk'):
        try:
            return raw.decode(encoding).strip()
        except UnicodeDecodeError:
            continue
    return raw.decode('utf-8', 'replace').strip()


def browse_dirs(raw=''):
    """给「文件修改」那个面板用的目录浏览：从盘符开始往下走，不限根。

    只读、只看文件夹名，不返回文件——这一步只是帮管理员把路径挑出来。
    """
    from pathlib import Path
    text = str(raw or '').strip()
    if not text:
        drives = []
        for letter in 'CDEFGHIJKLMNOPQRSTUVWXYZ':
            root = Path(letter + ':\\')
            try:
                if root.is_dir():
                    drives.append({'name': letter + ':\\', 'path': str(root)})
            except OSError:
                continue
        return {'path': '', 'parent': '', 'dirs': drives}
    target = Path(text).expanduser()
    try:
        target = target.resolve()
    except OSError:
        pass
    if not target.is_dir():
        raise LifeError('NO_DIR', '这个文件夹不存在')
    dirs = []
    try:
        for child in sorted(target.iterdir(), key=lambda x: x.name.lower()):
            try:
                if child.is_dir():
                    dirs.append({'name': child.name, 'path': str(child)})
            except OSError:
                continue
    except PermissionError as exc:
        raise LifeError('NO_ACCESS', '没权限读这个文件夹') from exc
    except OSError as exc:
        raise LifeError('NO_DIR', '读不了这个文件夹') from exc
    parent = str(target.parent) if target.parent != target else ''
    return {'path': str(target), 'parent': parent, 'dirs': dirs[:400]}


async def pick_folder(title='选择文件夹', timeout=120):
    if os.name != 'nt':
        raise LifeError('PICK_UNSUPPORTED', '只有 Windows 能弹系统文件夹对话框')
    script = PICK_SCRIPT.replace('PICK_TITLE', str(title).replace('"', '')[:120])
    try:
        proc = await asyncio.create_subprocess_exec(
            'powershell.exe', '-NoProfile', '-STA', '-Command', script,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            stdin=asyncio.subprocess.DEVNULL)
    except FileNotFoundError as exc:
        raise LifeError('PICK_FAILED', '找不到 powershell.exe', 500) from exc
    try:
        out, _err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        await proc.wait()
        raise LifeError('PICK_TIMEOUT',
                        f'{timeout} 秒内没选好；这台机器可能没有桌面会话，改用手动填路径', 504)
    path = _decode_out(out)
    if not path:
        raise LifeError('PICK_CANCELLED', '没有选文件夹。要是点了也没弹出窗口，说明这台机器没有桌面，直接填路径吧')
    return path


def error(message):
    return {'status': 'error', 'message': str(message)[:400]}


def register_routes(context, core, scheduler=None, delivery=None, plugin_name='astrbot_plugin_life',
                    plugin_config=None, apply_config=None):
    """把管理页接口挂到 AstrBot 面板上。

    Args:
        context: AstrBot 的 Context，用来 register_web_api。
        core: LifeCore 实例。
        scheduler: 复用的 Scheduler；不传就自己建一个（与插件内那个共享同一份库）。
        delivery: 复用的 Delivery。
        plugin_name: 插件目录名，同时是面板转发的路径前缀。

    Returns:
        成功注册的路由条数。
    """
    from astrbot.api import logger
    from astrbot.api.web import request as web_request

    scheduler = scheduler or Scheduler(core)
    delivery = delivery or Delivery(core)
    prefix = f'/{plugin_name}/api'
    _, media_files = _resolve_media()

    caps = CapabilityApi(core, context)

    async def read_body():
        body = await web_request.json(default={})
        return body if isinstance(body, dict) else {}

    async def bootstrap():
        # 面板模式下鉴权由面板登录态承担，页面不再自己发令牌。
        # journal_media：手札附件现在放插件数据目录，页面按这个前缀去拿
        # （从当前请求的路径推出来，面板把插件 API 挂在 /…/extensions/<plugin>/api/ 下）。
        base = ''
        try:
            here = str(web_request.path or '')
            if here.endswith('/bootstrap'):
                base = here[:-len('bootstrap')] + 'journal-media/'
        except Exception:
            base = ''
        return ok({'token': '', 'demo': False, 'version': '0.6.0', 'tools': 'host',
                   'journal_media': base})

    async def journal_media_view(filename):
        # 手札的配图 / 视频：文件在 data/plugin_data/astrbot_plugin_life/journal/，
        # 不走页面静态目录，走这里。
        from . import journal_media as media
        path = media.file_of(filename)
        if path is None:
            return JSONResponse({'message': '附件不存在'}, 404)
        response = FileResponse(path)
        response.headers['Cache-Control'] = 'public, max-age=86400'
        return response

    async def state():
        data=await asyncio.to_thread(core.snapshot)
        if hasattr(core,'collab_state') and data['runtime'].get('peer_enabled'):
            try:data['collab']=await core.collab_state()
            except Exception:data['collab']={'connected':False}
        return ok(data)

    async def shadow_result(preview=False):
        bridge=getattr(core,'shadow_bridge',None)
        if not bridge:return ok({'mode':'off','items':[]})
        try:
            query=bridge.preview if preview else bridge.panel
            data=await asyncio.wait_for(query(),1.5)
            if bridge is getattr(core,'shadow_bridge',None):return ok(data)
        except Exception:
            pass
        return ok({'mode':'unavailable','items':[]})

    async def shadow_view():
        return await shadow_result()

    async def shadow_candidates():
        return await shadow_result(True)

    async def context_view():
        return ok(await asyncio.to_thread(core.context))

    async def media():
        return ok({'available': bool(media_files), 'count': len(media_files),
                   'items': [{'id': key, 'title': value['title'], 'group': value['group'],
                              'src': '/media/'+value['path'].name, 'alt': value['title'] + ' · 场景插画'}
                             for key, value in sorted(media_files.items())]})

    async def history(record_id: str):
        return ok(await asyncio.to_thread(core.history, record_id))

    async def messages(session_id: str):
        return ok(await asyncio.to_thread(scheduler.messages, session_id))

    async def wake_log():
        body = WakeLogBody(**await read_body())
        return ok(await asyncio.to_thread(lambda: core.wake_log(**body.model_dump())))

    async def collection_seen():
        body = CollectionSeenBody(**await read_body())
        return ok(await asyncio.to_thread(core.see_collection, body.id))

    async def media_data():
        body = MediaDataBody(**await read_body())
        return ok(await asyncio.to_thread(media_data_url, body.src))

    async def guestbook_add():
        body = GuestbookBody(**await read_body())
        from . import guestbook
        return ok(await asyncio.to_thread(guestbook.add, core, body.body))

    async def guestbook_delete():
        body = GuestbookDeleteBody(**await read_body())
        from . import guestbook
        return ok(await asyncio.to_thread(guestbook.remove, core, body.id))

    async def write():
        body = WriteBody(**await read_body())
        return ok(await asyncio.to_thread(lambda: core.put(ADMIN, **body.model_dump())))

    async def archive(record_id: str):
        body = ArchiveBody(**await read_body())
        return ok(await asyncio.to_thread(lambda: core.archive(ADMIN, record_id, **body.model_dump())))

    async def grant():
        body=DiaryGrant(**await read_body())
        return ok(await asyncio.to_thread(core.grant_diary,ADMIN,**body.model_dump()))

    async def draft_history():
        body=DraftQuery(**await read_body())
        return ok(await asyncio.to_thread(core.draft_history,body.title))

    async def focus():
        body = FocusBody(**await read_body())
        return ok(await asyncio.to_thread(core.focus, ADMIN, **body.model_dump()))

    async def activity_list():
        return ok(await asyncio.to_thread(core.activities.list))

    async def activity_decisions():
        return ok(await asyncio.to_thread(core.activities.decisions))

    async def activity_history(activity_id: str):
        return ok(await asyncio.to_thread(core.activities.history,activity_id))

    async def activity_create():
        body=ActivityCreateBody(**await read_body())
        return ok({'id':await asyncio.to_thread(core.activities.create,body.title,body.op_id)})

    async def activity_transition(activity_id: str):
        body=ActivityTransitionBody(**await read_body())
        return ok(await asyncio.to_thread(core.activities.transition,activity_id,body.action,body.expected_revision,body.op_id,body.checkpoint))

    async def config():
        body = ConfigBody(**await read_body())
        result=await asyncio.to_thread(lambda: core.configure(ADMIN, **body.model_dump()))
        if 'runtime' in body.patch and apply_config:
            await apply_config()
            from .host import identity
            caps.prober.umo,caps.prober.sender,_=identity(context,core.overrides().get('owner_umo',core.runtime.get('owner_umo','')))
        await asyncio.to_thread(scheduler.ensure_base)
        await asyncio.to_thread(scheduler.ensure_plan)
        return ok(result)

    async def forecast():
        body=ConfigBody(**await read_body())
        return ok(await asyncio.to_thread(core.configure,ADMIN,preview=True,**body.model_dump()))

    async def assign_legacy():
        name=(await read_body()).get('persona')
        if not name or name!=core.diary_persona():raise LifeError('PERSONA_CHANGED','请刷新并确认人格')
        return ok({'count':await asyncio.to_thread(core.own_legacy,name)})

    async def condition(record_id: str):
        # 只读看一眼能不能跑，不建事项、不动账本
        from .execution import Execution
        return ok(await asyncio.to_thread(lambda: Execution(core).condition(ADMIN, record_id)))

    async def wake():
        body = WakeBody(**await read_body())
        return ok(await asyncio.to_thread(lambda: scheduler.add(ADMIN, **body.model_dump())))

    async def wake_now():
        data=await read_body()
        if not core.profile()['enabled']:raise LifeError('PAUSED','请先启用生活')
        def add():return scheduler.add(ADMIN,core.clock()+1000,data.get('reason'),data.get('op_id'))
        return ok(await asyncio.to_thread(add))

    async def topic():
        body = TopicBody(**await read_body())
        return ok(await asyncio.to_thread(lambda: core.add_topic(ADMIN, **body.model_dump())))

    async def rename_topic():
        body = TopicRenameBody(**await read_body())
        return ok(await asyncio.to_thread(
            lambda: core.rename_topic(ADMIN, body.id, body.name, body.op_id)))

    async def delete_topic():
        body = TopicDeleteBody(**await read_body())
        return ok(await asyncio.to_thread(
            lambda: core.delete_topic(ADMIN, body.id, body.op_id)))

    async def cancel(wake_id: str):
        return ok(await asyncio.to_thread(scheduler.cancel, ADMIN, wake_id))

    async def tick():
        # 一次唤醒可能跑上百秒（模型 + 工具），不能让人在页面上干等。
        # 立刻返回，真活儿丢后台，结果去 /api/state 看。
        async def _run():
            try:
                await scheduler.tick_async()
            except Exception as exc:
                logger.warning(f'[life] 后台唤醒失败: {exc!r}')
        guard = getattr(core, 'runtime_guard', None)
        if guard is None:
            asyncio.create_task(_run())
        else:
            guard.require(autonomous=True)
            guard.spawn(_run, 'life-panel-tick')
        return ok({'status': 'started'})

    async def material(day: str):
        return ok(await asyncio.to_thread(delivery.close_day, day))

    # ---- 能力指向 --------------------------------------------------------
    async def capabilities():
        return ok(await asyncio.to_thread(caps.meta))

    async def bind(action_id: str):
        body = BindingBody(**await read_body())
        return ok(await asyncio.to_thread(
            lambda: caps.save(action_id, body.mode, body.ref, body.flow,
                              body.label, body.tools,
                              body.api.model_dump() if body.api else None)))

    async def unbind(action_id: str):
        return ok(await asyncio.to_thread(caps.unbind, action_id))

    async def probe(action_id: str):
        body = ProbeBody(**await read_body())
        return ok(caps.start_probe(action_id, body.strategy))

    async def probe_history(action_id: str):
        return ok(await asyncio.to_thread(caps.probes, action_id))

    # ---- 路径选择 --------------------------------------------------------
    async def fs_list():
        body = ListBody(**await read_body())
        return ok(await asyncio.to_thread(caps.list_dir, body.mode, body.ref))

    async def fs_browse():
        body = await read_body()
        return ok(await asyncio.to_thread(browse_dirs, body.get('path') or ''))

    async def fs_roots_view():
        return ok(await asyncio.to_thread(caps.roots))

    async def fs_roots():
        body = RootsBody(**await read_body())
        return ok(await asyncio.to_thread(caps.set_roots, body.roots))

    async def fs_pick():
        body = PickBody(**await read_body())
        return ok({'path': await pick_folder(body.title)})

    async def providers():
        return ok(await asyncio.to_thread(caps.providers))

    # ---- AI 扫目录 -------------------------------------------------------
    async def scan_start():
        body = ScanBody(**await read_body())
        return ok(caps.scan_start(body.root, body.depth, body.action_id))

    async def scan_state():
        return ok(caps.scan_view())

    async def scan_apply():
        body = ApplyBody(**await read_body())
        return ok(await asyncio.to_thread(
            caps.apply_bindings, [item.model_dump() for item in body.items]))

    # ---- AI 修一下 -------------------------------------------------------
    async def fix_start(action_id: str):
        return ok(caps.fix_start(action_id))

    async def fix_view(action_id: str):
        return ok(caps.fix_view(action_id))

    async def fix_apply(action_id: str):
        return ok(await caps.fix_apply(action_id))

    async def fix_history(action_id: str):
        return ok(await asyncio.to_thread(caps.fix_history, action_id))

    async def fix_all():
        return ok(await asyncio.to_thread(caps.fix_history, ''))

    # ---- 新建工具 --------------------------------------------------------
    async def tool_draft():
        body = DraftBody(**await read_body())
        return ok(caps.draft_start(body.action_id, body.goal))

    async def delete_caps():
        try:
            body = DeleteBody(**await read_body())
        except Exception:
            raise LifeError('BAD_BODY', '提交的内容格式不对，检查一下要删的清单')
        return ok(await asyncio.to_thread(caps.delete_actions, body.ids))

    async def new_action():
        try:
            body = NewActionBody(**await read_body())
        except Exception:
            raise LifeError('BAD_BODY', '提交的内容格式不对，检查一下英文名 / 中文名 / 描述')
        return ok(await asyncio.to_thread(caps.create_action, body.action_id, body.name, body.desc))

    async def tool_draft_view():
        return ok(caps.draft_view())

    async def tool_draft_save():
        body = DraftSaveBody(**await read_body())
        return ok(await asyncio.to_thread(
            caps.draft_save, body.action_id, body.code, body.readme, body.slug))

    async def fs_scan():
        # 指着的这层是坏的，往上找有没有像样的工具
        body = ListBody(**await read_body())
        return ok(await asyncio.to_thread(caps.scan_up, body.ref))

    def guarded(handler):
        """统一兜底：业务错误和意外异常都以 {status:error} 返回，不让 500 冒到面板。"""
        async def wrapper(**path_values):
            try:
                guard = getattr(core, 'runtime_guard', None)
                if guard is not None and not guard.active:
                    return error('生活实例已停止，请刷新面板')
                if getattr(core, 'dev_paused', False):
                    from .dev_runtime import SAFE_HANDLERS
                    if handler.__name__ not in SAFE_HANDLERS:
                        return error('隔离开发版未开放此操作')
                return await handler(**path_values)
            except LifeError as exc:
                return error(exc.message)
            except Exception as exc:
                logger.warning(f'[life] {handler.__name__} 失败: {exc!r}')
                return error(repr(exc)[:200])
        wrapper.__name__ = handler.__name__
        return wrapper

    async def runtime_save():
        """设置页「唤醒调试」：总开关 + 唤醒规则（管理员 / 间隔唤醒 / 保持在线时长）。

        两层一起改：
          · 插件配置（AstrBotConfig）：heartbeat / heartbeat_interval / owner_umo
          · 运行配置（profile，走 core.configure 留审计）：enabled / awake_minutes
        先校验完再写，避免"写了一半报错"。
        """
        body = RuntimeBody(**await read_body())
        if plugin_config is None:
            raise LifeError('NO_CONFIG', '插件配置没接上，改不了唤醒规则')
        cfg = plugin_config
        p = await asyncio.to_thread(core.profile)
        if p['revision'] != body.expected_revision:
            raise LifeError('REVISION_CONFLICT', '配置已变化，请刷新')

        # —— 先校验 ——
        try:
            cur_interval = int(cfg.get('heartbeat_interval', 60) or 60)
        except (TypeError, ValueError):
            cur_interval = 60
        interval_min = max(1, (cur_interval + 59) // 60)
        if body.heartbeat_interval_min is not None:
            if not 1 <= int(body.heartbeat_interval_min) <= 1440:
                raise LifeError('INVALID_CONFIG', '唤醒间隔需为 1–1440 分钟')
            interval_min = int(body.heartbeat_interval_min)
        if body.awake_minutes is not None and not 0 <= int(body.awake_minutes) <= 240:
            raise LifeError('INVALID_CONFIG', '保持在线时长需为 0–240 分钟')
        awake = int(p['awake_minutes']) if body.awake_minutes is None else int(body.awake_minutes)
        try:
            admins = [str(x).strip() for x in ((context.get_config() or {}).get('admins_id') or []) if str(x).strip()]
        except Exception:
            admins = []
        owner_umo = str(cfg.get('owner_umo') or '')
        if body.owner_admin_id is not None:
            aid = str(body.owner_admin_id).strip()
            if not aid:
                raise LifeError('INVALID_CONFIG', '请选择唤醒用的管理员')
            if admins and aid not in admins:
                raise LifeError('INVALID_CONFIG', '这个 id 不在 AstrBot 的管理员名单里')
            owner_umo = next((r['umo'] for r in core.runtime['admins'] if r['id']==aid),'')
        runtime={}
        if body.owner_admin_id is not None:runtime['owner_umo']=owner_umo
        if body.heartbeat_interval_min is not None:runtime['heartbeat_interval']=interval_min*60
        patch = {'runtime':runtime}
        if body.enabled is not None:
            patch['enabled'] = bool(body.enabled)
        if body.awake_minutes is not None:
            patch['awake_minutes'] = awake
            patch['min_online_minutes']=0
        if patch:
            await asyncio.to_thread(core.configure, ADMIN, patch, body.expected_revision, body.op_id)

        if callable(apply_config):
            await apply_config()
            from .host import identity
            caps.prober.umo,caps.prober.sender,_=identity(context,core.overrides().get('owner_umo',core.runtime.get('owner_umo','')))
        return ok(await asyncio.to_thread(core.snapshot))

    routes = [
        ('/bootstrap', bootstrap, ['GET']),
        ('/journal-media/<filename>', journal_media_view, ['GET']),
        ('/state', state, ['GET']),
        ('/context', context_view, ['GET']),
        ('/shadow', shadow_view, ['GET']),
        ('/shadow/candidates', shadow_candidates, ['GET']),
        ('/media', media, ['GET']),
        ('/records/<record_id>/history', history, ['GET']),
        ('/sessions/<session_id>/messages', messages, ['GET']),
        ('/wake-log', wake_log, ['POST']),
        ('/collection/seen', collection_seen, ['POST']),
        ('/media-data', media_data, ['POST']),
        ('/guestbook', guestbook_add, ['POST']),
        ('/guestbook/delete', guestbook_delete, ['POST']),
        ('/records', write, ['POST']),
        ('/records/<record_id>/archive', archive, ['POST']),
        ('/diary-grant', grant, ['POST']),
        ('/draft-history', draft_history, ['POST']),
        ('/focus', focus, ['POST']),
        ('/config', config, ['POST']),
        ('/forecast', forecast, ['POST']),
        ('/assign-legacy', assign_legacy, ['POST']),
        ('/runtime', runtime_save, ['POST']),
        ('/activities', activity_list, ['GET']),
        ('/activity-decisions', activity_decisions, ['GET']),
        ('/activities', activity_create, ['POST']),
        ('/activities/<activity_id>', activity_history, ['GET']),
        ('/activities/<activity_id>', activity_transition, ['POST']),
        ('/conditions/<record_id>', condition, ['GET']),
        ('/wakes', wake, ['POST']),
        ('/wake-now',wake_now,['POST']),
        ('/topics', topic, ['POST']),
        ('/topics/rename', rename_topic, ['POST']),
        ('/topics/delete', delete_topic, ['POST']),
        ('/wakes/<wake_id>/cancel', cancel, ['POST']),
        ('/tick', tick, ['POST']),
        ('/material/<day>', material, ['POST']),
        ('/capabilities', capabilities, ['GET']),
        ('/capabilities/<action_id>/binding', bind, ['POST']),
        ('/capabilities/<action_id>/unbind', unbind, ['POST']),
        ('/capabilities/<action_id>/probe', probe, ['POST']),
        ('/capabilities/<action_id>/probes', probe_history, ['GET']),
        ('/fs/list', fs_list, ['POST']),
        ('/fs/browse', fs_browse, ['POST']),
        ('/fs/roots', fs_roots, ['POST']),
        ('/fs/roots/view', fs_roots_view, ['GET']),
        ('/fs/pick', fs_pick, ['POST']),
        ('/providers', providers, ['GET']),
        ('/fs/scan', fs_scan, ['POST']),
        ('/scan/start', scan_start, ['POST']),
        ('/scan/state', scan_state, ['GET']),
        ('/scan/apply', scan_apply, ['POST']),
        ('/capabilities/<action_id>/fix', fix_start, ['POST']),
        ('/capabilities/<action_id>/fix/view', fix_view, ['GET']),
        ('/capabilities/<action_id>/fix/apply', fix_apply, ['POST']),
        ('/capabilities/<action_id>/fixes', fix_history, ['GET']),
        ('/fixes', fix_all, ['GET']),
        ('/tools/draft', tool_draft, ['POST']),
        ('/tools/draft/view', tool_draft_view, ['GET']),
        ('/tools/draft/save', tool_draft_save, ['POST']),
        ('/capabilities/new', new_action, ['POST']),
        ('/capabilities/delete', delete_caps, ['POST']),
    ]
    registered = 0
    for route, handler, methods in routes:
        try:
            context.register_web_api(prefix + route, guarded(handler), methods, f'生活 · {route.strip("/")}')
            registered += 1
        except Exception as exc:
            logger.warning(f'[life] 注册面板接口失败 {route}: {exc!r}')
    logger.info(f'[life] 面板接口已注册 {registered}/{len(routes)} 条')
    return registered

