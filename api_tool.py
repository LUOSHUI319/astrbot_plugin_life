"""让唤醒时的"我"能真的用上接入好的 API。

API 注入那张表登记的是"这件事归这个端点干"。光登记没用——
模型得有个口子把话递过去。这个工具就是那个口子，只认已经登记过的能力，
不许它临时拼一个地址出去。

两种来源都走同一条路：
  astrbot → 宿主的 provider 实例（text_chat）
  custom  → openai 兼容的 /chat/completions
"""
import asyncio
from dataclasses import dataclass, field
from typing import Any

from astrbot.core.agent.tool import FunctionTool

from .domain import LifeError
from .prober import run_api


@dataclass
class ApiCallTool(FunctionTool):
    name: str = 'life_api_call'
    description: str = (
        '用一个已经接入好的 API 端点做事。比如「看图」接的是某个多模态 API，'
        '就把要问的话发给它。capability 填生活插件能力页里那个能力的编号'
        '（例如 vision / listen / draw）；不知道有哪些就先别调。'
        '只能调已经登记过的端点，不能临时指定地址。'
    )
    parameters: dict = field(default_factory=lambda: {
        'type': 'object',
        'properties': {
            'capability': {
                'type': 'string',
                'description': '能力编号，例如 vision、listen、speech',
            },
            'prompt': {
                'type': 'string',
                'description': '要递给这个端点的话，写清楚要它做什么',
            },
        },
        'required': ['capability', 'prompt'],
    })
    host: Any = None
    core: Any = None

    async def call(self, outer, **kwargs) -> str:
        capability = str(kwargs.get('capability') or '').strip()
        prompt = str(kwargs.get('prompt') or '').strip()
        if not capability or not prompt:
            return '差点东西：capability 和 prompt 都得给。'
        if self.core is None or self.host is None:
            return '插件没接上，调不了。'
        try:
            binder = self.core.binder()
            binding = await asyncio.to_thread(binder.get, capability)
            if not binding:
                return f'「{capability}」还没有接入方式，先别说能用它。'
            if binding['mode'] != 'api':
                return f'「{capability}」不是 API 注入，走别的路子。'
            cfg = await asyncio.to_thread(binder.api_config, capability)
            if not cfg:
                return '这个能力的 API 配置丢了，重新存一次。'
            text = await run_api(self.host, cfg, prompt, timeout=120)
            if not text:
                return '端点回了个空。'
            return text[:6000]
        except LifeError as exc:
            return f'没调通：{exc.message}'
        except asyncio.TimeoutError:
            return '端点超时了，这条先记着没做完。'
        except Exception as exc:
            return f'没调通：{exc!r}'[:300]


def api_capabilities(core):
    """已登记成 API 注入的能力，给提示词用。key 当然不带。"""
    try:
        binder = core.binder()
        binding = binder.all()
        apis = binder.api_map()
    except Exception:
        return []
    out = []
    for action_id, row in sorted(binding.items()):
        if row.get('mode') != 'api':
            continue
        cfg = apis.get(action_id) or {}
        out.append({'action_id': action_id, 'label': row.get('label') or action_id,
                    'source': cfg.get('source', ''),
                    'endpoint': ('AstrBot 提供商 ' + (cfg.get('provider_id') or '')
                                 if cfg.get('source') == 'astrbot'
                                 else (cfg.get('base_url') or '')),
                    'model': cfg.get('model') or ''})
    return out
