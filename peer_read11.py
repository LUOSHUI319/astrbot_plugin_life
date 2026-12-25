"""独立安装的只读适配器；不导入对端，也不缓存实例。"""
import asyncio
import math


def verified(manager, pid):
    if not isinstance(pid, str) or not pid or pid.strip() != pid:
        return False
    rows = [p for p in (getattr(manager, 'personas_v3', None) or []) if p['name'] == pid]
    return len(rows) == 1 and manager.get_persona_v3_by_id(pid) == rows[0]


def current_persona(context, config):
    """AstrBot 当前生效的默认人格；显式 solo_persona 只在配置时才覆盖。

    宿主以 name 作为 persona 的唯一 ID，所以这里只接受"唯一且能按 ID 回查一致"的名称。
    默认人格取 selected_default_persona_v3，也就是 AstrBot 实际在用的那一个，
    不再要求用户单独填一份 solo_persona。
    """
    manager = getattr(context, 'persona_manager', None)
    if manager is None:
        return None
    pid = config.get('solo_persona') if hasattr(config, 'get') else None
    if pid:
        # 手填的名字必须核实：唯一、且能按 ID 回查一致
        return pid if verified(manager, pid) else None
    # 默认人格来自宿主本身的选中项，是权威值，不再二次核实
    row = getattr(manager, 'selected_default_persona_v3', None)
    return row.get('name') if isinstance(row, dict) else None


def active(context, name):
    matches = [m.star_cls for m in context.get_all_stars()
               if getattr(m, 'name', None) == name and getattr(m, 'activated', None) is True]
    if len(matches) == 1 and not isinstance(matches[0], type):
        return matches[0]


async def read_fish(context, pid):
    try:
        name = 'astrbot_plugin_fish_heart'
        inst = active(context, name)
        if inst is None or not verified(context.persona_manager, pid):
            return {}
        data = await asyncio.wait_for(asyncio.to_thread(inst.life_mood_v1, pid), .5)
        if (active(context, name) is not inst or not verified(context.persona_manager, pid)
                or not isinstance(data, dict) or type(data.get('v')) is not int or data['v'] != 1
                or data.get('persona') != pid or data.get('known') is not True
                or data.get('enabled') is not True):
            return {}
        result = {'known': True, 'enabled': True, 'persona': pid}
        result.update({k: data[k] for k in ('in_nap', 'tired') if type(data.get(k)) is bool})
        drives = data.get('drives')
        if isinstance(drives, dict):
            values = {k: v for k, v in drives.items() if k in (
                'attachment','curiosity','intimacy','social','stress','fatigue','joy','reflection','duty')
                and type(v) in (int, float) and math.isfinite(v)}
            if values:
                result['drives'] = values
        return result
    except Exception:
        return {}
