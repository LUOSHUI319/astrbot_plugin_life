"""能力检测：真去用一下，然后让主模型判它是活着还是坏了。

三种模式三条路——
  manual   没法跑，只能**审读**：把流程给模型，问它在这台机器上能不能走通。
  plugin   把插件里抓出来的工具真调一次，看它是"缺参数"还是"实现坏了"。
  toolkit  三步真用：--help 拿用法 → 读 README → 让模型编一条最小命令真跑。

判定只有三种：ok / broken / empty。empty 就是"命令跑通了但没吐出东西"，
空壳页、空输出、只有导航条——这种最容易骗人，所以单拎出来。

模型只负责解释和补刀，不许它改判定：判定先由现场（rc、输出长度、异常）定死，
模型判的和现场差太远时以现场为准，它那句解释照样留着看。
"""
from pathlib import Path
import asyncio
import json
import re
import sys
import time

from .domain import LifeError
from . import bindings as bindings_mod

HELP_TIMEOUT = 25
RUN_TIMEOUT = 90
MODEL_TIMEOUT = 60
# 少到这个程度就不算"有内容"：导航条、空壳页、一句 "Done" 都会落在这
MIN_OUTPUT = 80

DIAG_SYSTEM = (
    "你是 AstrBot 插件「生活」的能力接入诊断员。用户把一个能力指向了某个位置，"
    "下面是一次真实执行的现场。你的活儿是判断它现在到底能不能用，并说清原因。\n"
    "三种结论：\n"
    "- ok：真的跑成功并拿到实质内容\n"
    "- broken：报错了、超时、缺依赖、路径不对、权限不够、工具没注册上\n"
    "- empty：命令跑通了，但没产出任何有用的东西（空壳页、空输出、只有导航）\n"
    "注意：如果报错只是**缺少必填参数**（比如缺图片、缺关键词），说明工具本身已经注册"
    "可用，这种判 ok，然后在 advice 里写清楚它需要什么参数。\n"
    "另外还要单独判一件事 **matches**：这东西是不是真在做「这个能力」该做的事。\n"
    "- 能跑、输出也正常，但干的是另一件事（比如把文本折行工具接给「搜索」）→ matches=false\n"
    "- 对得上，或者只是缺参数还没真正跑起来 → matches=true\n"
    "只输出一个 JSON 对象，不要代码块，不要额外解释：\n"
    '{"status":"ok|broken|empty","matches":true,'
    '"reason":"不超过 80 字","advice":"不超过 120 字，可以留空"}'
)

ARGS_SYSTEM = (
    "你是命令行工具的调用助手。下面给你一个工具包的入口、用法输出和说明片段。\n"
    "请给出一条**最小可用**的调用参数，用来验证它能不能真的产出内容。\n"
    "只写入口之后的参数，不要把 python 解释器或入口路径写进去。\n"
    "宁可保守：先用最小参数、限制条数，别扫全站别抓大文件。\n"
    '只输出 JSON：{"args":["子命令","关键词","--limit","1"]}'
)

ENTRY_SYSTEM = (
    "你在一个目录里找一个**能直接调起来**的入口，用来验证这个工具能不能用。\n"
    "规则：\n"
    "- 优先能被 python 直接跑的 .py（有 if __name__ == '__main__'、argparse、click 的最好）\n"
    "- 其次 .bat / .cmd / .exe / .js\n"
    "- 别选 tests/、examples/、docs/ 里的东西，除非真没有别的\n"
    "- 同一个功能有多个候选时，选文件名最像「主入口」的那个\n"
    "只输出 JSON，不要解释：\n"
    '{"entry":"相对本目录的路径，找不到就留空","args":["最小参数"],"why":"一句理由"}'
)

# 主流 openai 兼容端点。只是填表便利，填什么都会原样存下来。
API_PRESETS = (
    ('DeepSeek', 'https://api.deepseek.com/v1'),
    ('OpenAI', 'https://api.openai.com/v1'),
    ('通义千问 · DashScope 兼容', 'https://dashscope.aliyuncs.com/compatible-mode/v1'),
    ('Moonshot / Kimi', 'https://api.moonshot.cn/v1'),
    ('智谱 GLM', 'https://open.bigmodel.cn/api/paas/v4'),
    ('硅基流动 SiliconFlow', 'https://api.siliconflow.cn/v1'),
    ('OpenRouter', 'https://openrouter.ai/api/v1'),
    ('MiniMax', 'https://api.minimax.chat/v1'),
    ('本机 Ollama', 'http://127.0.0.1:11434/v1'),
    ('本机 LM Studio', 'http://127.0.0.1:1234/v1'),
)

# AstrBot 的提供商类型 → 人话
PROVIDER_KIND = {
    'chat_completion': '对话 / 多模态',
    'text_to_speech': '语音合成',
    'speech_to_text': '语音转写',
    'embedding': '向量化',
    'rerank': '重排',
    'decision': '轻量决策',
}


def _decode(raw):
    if raw is None:
        return ''
    if isinstance(raw, str):
        return raw
    for encoding in ('utf-8', 'gbk'):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode('utf-8', 'replace')


def _clip(value, limit):
    text = '' if value is None else str(value)
    return text if len(text) <= limit else text[:limit] + '…'


def _json_block(text):
    """模型爱在 JSON 前后说话，抠出第一个完整对象。"""
    start = text.find('{')
    while start != -1:
        depth = 0
        for index, char in enumerate(text[start:], start):
            if char == '{':
                depth += 1
            elif char == '}':
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:index + 1])
                    except ValueError:
                        break
        start = text.find('{', start + 1)
    return None


