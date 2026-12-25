"""独处时能不能碰某个路径。

三条rules（2026-12-25 望山定的）：
  · 默认不动 C 盘的文件；
  · 黑名单里的路径一律不许碰；
  · 白名单里的可以直接用；
  · 两个名单都不在的，交给模型自己判断（不拦，只在她手上附一句提示）。

规则存在 core.runtime 里（fs_block_c / fs_allow / fs_deny / fs_rules），
面板「独处引导」那张表里填，也存在 metadata 的 runtime_overrides 里。
"""
from __future__ import annotations

import re
from pathlib import Path

DRIVE_RE = re.compile(r'[A-Za-z]:[\\/]')
# 命令行/代码里混着路径，只把像绝对路径的那一段挑出来
PATH_RE = re.compile(r'[A-Za-z]:[\\/][^\s"\'<>|;,)]*')


def _norm(value: str) -> str:
    text = str(value or '').strip().strip('"').strip("'")
    if not text:
        return ''
    text = text.replace('\\', '/')
    while '//' in text:
        text = text.replace('//', '/')
    if len(text) > 1 and text.endswith('/'):
        text = text.rstrip('/')
    return text.lower()


def parse_list(text) -> list[str]:
    """名单是管理员手写的文本：换行、逗号、分号、顿号都当分隔符。"""
    out = []
    for piece in re.split(r'[\r\n,，;；、]+', str(text or '')):
        item = _norm(piece)
        if item and item not in out:
            out.append(item)
    return out


def settings(core) -> dict:
    runtime = getattr(core, 'runtime', None) or {}
    return {
        'block_c': runtime.get('fs_block_c', True) is not False,
        'allow': parse_list(runtime.get('fs_allow')),
        'deny': parse_list(runtime.get('fs_deny')),
        'rules': str(runtime.get('fs_rules') or '').strip(),
    }


def _hit(path: str, entries) -> bool:
    for entry in entries:
        if path == entry or path.startswith(entry + '/'):
            return True
    return False


def classify(core, path) -> str:
    """deny / allow / unlisted 三种。路径不像路径就给 unlisted。"""
    target = _norm(path)
    if not target:
        return 'unlisted'
    cfg = settings(core)
    if _hit(target, cfg['deny']):
        return 'deny'
    if _hit(target, cfg['allow']):
        return 'allow'
    if cfg['block_c'] and target.startswith('c:'):
        return 'deny'
    return 'unlisted'


def paths_in(value, depth=0) -> list[str]:
    """从工具参数里把路径挑出来。命令、代码这种长文本也一起扫。"""
    found = []
    if depth > 4 or value is None:
        return found
    if isinstance(value, dict):
        for item in value.values():
            found.extend(paths_in(item, depth + 1))
        return found
    if isinstance(value, (list, tuple)):
        for item in value:
            found.extend(paths_in(item, depth + 1))
        return found
    text = str(value)
    if DRIVE_RE.search(text):
        found.extend(PATH_RE.findall(text))
    return found


def check_params(core, params):
    """返回 (被拒的路径, 不在名单里的路径)。"""
    blocked, unlisted, seen = [], [], set()
    for raw in paths_in(params):
        key = _norm(raw)
        if not key or key in seen:
            continue
        seen.add(key)
        verdict = classify(core, raw)
        if verdict == 'deny':
            blocked.append(raw)
        elif verdict == 'unlisted':
            unlisted.append(raw)
    return blocked, unlisted


def blocked_message(blocked) -> str:
    return ('这个路径不能碰：' + '、'.join(blocked[:3]) +
            '。C 盘默认不动，黑名单里的更不行；没有别的办法就换个做法，或者先放下。')


def unlisted_note(unlisted) -> str:
    return ('\n（路径提示：' + '、'.join(unlisted[:3]) +
            ' 不在白名单也不在黑名单里。要不要用它，你自己判断；拿不准就先别动。）')


def rule_block(core) -> str:
    """写进独处 system prompt 的那一段。"""
    cfg = settings(core)
    lines = ['【文件与路径】']
    if cfg['block_c']:
        lines.append('默认不动 C 盘的文件——除非白名单里明确写了那个位置。')
    if cfg['allow']:
        lines.append('白名单（可以直接用）：' + '；'.join(cfg['allow']))
    else:
        lines.append('白名单：还没设。')
    if cfg['deny']:
        lines.append('黑名单（一律不许碰）：' + '；'.join(cfg['deny']))
    else:
        lines.append('黑名单：还没设。')
    lines.append('不在两个名单里的路径，由你自己判断能不能碰；拿不准就先别动。')
    if cfg['rules']:
        lines.append('管理员补充的规则：' + cfg['rules'])
    return '\n'.join(lines)
