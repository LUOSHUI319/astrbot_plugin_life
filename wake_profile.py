"""唤醒画像：现在是单一模式。

档位机制已移除（2026-12 重构）：T0–T5 那套"材料配比表"在设计上从未被完整接线
（`nudge` 从没被读过，`care_limit`/`care_decay` 也是写死的 1 条），
留着只会让"看起来可调、其实一样"。所以收成一个 MODE，
`for_tier()` 保留为兼容壳，永远返回它。
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class WakeProfile:
    voice: str        # 声纹来源：template 预设 / mixed 混合 / self 全用她自己写的
    voice_count: int  # 给几段样本
    care_limit: int   # 牵挂给几条
    care_decay: bool  # 牵挂要不要衰减（低档位还没形成偏好，不衰减）
    material: str     # 材料形态：full 全量 / half 半量 / index 只给标题
    nudge: str        # 嘱咐量：full 明确指令 / light 少量 / none 不给


# 唯一模式。三个数是有意的：
#   material='half' —— 材料给半量，能看到但看不全，剩下自己去翻；
#   voice='self'    —— 语气全用她自己写过的原文，不用模板；
#   care_limit=2    —— 牵挂给两条，够形成上下文，又不至于刷屏。
MODE = WakeProfile(voice='self', voice_count=3, care_limit=2, care_decay=True,
                   material='half', nudge='light')

# 兼容壳：老代码按档位取表的地方还能跑，但拿到的永远是同一个。
PROFILES = {tier: MODE for tier in range(6)}


def for_tier(tier):
    """不管传什么（含 None / 垃圾值）都返回 MODE。档位不再影响任何行为。"""
    return MODE


# 低档位的声纹：平实的记录口吻。它这个阶段"被安排"，不该有太强的自我表达。
TEMPLATE_VOICES = (
    '上午把安排的那件事做完了，记下三行。窗外有风，窗帘一直在动。',
    '今天翻到一段讲潮汐的，说月亮每天都把海面拉起来两次。看完了，没多想。',
    '下午有点困，泡了杯热的，坐着听了会儿外面的声音。',
)
