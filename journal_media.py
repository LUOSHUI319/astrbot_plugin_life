"""手札的配图 / 视频 / 链接。

为什么单独一个模块：
  · 写手札的地方有两个（bot 的 life_write_journal、面板的写信入口），
    校验规则只能有一份，不然一边放行一边拦；
  · 图片和视频要落到页面能读到的目录里，路径得校验，不能让模型随手
    把 `../../某个文件` 塞进来。

落盘位置：data/plugin_data/astrbot_plugin_life/journal/<内容 sha1 前 16 位>.<后缀>
  · 运行期数据放 AstrBot 的插件数据目录，不写进插件目录本身；
  · 页面不直接读文件，走插件接口 api/journal-media/<file>（独立预览也有同名路由）；
  · 按内容哈希命名，同一条手札重复写不会存两份。
"""
from __future__ import annotations

import hashlib
import re
import shutil
import struct
from pathlib import Path

from .domain import LifeError

PLUGIN_DIR = Path(__file__).resolve().parent
# data/plugins/astrbot_plugin_life → data/plugin_data/astrbot_plugin_life
DATA_DIR = PLUGIN_DIR.parent.parent / 'plugin_data' / PLUGIN_DIR.name
MEDIA_DIR = DATA_DIR / 'journal'
LEGACY_DIR = PLUGIN_DIR / 'pages' / 'manage' / 'media' / 'journal'
SRC_PREFIX = 'media/journal/'

IMAGE_EXT = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.avif'}
VIDEO_EXT = {'.mp4', '.webm', '.mov', '.m4v'}

MAX_IMAGE = 12 * 1024 * 1024
MAX_VIDEO = 45 * 1024 * 1024
MAX_ITEMS = 6
MAX_CAPTION = 200
MAX_URL = 1000

STORED_SRC = re.compile(r'^media/journal/[0-9a-f]{16}\.(?:png|jpg|jpeg|webp|gif|avif|mp4|webm|mov|m4v)$')
# 正文里的位置标记：{{1}} 或 {{1,2}}。写它＝把第几个附件放到这个位置。
MARK_RE = re.compile(r'\{\{\s*([0-9]+(?:\s*[,，]\s*[0-9]+)*)\s*\}\}')
# 文件名的形状（也用作对外服务的白名单）
FILE_RE = re.compile(r'[0-9a-f]{16}\.(?:png|jpg|jpeg|webp|gif|avif|mp4|webm|mov|m4v)')


def media_dir() -> Path:
    """附件目录。第一次用到时把旧位置（插件目录里）的文件搬过来。"""
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        if LEGACY_DIR.is_dir():
            for old in LEGACY_DIR.iterdir():
                if old.is_file() and FILE_RE.fullmatch(old.name):
                    target = MEDIA_DIR / old.name
                    if not target.exists():
                        shutil.move(str(old), str(target))
            try:
                LEGACY_DIR.rmdir()
            except OSError:
                pass
    except OSError:
        pass
    return MEDIA_DIR


def file_of(src) -> Path | None:
    """src（media/journal/<name>）→ 磁盘路径。名字不合规或不存在就给 None。"""
    name = str(src or '').rsplit('/', 1)[-1]
    if not FILE_RE.fullmatch(name):
        return None
    candidate = media_dir() / name
    return candidate if candidate.is_file() else None


def marker_indexes(raw):
    """'1, 2' → [0, 1]（从 0 数）。看不懂就给空表。"""
    out = []
    for piece in re.split(r'[,，]', str(raw or '')):
        piece = piece.strip()
        if not piece.isdigit():
            continue
        value = int(piece) - 1
        if value >= 0 and value not in out:
            out.append(value)
    return out


def sniff(head: bytes) -> str:
    """按文件头认类型。只认图片和视频，其它一律不收。"""
    if head.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image'
    if head.startswith(b'\xff\xd8\xff'):
        return 'image'
    if head[:4] in (b'GIF87a', b'GIF89a'):
        return 'image'
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'image'
    if head[4:8] == b'ftyp':
        brand = head[8:12]
        if brand in (b'avif', b'avis'):
            return 'image'
        return 'video'
    if head[:4] == b'\x1a\x45\xdf\xa3':
        return 'video'
    return ''


def _caption(value) -> str:
    text = ' '.join(str(value or '').split())
    return text[:MAX_CAPTION]