def _readme(folder):
    base = Path(folder)
    for name in ('README.md', 'readme.md', 'Readme.md', 'README.txt', '使用说明.md'):
        candidate = base / name
        if candidate.is_file():
            try:
                return _clip(candidate.read_text(encoding='utf-8', errors='replace'), 1500)
            except OSError:
                return ''
    return ''


def _command_for(entry, args):
    """入口 + 参数 → 一条能跑的 argv。"""
    path = Path(entry)
    suffix = path.suffix.lower()
    if suffix == '.py':
        return [sys.executable, str(path), *args]
    if suffix in ('.bat', '.cmd'):
        return ['cmd', '/c', str(path), *args]
    if suffix == '.js':
        return ['node', str(path), *args]
    return [str(path), *args]


def failed_plugins(context):
    """AstrBot 里加载失败的插件：{目录名: {name, error, trace}}。

    `_star_manager` 是宿主挂在 context 上的私有属性，取不到就返回空——
    宁可少一条提示，也别因为这个炸掉检测。
    """
    if context is None:
        return {}
    manager = (getattr(context, '_star_manager', None)
               or getattr(context, 'star_manager', None))
    failed = getattr(manager, 'failed_plugin_dict', None) if manager else None
    if not isinstance(failed, dict):
        return {}
    out = {}
    for dir_name, info in failed.items():
        if isinstance(info, dict):
            out[str(dir_name)] = {
                'name': str(info.get('display_name') or info.get('name') or dir_name),
                'error': str(info.get('error') or '未知错误')[:400],
                'trace': str(info.get('error_trace') or '')[:1500],
            }
        else:
            out[str(dir_name)] = {'name': str(dir_name), 'error': str(info)[:400], 'trace': ''}
    return out


def plugin_load_error(context, folder):
    """这个插件目录是不是加载失败了。是就把它自己记的原因交出来。"""
    name = Path(str(folder or '')).name
    return failed_plugins(context).get(name) if name else None


def live_tools(context, folder):
    """从 AstrBot 现成的工具集里，挑出属于这个插件目录的工具。

    handler_module_path 形如 data.plugins.astrbot_plugin_mmx_cli_tool.mmx.tools.x，
    拿插件目录名去对，比拿正则扫源码准——源码里工具名常常是类属性，扫不出来。
    """
    name = Path(str(folder or '')).name
    if not name:
        return []
    llm_tools = getattr(getattr(context, 'provider_manager', None), 'llm_tools', None)
    if llm_tools is None:
        return []
    found = []
    for tool in getattr(llm_tools, 'func_list', None) or []:
        tool_name = str(getattr(tool, 'name', '') or '')
        if not tool_name:
            continue
        # handler_module_path 未必被填上（手搓的 FunctionTool 子类常常没有），
        # 那就看类本身定义在哪个模块里
        module = str(getattr(tool, 'handler_module_path', '') or
                     getattr(type(tool), '__module__', '') or '')
        if name not in module.split('.'):
            continue
        found.append({'name': tool_name,
                      'desc': str(getattr(tool, 'description', ''))[:160],
                      'file': module.split('.')[-1]})
    return found


def list_providers(context):
    """AstrBot 里已经配好的提供商。API 注入那张表就填这个。"""
    manager = getattr(context, 'provider_manager', None)
    if manager is None:
        return []
    out = []
    for cfg in getattr(manager, 'providers_config', None) or []:
        if not isinstance(cfg, dict):
            continue
        pid = str(cfg.get('id') or '').strip()
        if not pid:
            continue
        ptype = str(cfg.get('provider_type') or 'chat_completion')
        model = ''
        for holder in (cfg.get('model_config') or {}, cfg):
            if isinstance(holder, dict):
                model = str(holder.get('model') or holder.get('model_name') or model or '')
        out.append({'id': pid,
                    'label': str(cfg.get('name') or cfg.get('remark') or pid),
                    'type': str(cfg.get('type') or ''),
                    'provider_type': ptype,
                    'kind': PROVIDER_KIND.get(ptype, ptype),
                    'model': model,
                    'enabled': bool(cfg.get('enable', True))})
    return out


async def run_api(context, cfg, prompt, timeout=90):
    """对着一条 API 绑定说一句话，把回答拿回来。

    astrbot 来源走宿主的 provider 实例；custom 走 openai 兼容 HTTP。
    """
    if cfg.get('source') == 'astrbot':
        manager = getattr(context, 'provider_manager', None)
        inst = None
        if manager is not None:
            try:
                inst = await manager.get_provider_by_id(cfg.get('provider_id') or '')
            except Exception:
                inst = None
        if inst is None:
            raise LifeError('NO_PROVIDER', 'AstrBot 里没有这个提供商实例', 503)
        resp = await asyncio.wait_for(inst.text_chat(prompt=prompt, contexts=[]), timeout=timeout)
        return (getattr(resp, 'completion_text', '') or '').strip()

    base = (cfg.get('base_url') or '').rstrip('/')
    if not base:
        raise LifeError('NO_URL', '这条 API 没有填地址')
    import httpx
    headers = {'Content-Type': 'application/json'}
    if cfg.get('api_key'):
        headers['Authorization'] = f"Bearer {cfg['api_key']}"
    body = {'messages': [{'role': 'user', 'content': prompt}], 'max_tokens': 900}
    if cfg.get('model'):
        body['model'] = cfg['model']
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(f'{base}/chat/completions', headers=headers, json=body)
    if resp.status_code != 200:
        raise LifeError('API_FAILED', f'HTTP {resp.status_code}：{resp.text[:200]}', 502)
    try:
        data = resp.json()
        return str(data['choices'][0]['message']['content'] or '').strip()
    except (KeyError, IndexError, TypeError) as exc:
        raise LifeError('API_SHAPE', f'返回不像 openai 格式：{str(data)[:200]}', 502) from exc


