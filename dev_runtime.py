from pathlib import Path
from . import build_policy
from .build_policy import SANDBOX, REGRESSION

# 生产实装变体：仅当 build_policy.PRODUCTION 为真时跳过开发期隔离护栏。
# 开发树与隔离包都不设置该开关，所以回归路径不受影响。
PRODUCTION = bool(getattr(build_policy, 'PRODUCTION', False))

SAFE_HANDLERS = frozenset(('activity_list','activity_create','activity_transition','activity_history','activity_decisions','bootstrap','state','media','shadow_view','config','write','history','archive','context_view','messages','condition'))

def validate_root():
    from astrbot.core.utils.astrbot_path import get_astrbot_root
    root = Path(get_astrbot_root()).resolve()
    if PRODUCTION:
        return None
    if REGRESSION and root.parent == Path(SANDBOX) and root.name.startswith('offline_'):
        return None
    marker = root / '.life_dev11'
    if (root.parent != Path(SANDBOX) or not root.name.startswith('offline_')
            or Path(__file__).resolve().parent != root/'data'/'plugins'/'astrbot_plugin_life'
            or not marker.is_file() or marker.resolve() != marker
            or marker.read_bytes() != b'paused-v1'):
        raise RuntimeError('Life dev11 requires an isolated paused instance')
    return root