def _size(path: Path):
    """图片的宽高。拿不到就返回 (0, 0)——页面会当正方形兜底。"""
    try:
        with open(path, 'rb') as fh:
            head = fh.read(32)
            if head.startswith(b'\x89PNG'):
                return struct.unpack('>II', head[16:24])
            if head[:3] == b'GIF':
                return struct.unpack('<HH', head[6:10])
            if head[:2] == b'\xff\xd8':
                fh.seek(2)
                while True:
                    byte = fh.read(1)
                    if not byte:
                        break
                    if byte != b'\xff':
                        continue
                    marker = fh.read(1)
                    while marker == b'\xff':
                        marker = fh.read(1)
                    if not marker:
                        break
                    code = marker[0]
                    if code in (0xD8, 0x01) or 0xD0 <= code <= 0xD7:
                        continue
                    seg = fh.read(2)
                    if len(seg) < 2:
                        break
                    length = struct.unpack('>H', seg)[0]
                    if 0xC0 <= code <= 0xCF and code not in (0xC4, 0xC8, 0xCC):
                        data = fh.read(5)
                        if len(data) == 5:
                            h, w = struct.unpack('>HH', data[1:5])
                            return w, h
                        break
                    fh.seek(max(length - 2, 0), 1)
            if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
                fmt = head[12:16]
                if fmt == b'VP8X' and len(head) >= 30:
                    return 1 + int.from_bytes(head[24:27], 'little'), 1 + int.from_bytes(head[27:30], 'little')
                if fmt == b'VP8 ' and len(head) >= 30 and head[23:26] == b'\x9d\x01\x2a':
                    return struct.unpack('<HH', head[26:30])
                if fmt == b'VP8L' and len(head) >= 25 and head[20] == 0x2f:
                    bits = int.from_bytes(head[21:25], 'little')
                    return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    except (OSError, struct.error, IndexError):
        pass
    return 0, 0


def _store_file(path: Path) -> dict:
    """把一个本地文件收进 media/journal/。返回 {type, src}。"""
    if not path.is_file():
        raise LifeError('MEDIA_NOT_FOUND', f'找不到这个文件：{path}')
    size = path.stat().st_size
    if size <= 0:
        raise LifeError('MEDIA_EMPTY', f'这个文件是空的：{path.name}')
    with open(path, 'rb') as fh:
        head = fh.read(16)
    kind = sniff(head)
    if kind not in ('image', 'video'):
        raise LifeError('MEDIA_TYPE', f'这个文件不是图片也不是视频：{path.name}')
    limit = MAX_IMAGE if kind == 'image' else MAX_VIDEO
    if size > limit:
        raise LifeError('MEDIA_TOO_LARGE',
                        f'{path.name} 太大了（{"图片" if kind == "image" else "视频"}最多 {limit // 1024 // 1024}MB）')
    ext = path.suffix.lower()
    allowed = IMAGE_EXT if kind == 'image' else VIDEO_EXT
    if ext not in allowed:
        ext = '.png' if kind == 'image' else '.mp4'
    digest = hashlib.sha1()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            digest.update(chunk)
    name = digest.hexdigest()[:16] + ext
    target = media_dir() / name
    if not target.exists():
        shutil.copyfile(path, target)
    row = {'type': kind, 'src': SRC_PREFIX + name}
    if kind == 'image':
        w, h = _size(target)
        if w and h:
            row['w'], row['h'] = int(w), int(h)
    return row


def _link(url: str, title: str = '') -> dict:
    url = str(url or '').strip()
    if not re.match(r'^https?://[^\s]+$', url) or len(url) > MAX_URL:
        raise LifeError('MEDIA_URL', '链接要以 http:// 或 https:// 开头')
    item = {'type': 'link', 'url': url}
    label = _caption(title)
    if label:
        item['title'] = label
    return item