class Prober:
    """一次检测跑一趟。结果落 capability_probe，状态由 bindings.decorate 读。"""

    def __init__(self, context, core, binder, umo='', sender=''):
        self.context = context
        self.core = core
        self.binder = binder
        self.umo = umo or ''
        self.sender = sender or ''
        self._current_action = ''

    # ---- 进度：页面上那句"正在检测（xx功能工具能否正常使用）" ---------------
    def _stage(self, action_id, text):
        if getattr(self.core, 'stages', None) is None:
            self.core.stages = {}
        if text:
            self.core.stages[action_id] = text
        else:
            self.core.stages.pop(action_id, None)

    async def _provider(self):
        getter = getattr(self.context, 'get_using_provider_async', None)
        provider = None
        try:
            provider = await getter(umo=self.umo or None) if getter else self.context.get_using_provider(umo=self.umo or None)
        except Exception:
            provider = None
        if provider is None:
            raise LifeError('NO_PROVIDER', '当前没有可用的对话模型，检测没法做', 503)
        return provider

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

    async def _ask(self, provider, prompt, system):
        try:
            resp = await asyncio.wait_for(
                provider.text_chat(prompt=prompt, system_prompt=system, contexts=[]),
                timeout=MODEL_TIMEOUT)
        except asyncio.TimeoutError as exc:
            raise LifeError('MODEL_TIMEOUT', f'模型超过 {MODEL_TIMEOUT} 秒没回话', 504) from exc
        except Exception as exc:
            raise LifeError('MODEL_FAILED', f'模型调用失败：{exc!r}'[:200], 502) from exc
        return (getattr(resp, 'completion_text', '') or '').strip()

    async def ask(self, prompt, system):
        """给扫描器用：拿当前主模型问一句，别的什么都不做。"""
        provider = await self._provider()
        return await self._ask(provider, prompt, system)

    async def _diagnose(self, provider, report):
        text = await self._ask(provider, report, DIAG_SYSTEM)
        parsed = _json_block(text)
        if not isinstance(parsed, dict):
            return None
        status = str(parsed.get('status') or '').strip().lower()
        if status not in ('ok', 'broken', 'empty'):
            return None
        matches = parsed.get('matches')
        return {'status': status,
                'matches': True if matches is None else bool(matches),
                'verdict': _clip(parsed.get('reason'), 300),
                'advice': _clip(parsed.get('advice'), 400)}

    # ---- 外部入口 --------------------------------------------------------
    async def probe(self, action_id, name='', strategy='static'):
        """strategy:
        - static 只做结构化检测（快、便宜）
        - agent  只让模型真跑一遍（贵、但接近真相）
        - auto   先 static，没过自动上 agent 复检，结论以复检为准（默认走这条）
        """
        binding = self.binder.get(action_id)
        if not binding:
            raise LifeError('NO_BINDING', '这个能力还没有指向，先选一种接入方式')
        title = name or action_id
        self._current_action = action_id
        started = time.monotonic()
        provider = await self._provider()
        try:
            if strategy == 'auto':
                self._stage(action_id, f'正在检测（{title}功能工具能否正常使用）')
                first = await self._run_once(binding, provider, 'static')
                self._save(action_id, binding, first, provider, started, 'static')
                if first['status'] != 'ok':
                    self._stage(action_id, f'普通检测没过，正在真跑一遍复检（{title}）')
                    second = await self._run_once(binding, provider, 'agent')
                    mixed = self._merge(first, second)
                    self._save(action_id, binding, mixed, provider, started, 'auto')
            else:
                if strategy == 'agent':
                    self._stage(action_id, f'正在实测（{title}能不能真用）')
                else:
                    self._stage(action_id, f'正在检测（{title}功能工具能否正常使用）')
                item = await self._run_once(binding, provider, strategy)
                self._save(action_id, binding, item, provider, started, strategy)
        finally:
            self._stage(action_id, '')
        return self.binder.latest_probe(action_id)

    async def _run_once(self, binding, provider, strategy):
        if strategy == 'agent':
            return await self._probe_agent(binding, provider)
        if binding['mode'] == 'manual':
            return await self._probe_manual(binding, provider)
        if binding['mode'] == 'api':
            return await self._probe_api(binding, provider)
        if binding['mode'] == 'plugin':
            return await self._probe_plugin(binding, provider)
        return await self._probe_toolkit(binding, provider)

    def _save(self, action_id, binding, result, provider, started, strategy):
        result.setdefault('mode', binding['mode'])
        result.setdefault('ref', binding['ref'])
        result['provider'] = self._name(provider) if provider is not None else ''
        result['strategy'] = strategy
        result['elapsed_ms'] = int((time.monotonic() - started) * 1000)
        return self.binder.save_probe(action_id, result)

    @staticmethod
    def _merge(first, second):
        """复检的结论压过普通检测——但要把普通检测当时的说法留着，别抹掉。"""
        final = dict(second)
        if first['status'] == 'empty' and second['status'] == 'empty':
            final['status'] = 'empty'
        note = f"（普通检测判 {first['status']}：{_clip(first.get('verdict'), 120)}）"
        verdict = _clip(second.get('verdict') or '', 420)
        final['verdict'] = (verdict + ' ' + note) if verdict else note
        if not final.get('advice'):
            final['advice'] = first.get('advice') or ''
        if not final.get('stderr'):
            final['stderr'] = first.get('stderr') or ''
        final['strategy'] = 'auto'
        return final

    # ---- 手写流程：只能审读 ----------------------------------------------
    async def _probe_manual(self, binding, provider):
        report = (
            '【接入方式】手写流程（没有可执行文件，只有一段做法说明）\n'
            f'【能力】{binding["label"] or binding["action_id"]}\n'
            f'【解释器】{sys.executable}\n'
            '【做法说明】\n' + (binding['flow'] or '（空）') + '\n\n'
            '请审读这段说明：它在这台 Windows 机器上能不能走通？\n'
            '有明确可执行命令且步骤完整 → ok；路径/依赖明显不成立 → broken；'
            '只有叙述没有可执行动作 → empty。'
        )
        verdict = await self._diagnose(provider, report)
        if verdict is None:
            raise LifeError('BAD_VERDICT', '模型没有给出可用的判定，再试一次', 502)
        return {'status': verdict['status'], 'command': '（审读，未执行）',
                'exit_code': None, 'stdout': _clip(binding['flow'], 800),
                'stderr': '', 'verdict': verdict['verdict'], 'advice': verdict['advice']}

    # ---- agent 实测：让模型真用一遍 --------------------------------------
    AGENT_SYSTEM = (
        '你现在是在**验收**一个能力接入，不是在陪人聊天。\n'
        '目标：用下面这个能力真做成一件最小的事，然后把实际结果说出来。\n'
        '规矩：\n'
        '- 必须真的调用工具，不许只描述你打算怎么做\n'
        '- 参数要真实、最小：一次只做一件事，别批量、别刷量\n'
        '- 缺参数就补参数再调；一次报错不算结论，换个调法再试一次\n'
        '- 收尾用一句话报告：实际拿到了什么（摘要原文），或者失败就贴错误原文\n'
    )

    def _action_name(self, action_id):
        try:
            return self.core.action_name(action_id)
        except Exception:
            return action_id

    def _agent_plan(self, binding):
        """这个能力该让 agent 怎么用。工具白名单也在这儿定。"""
        mode = binding['mode']
        action = binding['action_id']
        try:
            name = self.core.action_name(action)
        except Exception:
            name = action

        if mode == 'plugin':
            live = [item['name'] for item in live_tools(self.context, binding['ref'])]
            try:
                chosen = [str(x) for x in json.loads(binding.get('tools') or '[]')]
            except (TypeError, ValueError):
                chosen = []
            picked = [item for item in chosen if item in live] or chosen or live
            if not picked:
                return None, None
            names = picked[:3]
            return names, (f'【能力】{name}\n用工具 {", ".join(names)} 真做一次。'
                           '参数按它的 schema 自己填一个最小可用的值；被拒了就照提示补参数。')

        if mode == 'api':
            return ['life_api_call'], (
                f'【能力】{name}\n用 life_api_call，capability="{action}"，'
                'prompt 写一句最简单的话，看这个端点到底回什么。')

        entry = binding.get('entry') or ''
        ref = binding.get('ref') or ''
        flow = (binding.get('flow') or '').strip()
        if not entry and not flow:
            return None, None
        lines = [f'【能力】{name}']
        if entry:
            lines.append(f'先跑 `"{sys.executable}" "{entry}" --help` 看清用法，'
                         '再挑一条最小可用的命令真跑一次，把输出摘要带回来。')
        elif ref:
            lines.append(f'指向的目录是 {ref}。')
        if flow:
            lines.append('【现成做法】\n' + _clip(flow, 900))
        return ['astrbot_execute_shell'], '\n'.join(lines)

    async def _probe_agent(self, binding, provider):
        """真让模型拿着工具的用一遍——空参调用只能证明"注册上了"，证明不了能干活。"""
        names, instruction = self._agent_plan(binding)
        if not names:
            return {'status': 'broken', 'command': 'agent', 'exit_code': None,
                    'stdout': '', 'stderr': '没有可用的工具通道',
                    'verdict': '这条接法没法用 agent 真跑',
                    'advice': '换成本地插件 / 路径工具包 / API 注入这三种之一'}
        from .agent_tools import WakeAgent
        agent = WakeAgent(self.context, umo=self.umo, sender=self.sender,
                          core=self.core, allow=names)
        try:
            out = await asyncio.wait_for(
                agent.run(instruction, system_prompt=self.AGENT_SYSTEM, max_steps=4),
                timeout=200)
        except asyncio.TimeoutError:
            return {'status': 'broken', 'command': 'agent: ' + ' / '.join(names),
                    'exit_code': None, 'stdout': '', 'stderr': '实测超时（200 秒）',
                    'verdict': '实测跑太久，放弃了',
                    'advice': '这个工具可能卡在等输入或者死循环，手动跑一次看看'}
        except LifeError:
            raise
        except Exception as exc:
            return {'status': 'broken', 'command': 'agent: ' + ' / '.join(names),
                    'exit_code': None, 'stdout': '', 'stderr': repr(exc)[:400],
                    'verdict': '实测没跑起来',
                    'advice': '检查工具通道本身（shell / 工具集）是否可用'}

        trace = out.get('trace') or []
        text = (out.get('text') or '').strip()
        used = []
        for row in trace:
            tool = str(row.get('tool') or '')
            if tool and tool not in used:
                used.append(tool)

        lines = ['【给它的任务】' + _clip(instruction, 600)]
        for index, row in enumerate(trace[-6:], 1):
            args = _clip(json.dumps(row.get('args'), ensure_ascii=False), 320)
            lines.append(f'【第 {index} 步】{row.get("tool")} 参数={args}')
            lines.append('  输出：' + _clip(row.get('output'), 900))
        lines.append('【它自己的收尾报告】' + _clip(text, 600))
        report = '\n'.join(lines)

        outputs = [str(row.get('output') or '') for row in trace]
        failure = ''
        if not trace:
            failure = '模型一步都没动手'
        elif outputs and all(('工具执行失败' in item) or ('超时' in item) for item in outputs):
            failure = '每一步都失败了'
        body = ''
        for item in reversed(outputs):
            if item.strip():
                body = item.strip()
                break

        result = await self._judge(provider, report,
                                   'agent: ' + ' / '.join(used or ['（没调工具）']),
                                   body, failure, rc=None, min_output=1)
        result['strategy'] = 'agent'
        return result

    # ---- API 注入 --------------------------------------------------------
    async def _probe_api(self, binding, provider):
        cfg = self.binder.api_config(binding['action_id']) or {}
        if not cfg:
            return {'status': 'broken', 'command': '', 'exit_code': None, 'stdout': '',
                    'stderr': '找不到 API 配置',
                    'verdict': '这条指向没有对应的 API 配置',
                    'advice': '重新存一次接入方式'}
        if cfg.get('source') == 'astrbot':
            return await self._probe_host_provider(cfg, provider)
        return await self._probe_custom_api(cfg, provider)

    async def _probe_host_provider(self, cfg, provider):
        """AstrBot 里的 provider 每个都有 test()，那是它自己认的"我还活着"。"""
        pid = cfg.get('provider_id') or ''
        manager = getattr(self.context, 'provider_manager', None)
        inst = None
        if manager is not None:
            try:
                inst = await manager.get_provider_by_id(pid)
            except Exception:
                inst = None
        if inst is None:
            return {'status': 'broken', 'command': f'provider:{pid}', 'exit_code': None,
                    'stdout': '', 'stderr': 'AstrBot 里没有这个提供商实例',
                    'verdict': f'{pid} 没加载起来',
                    'advice': '去面板「服务提供商」看看它是不是被禁用了，或者加载时已经报错'}
        info = {}
        try:
            meta = getattr(inst, 'meta', None)
            data = meta() if callable(meta) else None
            info = {'id': getattr(data, 'id', ''), 'model': getattr(data, 'model', ''),
                    'type': getattr(data, 'type', '')}
        except Exception:
            pass
        output, failure = '', ''
        try:
            test = getattr(inst, 'test', None)
            if callable(test):
                await asyncio.wait_for(test(), timeout=90)
                output = f'自检通过（{info.get("type") or "provider"}）'
            else:
                resp = await asyncio.wait_for(
                    inst.text_chat(prompt='ping', contexts=[]), timeout=60)
                output = (getattr(resp, 'completion_text', '') or '').strip() or '有返回'
        except asyncio.TimeoutError:
            failure = '自检超时（90 秒）'
        except Exception as exc:
            failure = repr(exc)[:400]
        report = (
            '【接入方式】API 注入 · AstrBot 已配置的提供商\n'
            f'【提供商】{pid}\n【类型】{info.get("type", "")}\n【模型】{info.get("model", "")}\n'
            f'【自检结果】{_clip(output, 400) or "（无）"}\n'
            f'【异常】{failure or "（无）"}\n\n'
            '这是宿主自己做的一次健康检查（对话/语音/向量各自有各自的检法）。'
        )
        return await self._judge(provider, report, f'provider:{pid}', output, failure,
                                 rc=None, min_output=1)

    async def _probe_custom_api(self, cfg, provider):
        """自己填的 key+url：先问 /models，问不到就真说一句 pong。"""
        import httpx
        base = (cfg.get('base_url') or '').rstrip('/')
        if not base:
            return {'status': 'broken', 'command': '', 'exit_code': None, 'stdout': '',
                    'stderr': '没填地址', 'verdict': '这条 API 没有地址',
                    'advice': '填一个 http(s) 开头的地址，比如 https://api.deepseek.com/v1'}
        key = cfg.get('api_key') or ''
        model = cfg.get('model') or ''
        headers = {'Accept': 'application/json'}
        if key:
            headers['Authorization'] = f'Bearer {key}'

        notes, output, failure, code = [], '', '', None
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.get(f'{base}/models', headers=headers)
            code = resp.status_code
            notes.append(f'GET {base}/models → {code}')
            if code == 200:
                try:
                    data = resp.json()
                except Exception:
                    data = {}
                items = data.get('data') if isinstance(data, dict) else None
                if isinstance(items, list):
                    names = [str(i.get('id') or i.get('name') or '')
                             for i in items if isinstance(i, dict)][:80]
                    notes.append(f'列出 {len(names)} 个模型')
                    output = '\n'.join(n for n in names if n)
                if not output:
                    output = 'models 接口返回 200'
        except Exception as exc:
            notes.append(f'GET /models 失败：{exc!r}'[:200])

        if code != 200 or len(output.strip()) < 4:
            body = {'messages': [{'role': 'user', 'content': '只回一个词：pong'}],
                    'max_tokens': 8}
            if model:
                body['model'] = model
            try:
                async with httpx.AsyncClient(timeout=45) as client:
                    resp = await client.post(f'{base}/chat/completions',
                                             headers={**headers, 'Content-Type': 'application/json'},
                                             json=body)
                code = resp.status_code
                notes.append(f'POST {base}/chat/completions → {code}')
                if code == 200:
                    try:
                        data = resp.json()
                        output = str(data['choices'][0]['message']['content'] or '').strip()
                    except Exception:
                        output = '返回 200，但不是标准 openai 结构'
                else:
                    failure = f'HTTP {code}：{resp.text[:240]}'
            except Exception as exc:
                failure = repr(exc)[:300]

        report = (
            '【接入方式】API 注入 · 自己填的 key+url\n'
            f'【地址】{base}\n【模型】{model or "（没指定）"}\n'
            f'【有 key】{"是" if key else "否"}\n'
            f'【探测过程】{"；".join(notes)}\n'
            f'【拿到的内容】{_clip(output, 600) or "（空）"}\n'
            f'【异常】{failure or "（无）"}\n\n'
            '401/403 是 key 不对或没权限；404 多半是地址少了 /v1；'
            '超时是网络或地址不通。'
        )
        return await self._judge(provider, report, f'POST {base}/chat/completions',
                                 output, failure, rc=None, min_output=1)

    # ---- 本地插件：真调一次 ----------------------------------------------
    async def _probe_plugin(self, binding, provider):
        try:
            chosen = [str(x) for x in json.loads(binding.get('tools') or '[]') if str(x).strip()]
        except (TypeError, ValueError):
            chosen = []
        # live 是 AstrBot 现在真注册了的；用户勾的优先，勾的都不在才退回全量
        live = [item['name'] for item in live_tools(self.context, binding['ref'])]
        picked = [name for name in chosen if name in live] or chosen or live
        if not picked:
            fail = plugin_load_error(self.context, binding['ref'])
            if fail:
                return {'status': 'broken', 'command': f'plugin:{fail["name"]}',
                        'exit_code': None, 'stdout': '', 'stderr': fail['error'],
                        'verdict': f'插件没加载起来：{fail["error"]}',
                        'advice': '先把上面这个加载错误修掉——导入期就报错的话，'
                                  '里面的工具一个都注册不上，修好再检测'}
            return {'status': 'broken', 'command': '（未找到已注册工具）',
                    'exit_code': None, 'stdout': '', 'stderr': '',
                    'verdict': '这个插件目录没有对应的已注册工具',
                    'advice': '确认指向的是插件本体目录（含 main.py 的那层）；'
                              '如果插件没启用，AstrBot 里就没有它的工具'}

        llm_tools = getattr(getattr(self.context, 'provider_manager', None), 'llm_tools', None)
        target = picked[0]
        tool = None
        if llm_tools is not None:
            for attr in ('get_tool', 'get_func'):
                getter = getattr(llm_tools, attr, None)
                if callable(getter):
                    try:
                        tool = getter(target)
                    except Exception:
                        tool = None
                    if tool is not None:
                        break
        if tool is None:
            fail = plugin_load_error(self.context, binding['ref'])
            reason = f'AstrBot 工具集里没有 {target}'
            verdict = f'插件目录里声明了 {target}，但 AstrBot 没注册这个工具'
            advice = '多半是插件没启用，或者插件初始化时报错掉线了。先看 AstrBot 日志里这个插件的加载记录'
            if fail:
                reason += f'；插件本身没加载成功：{fail["error"]}'
                verdict = f'插件加载失败：{fail["error"]}'
                advice = '这是导入期/初始化期的错，工具一个都注册不上。把上面的错误修掉再检测'
            return {'status': 'broken', 'command': f'tool:{target}', 'exit_code': None,
                    'stdout': '', 'stderr': reason, 'verdict': verdict, 'advice': advice}

        output, failure = '', ''
        try:
            from .agent_tools import _AgentCtx, _FakeEvent, call_tool
            from astrbot.core.agent.run_context import ContextWrapper
            from .host import identity
            umo,sender,platform=identity(self.context,self.umo)
            wrapper = ContextWrapper(context=_AgentCtx(
                self.context, _FakeEvent(umo,sender,platform=platform)))
            # 空参数调一次：缺参数说明工具活着，崩了才是真坏
            output = await call_tool(tool, wrapper, {}, timeout=45)
        except asyncio.TimeoutError:
            failure = '调用超时（45 秒）'
        except Exception as exc:
            failure = repr(exc)[:400]

        report = (
            '【接入方式】本地插件（已注册的 AstrBot 工具）\n'
            f'【插件目录】{binding["ref"]}\n'
            f'【探测工具】{target}\n'
            f'【声明里的工具】{", ".join(picked[:12])}\n'
            f'【调用结果】{_clip(output, 700) or "（空）"}\n'
            f'【异常】{failure or "（无）"}\n\n'
            '注意：这次是用空参数调的。缺参数不算坏。'
        )
        return await self._judge(provider, report, target, output, failure)

    @staticmethod
    def _text(result):
        if result is None:
            return ''
        for attr in ('content', 'text', 'message'):
            value = getattr(result, attr, None)
            if isinstance(value, str):
                return value
        return str(result)

    # ---- 路径工具包：三步真用 --------------------------------------------
    async def _probe_toolkit(self, binding, provider):
        entry = binding['entry']
        folder = str(Path(entry).parent) if entry else binding['ref']
        if not Path(folder).is_dir():
            return {'status': 'broken', 'command': folder, 'exit_code': None,
                    'stdout': '', 'stderr': '目录不存在',
                    'verdict': '指向的目录已经不在了',
                    'advice': '重新选一次目录'}
        if not entry or not Path(entry).is_file():
            # 没有入口脚本也算接入：让模型自己进目录里认一个
            entry, why = await self._discover_entry(folder, provider)
            if not entry:
                return {'status': 'broken', 'command': folder, 'exit_code': None,
                        'stdout': '', 'stderr': '没找到可调用的入口',
                        'verdict': why or '这个目录里没有能被直接跑起来的入口',
                        'advice': '指到更具体的子目录试试；要是它本身是库不是工具，就用手写流程写清楚怎么调'}

        # 第一步：拿用法
        help_cmd = _command_for(entry, ['--help'])
        help_out, help_err, help_rc, _ = await self._run(help_cmd, folder, HELP_TIMEOUT)
        usage = (help_out or help_err or '').strip()

        # 第二步：读说明
        manual = _readme(folder)

        # 第三步：让模型编一条最小命令，然后真跑
        asked = (
            f'【入口】{entry}\n'
            f'【解释器】{sys.executable}\n'
            f'【--help 输出】\n{_clip(usage, 1200) or "（没有输出）"}\n\n'
            f'【说明片段】\n{manual or "（没有 README）"}\n'
        )
        args, gen_note = [], ''
        try:
            raw = await self._ask(provider, asked, ARGS_SYSTEM)
            parsed = _json_block(raw)
            if isinstance(parsed, dict) and isinstance(parsed.get('args'), list):
                args = [str(x)[:200] for x in parsed['args']][:8]
            else:
                gen_note = '（模型没给出参数，退回 --help）'
        except LifeError as exc:
            gen_note = f'（编参数失败：{exc.message}）'

        if not args:
            # 连参数都编不出来，就把 --help 的结果当检测现场
            output, failure, command = usage, help_err, ' '.join(help_cmd)
            rc = help_rc
        else:
            run_cmd = _command_for(entry, args)
            output, failure, rc, _ = await self._run(run_cmd, folder, RUN_TIMEOUT)
            command = ' '.join(run_cmd)
            # 空结果可能只是那一下没抓到（限流、引擎抽风）。别一次就判死，再来一次。
            if not failure and rc == 0 and len(output.strip()) < MIN_OUTPUT:
                await asyncio.sleep(2)
                retry_out, retry_err, retry_rc, _ = await self._run(run_cmd, folder, RUN_TIMEOUT)
                if len(retry_out.strip()) > len(output.strip()):
                    output, failure, rc = retry_out, retry_err, retry_rc

        report = (
            '【接入方式】路径工具包（真跑了一次）\n'
            f'【入口】{entry}\n'
            f'【执行命令】{command}\n'
            f'【退出码】{rc}\n'
            f'【耗时】见下\n'
            f'【异常】{failure or "（无）"}\n'
            f'【--help】{_clip(usage, 600) or "（空）"}\n'
            f'【README】{_clip(manual, 600) or "（无）"}\n'
            f'【实际输出】\n{_clip(output, 1600) or "（空）"}\n'
            f'{gen_note}\n'
        )
        return await self._judge(provider, report, command, output, failure, rc)

    # ---- 没有入口时：让模型自己进目录里认一个 -----------------------------
    def _scan_tree(self, folder):
        base = Path(folder)
        lines, pys = [], []
        try:
            entries = sorted(base.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            return lines, pys
        for child in entries[:40]:
            if child.name.startswith(('.', '__')):
                continue
            try:
                if child.is_dir():
                    lines.append(f'[目录] {child.name}/')
                else:
                    lines.append(f'[文件] {child.name} ({child.stat().st_size}B)')
                    if child.suffix.lower() == '.py' and len(pys) < 4:
                        pys.append(child)
            except OSError:
                continue
        return lines, pys

    async def _discover_entry(self, folder, provider):
        """目录里没有 cli.py/main.py 这种一看就懂的入口，就让模型读一眼自己挑。"""
        base = Path(folder).resolve()
        lines, pys = self._scan_tree(base)
        samples = []
        for path in pys:
            try:
                source = path.read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue
            samples.append(f'--- {path.name} ---\n' + _clip(source, 700))
        manual = _readme(base)
        pkg = base / 'package.json'
        if pkg.is_file():
            try:
                scripts = json.loads(pkg.read_text(encoding='utf-8', errors='replace')).get('scripts') or {}
                manual += '\npackage.json scripts：' + json.dumps(scripts, ensure_ascii=False)[:400]
            except (OSError, ValueError):
                pass
        report = (f'【目录】{base}\n【内容】\n' + '\n'.join(lines[:40])
                  + f'\n\n【README】\n{_clip(manual, 800) or "（无）"}'
                  + '\n\n【代码片段】\n' + ('\n'.join(samples) or '（没有对外的 .py）'))
        try:
            raw = await self._ask(provider, report, ENTRY_SYSTEM)
        except LifeError as exc:
            return '', f'让模型认入口失败：{exc.message}'
        parsed = _json_block(raw)
        if not isinstance(parsed, dict):
            return '', '模型没给出可用的入口判断'
        rel = str(parsed.get('entry') or '').strip().strip('"\'')
        why = _clip(parsed.get('why'), 200)
        if not rel:
            return '', why or '模型认为这个目录里没有能直接跑起来的入口'
        candidate = Path(rel)
        candidate = candidate.resolve() if candidate.is_absolute() else (base / rel).resolve()
        try:
            candidate.relative_to(base)
        except ValueError:
            return '', '模型指的入口跑到目录外面了，不敢用'
        if not candidate.is_file():
            return '', f'模型说的入口不存在：{rel}'
        return str(candidate), why

    async def _judge(self, provider, report, command, output, failure, rc=0,
                     min_output=MIN_OUTPUT, action_id=''):
        """现场先定判定，模型只补原因。两边打架时以现场为准。

        min_output 给 API 用 1：API 只分"通"和"不通"，不按字数判空。
        每个诊断都带一条验收标准：光"能跑"不够，得是**这个能力该干的事**。
        """
        action_id = action_id or getattr(self, '_current_action', '')
        if action_id:
            report = report + (
                f'\n【验收标准】这个能力叫「{self._action_name(action_id)}」，它得真能干这件事。'
                '**能跑、输出也正常，但跟这件事根本不是一回事 → 判 broken**，'
                '并在 reason 里说清对不上在哪儿。')
        body = (output or '').strip()
        if failure:
            status = 'broken'
        elif rc not in (0, None):
            status = 'broken'
        elif len(body) < min_output:
            status = 'empty'
        else:
            status = 'ok'

        base_verdict = {
            'ok': f'跑通了，输出 {len(body)} 字',
            'broken': f'执行失败：{_clip(failure or "退出码 " + str(rc), 120)}',
            'empty': f'跑通了但只吐出 {len(body)} 字，不像有内容',
        }[status]
        base_advice = {
            'ok': '',
            'broken': '看上面的异常和 stderr；缺依赖先补依赖，路径不对就重新指一次',
            'empty': '试试换一条参数，或者确认这个工具是不是需要登录/配置才能出内容',
        }[status]

        try:
            verdict = await self._diagnose(provider, report)
        except LifeError:
            verdict = None
        if verdict is None:
            return {'status': status, 'command': command, 'exit_code': rc,
                    'stdout': body[:4000], 'stderr': (failure or '')[:4000],
                    'verdict': base_verdict, 'advice': base_advice}

        # 模型说 ok 但现场是 broken：不采信，但把它的话留着，可能就是"缺参数"
        final = status
        if status == 'broken' and verdict['status'] == 'ok':
            final = 'ok'
            base_advice = verdict['advice'] or '工具已注册可用，只差必填参数'
        elif status == 'empty' and verdict['status'] == 'ok':
            # 字数只是条地板线，模型真读到了东西就认它——比数字准
            final = 'ok'
        # 语义不符：这个能降级。现场再干净也白搭——力气用错了地方。
        verdict_text = verdict['verdict'] or base_verdict
        if verdict.get('matches') is False and final == 'ok':
            final = 'broken'
            verdict_text = '跟这个能力对不上：' + (verdict['verdict'] or '干的是另一件事')
            base_advice = verdict['advice'] or '换一个真能干这件事的工具，或者用「新建工具」让它写一个'
        return {'status': final, 'command': command, 'exit_code': rc,
                'stdout': body[:4000], 'stderr': (failure or '')[:4000],
                'verdict': verdict_text,
                'advice': verdict['advice'] or base_advice}

    @staticmethod
    async def _run(command, cwd, timeout):
        """跑一条命令。超时直接 kill，不跟僵住的进程耗。"""
        started = time.monotonic()
        try:
            proc = await asyncio.create_subprocess_exec(
                *command, cwd=cwd,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                stdin=asyncio.subprocess.DEVNULL)
        except FileNotFoundError:
            return '', f'找不到可执行文件：{command[0]}', -1, 0
        except Exception as exc:
            return '', repr(exc)[:300], -1, 0
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()
            return '', f'执行超时（{timeout} 秒）', -1, int((time.monotonic() - started) * 1000)
        elapsed = int((time.monotonic() - started) * 1000)
        return _decode(out), _decode(err), proc.returncode, elapsed


def playbook_extra(store):
    """把手写流程、工具包入口、API 端点拼进提示词。只给路径和入口，不加评价。"""
    try:
        binder = bindings_mod.Binder(store)
        rows = binder.all()
        apis = binder.api_map() if rows else {}
    except Exception:
        return ''
    if not rows:
        return ''
    lines = []
    for action_id, row in sorted(rows.items()):
        name = row.get('label') or action_id
        if row['mode'] == 'manual' and row.get('flow'):
            lines.append(f"## {name}\n{row['flow'].strip()}")
        elif row['mode'] == 'toolkit' and (row.get('entry') or row.get('ref')):
            lines.append(f"## {name}\n`{row['entry'] or row['ref']}`")
        elif row['mode'] == 'api':
            cfg = apis.get(action_id) or {}
            if cfg.get('source') == 'astrbot':
                where = 'AstrBot 提供商 ' + (cfg.get('provider_id') or '')
            else:
                where = cfg.get('base_url') or ''
            model = cfg.get('model') or ''
            lines.append(f'## {name}\n用 `life_api_call`，capability="{action_id}"。'
                         f'端点：{where}' + (f' · {model}' if model else ''))
    if not lines:
        return ''
    return '# 自己手上的做法\n\n' + '\n\n'.join(lines) + '\n'
