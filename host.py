"""Session resolution shared by the panel, probes and autonomous wakes."""
import inspect


async def resolve_persona(context, umo, conversation_persona_id=None, platform_name=None):
    """兼容各版 AstrBot 的 resolve_selected_persona。

    老签名：resolve_selected_persona(umo=, platform_name=) → 3 元组
    新签名：多一个 conversation_persona_id → 4 元组
    这里按 signature 判断能不能传 conversation_persona_id，返回值也按长度补齐成 4 元组，
    调用方不用再关心版本差。2026-12-15：以前三处直接按新签名写死了，换个 AstrBot 版本
    就能把每次唤醒都打成 THINK_ERROR（TypeError: unexpected keyword argument）。
    """
    manager = getattr(context, 'persona_manager', None)
    fn = getattr(manager, 'resolve_selected_persona', None)
    if not callable(fn):
        return None, None, None, False
    kw = {'umo': umo}
    if platform_name is not None:
        kw['platform_name'] = platform_name
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        params = {}
    if 'conversation_persona_id' in params:
        kw['conversation_persona_id'] = conversation_persona_id
    out = await fn(**kw)
    values = out if isinstance(out, tuple) else (out,)
    pid = values[0] if len(values) > 0 else None
    row = values[1] if len(values) > 1 else None
    force = values[2] if len(values) > 2 else None
    special = values[3] if len(values) > 3 else False
    return pid, row, force, special


def options(context, current=''):
    try:
        cfg=context.get_config() or {}
    except Exception:
        cfg={}
    platforms={str(x['id']):str(x.get('type') or 'aiocqhttp') for x in cfg.get('platform',[]) if x.get('id') and x.get('enable',True)}
    platforms=platforms or {'default':'aiocqhttp'}
    rows=[]
    for raw in cfg.get('admins_id',[]):
        aid=str(raw).strip()
        if not aid:continue
        for platform,kind in platforms.items():
            umo=f'{platform}:FriendMessage:{aid}'
            rows.append(dict(id=aid,umo=umo,platform=kind,current=umo==current))
    return rows


def identity(context, umo=''):
    rows=options(context,umo)
    choice=next((r for r in rows if r['current']),None)
    if not umo and rows:choice=rows[0]
    if choice:return choice['umo'],choice['id'],choice['platform']
    return umo,(umo.split(':',2)[-1] if umo else 'life-solo'),'aiocqhttp'


async def persona(context, config, umo):
    manager=context.persona_manager
    if config.get('solo_persona'):
        return manager.get_persona_v3_by_id(config['solo_persona'])
    if umo and hasattr(manager,'resolve_selected_persona'):
        conv_mgr=getattr(context,'conversation_manager',None)
        conversation=None
        if conv_mgr:
            cid=await conv_mgr.get_curr_conversation_id(umo)
            if cid:conversation=await conv_mgr.get_conversation(umo,cid)
        _,row,_,_=await resolve_persona(context, umo,
            getattr(conversation,'persona_id',None), identity(context,umo)[2])
        if row:return row
    return await manager.get_default_persona_v3(umo)