def normalise(raw):
    """把模型给的东西整理成手札能存的样子。

    接受：字符串（本地路径或网址）、dict、它们的列表。
    返回 (items, notes)：notes 是给人看的一句话说明，比如哪条没收。
    收不下就抛 LifeError，由调用方决定怎么回话。
    """
    if raw in (None, '', []):
        return [], []
    if isinstance(raw, (str, dict)):
        raw = [raw]
    if not isinstance(raw, list):
        raise LifeError('INVALID_MEDIA', '附件要是列表')
    items, notes, seen = [], [], set()
    for entry in raw:
        if len(items) >= MAX_ITEMS:
            notes.append(f'附件最多 {MAX_ITEMS} 个，多的没收')
            break
        if isinstance(entry, str):
            text = entry.strip()
            if not text:
                continue
            if re.match(r'^https?://', text):
                entry = {'type': 'link', 'url': text}
            else:
                entry = {'type': '', 'path': text}
        if not isinstance(entry, dict):
            notes.append('有一条附件看不懂，跳过')
            continue
        kind = str(entry.get('type') or '').strip().lower()
        caption = _caption(entry.get('caption') or entry.get('title'))
        url = str(entry.get('url') or '').strip()
        path = str(entry.get('path') or entry.get('src') or entry.get('file') or '').strip()
        try:
            if kind == 'link' or (not kind and url):
                item = _link(url)
                if caption:
                    item['caption'] = caption
            else:
                if not path:
                    notes.append('有一条附件既没有路径也没有网址，跳过')
                    continue
                if re.match(r'^https?://', path):
                    item = _link(path)
                    if caption:
                        item['caption'] = caption
                elif path.startswith(SRC_PREFIX):
                    # 已经是收进来的文件，核对一下还在不在
                    candidate = file_of(path)
                    if candidate is None:
                        notes.append('有一条旧的附件已经不在了，跳过')
                        continue
                    kind2 = 'image' if candidate.suffix.lower() in IMAGE_EXT else 'video'
                    item = {'type': kind2, 'src': path}
                    if kind2 == 'image':
                        w, h = _size(candidate)
                        if w and h:
                            item['w'], item['h'] = int(w), int(h)
                else:
                    item = _store_file(Path(path).expanduser())
                if caption:
                    item['caption'] = caption
        except LifeError as exc:
            notes.append(f'{exc.message}')
            continue
        except (ValueError, OSError) as exc:
            notes.append(f'附件收不进来：{type(exc).__name__}')
            continue
        key = item.get('src') or item.get('url')
        if key in seen:
            continue
        seen.add(key)
        items.append(item)
    return items, notes


def check_stored(value):
    """校验已经存下来的附件列表（写库前用）。空就返回 []。"""
    if value in (None, '', []):
        return []
    if not isinstance(value, list) or len(value) > MAX_ITEMS:
        raise LifeError('INVALID_MEDIA', f'附件最多 {MAX_ITEMS} 个')
    clean = []
    for item in value:
        if not isinstance(item, dict):
            raise LifeError('INVALID_MEDIA', '附件格式不对')
        kind = item.get('type')
        caption = _caption(item.get('caption'))
        if kind in ('image', 'video'):
            src = str(item.get('src') or '')
            if not STORED_SRC.match(src):
                raise LifeError('INVALID_MEDIA', '附件路径不在插件目录里，不收')
            row = {'type': kind, 'src': src}
            if caption:
                row['caption'] = caption
            w, h = item.get('w'), item.get('h')
            if type(w) is int and type(h) is int and 0 < w <= 20000 and 0 < h <= 20000:
                row['w'], row['h'] = w, h
        elif kind == 'link':
            row = _link(str(item.get('url') or ''), str(item.get('title') or ''))
            if caption:
                row['caption'] = caption
        else:
            raise LifeError('INVALID_MEDIA', '附件只能是图片、视频或链接')
        clean.append(row)
    return clean


def describe(items) -> str:
    """给工具回话用的短描述。"""
    names = {'image': '图', 'video': '视频', 'link': '链接'}
    return '、'.join(f"{names.get(x.get('type'), '附件')}{i + 1}" for i, x in enumerate(items))


def review(text, count):
    """正文里的位置标记跟附件对不对得上。

    返回一句话（没问题也要说：明确告诉她图会落在哪儿），
    这样她自己知道写对了没有，不用猜。
    """
    text = str(text or '')
    hits = list(MARK_RE.finditer(text))
    if not hits:
        return ''
    used, invalid, lines = set(), [], []
    for hit in hits:
        idxs = [i for i in marker_indexes(hit.group(1))]
        ok = [i for i in idxs if i < count and i not in used]
        bad = [i for i in idxs if i >= count]
        if bad:
            invalid.append(hit.group(0))
        if not ok:
            continue
        before = text[:hit.start()]
        after = text[hit.end():]
        line_before = before[before.rfind('\n') + 1:]
        nl = after.find('\n')
        line_after = after if nl < 0 else after[:nl]
        alone = not line_before.strip() and not line_after.strip()
        numbers = '、'.join(f'第 {i + 1} 张' for i in ok)
        lines.append(f'{numbers}{"单独一行（整段大图" + ("，并排" if len(ok) > 1 else "") + "）" if alone else "跟在句子边上（图贴在一侧，文字绕着它）"}')
        used.update(ok)
    rest = [i for i in range(count) if i not in used]
    parts = []
    if lines:
        parts.append('正文里的图：' + '；'.join(lines))
    if invalid:
        parts.append('；'.join(dict.fromkeys(invalid)) + ' 对不上（一共 ' + str(count) + ' 个附件），这个标记被忽略了，不会显示在正文里')
    if rest:
        parts.append('没写标记的：' + '、'.join(f'第 {i + 1} 张' for i in rest) + '，排在正文最后')
    return '（排版：' + '。'.join(parts) + '）' if parts else ''
