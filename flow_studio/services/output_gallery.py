#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import csv
import io
import logging
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from flow_studio.common.atomic_file import rename_with_retry
_log = logging.getLogger('flow_studio.output_gallery')
IMAGE_EXTS = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.gif', '.tif', '.tiff', '.avif'}
DEFAULT_EXCLUDE_DIRS = ['废弃', '不合格']
_PLATFORMS = ('flow', 'vidu', 'gpt', 'codex', 'arena', 'lmarena', 'muse', 'meta', 'gemini', 'aistudio', 'chatgpt', 'claude')

@dataclass(frozen=True)
class GalleryImage:
    path: str
    root: str
    rel: str
    mtime: float
    size: int
    platform: str = ''

    @property
    def day(self) -> date:
        return datetime.fromtimestamp(self.mtime).date()

    @property
    def name(self) -> str:
        return Path(self.path).name

def parse_exclude_dirs(value) -> list[str]:
    if value is None:
        return list(DEFAULT_EXCLUDE_DIRS)
    if isinstance(value, str):
        _v3 = [_v1.strip() for _v0 in value.replace(';', ',').replace('\n', ',').split(',') for _v1 in [_v0]]
    else:
        _v3 = [str(_v1).strip() for _v1 in value]
    _v4: list[str] = []
    for _v2 in _v3:
        _v2 = _v2.strip('/\\')
        if _v2 and _v2 not in _v4:
            _v4.append(_v2)
    return _v4

def _excluded(rel_parts: tuple[str, ...], rules: list[str]) -> bool:
    _v0 = tuple((d.casefold() for d in rel_parts[:-1]))
    _v2 = '/'.join(_v0)
    for _v3 in rules:
        _v1 = _v3.replace('\\', '/').strip('/').casefold()
        if '/' in _v1:
            if _v2 == _v1 or _v2.startswith(_v1 + '/'):
                return True
        elif _v1 in _v0:
            return True
    return False

def _guess_platform(rel_parts: tuple[str, ...]) -> str:
    _v0 = {'chatgpt': 'gpt', 'lmarena': 'arena', 'meta': 'muse'}
    _v1 = [_v2.lower() for _v2 in rel_parts]
    for plat in _PLATFORMS:
        if any((plat == _v2 or _v2.startswith(plat + '_') or _v2.startswith(plat + '-') for _v2 in _v1)):
            return _v0.get(plat, plat)
    return ''

def _norm_key(path: Path) -> str:
    try:
        _v0 = path.resolve()
    except OSError:
        _v0 = path.absolute()
    return os.path.normcase(str(_v0))

def scan_images(roots, exclude_dirs=None) -> list[GalleryImage]:
    _v26 = parse_exclude_dirs(exclude_dirs)
    _v15: list[GalleryImage] = []
    _v25: list[Path] = []
    _v28: set[str] = set()
    for _v23 in roots or []:
        _v24 = Path(str(_v23)).expanduser()
        if not str(_v24) or not _v24.is_dir():
            continue
        _v18 = _norm_key(_v24)
        if _v18 in _v28:
            continue
        _v28.add(_v18)
        _v25.append(_v24)
    _v17: list[Path] = []
    for _v1 in sorted(_v25, key=lambda p: len(_norm_key(p))):
        _v2 = _norm_key(_v1)
        _v5 = False
        for _v19 in _v17:
            _v20 = _norm_key(_v19)
            if _v2 == _v20 or _v2.startswith(_v20.rstrip('/\\') + os.sep):
                try:
                    _v21 = Path(_v2).relative_to(_v20)
                except ValueError:
                    _v21 = Path()
                if not _excluded(tuple(_v21.parts) + ('_',), _v26):
                    _v5 = True
                break
        if not _v5:
            _v17.append(_v1)
    _v27: set[str] = set()
    _v32: set = set()
    for _v24 in _v17:
        _v18 = str(_v24)
        _v30 = [(_v24, (), frozenset())]
        while _v30:
            _v7, _v22, _v0 = _v30.pop()
            try:
                _v29 = _v7.stat()
            except OSError as _v8:
                _log.debug('扫描跳过不可读目录 %s：%s', _v7, _v8)
                continue
            _v6 = _norm_key(_v7)
            if _v6 in _v0:
                continue
            if _v29.st_ino:
                _v14 = (_v29.st_dev, _v29.st_ino)
                if _v14 in _v32:
                    continue
                _v32.add(_v14)
            else:
                _v14 = ('path', _v6)
                if _v14 in _v32:
                    continue
                _v32.add(_v14)
            _v3 = _v0 | {_v6}
            try:
                _v9 = list(os.scandir(_v7))
            except OSError as _v8:
                _log.debug('扫描跳过不可列目录 %s：%s', _v7, _v8)
                continue
            for _v10 in _v9:
                try:
                    _v16 = _v10.is_dir(follow_symlinks=True)
                except OSError as _v8:
                    _log.debug('扫描跳过条目 %s：%s', _v10.path, _v8)
                    continue
                if _v16:
                    _v4 = _v22 + (_v10.name,)
                    if not _excluded(_v4 + ('_',), _v26):
                        _v30.append((Path(_v10.path), _v4, _v3))
                    continue
                if Path(_v10.name).suffix.lower() not in IMAGE_EXTS:
                    continue
                _v12 = _v22 + (_v10.name,)
                if _excluded(_v12, _v26):
                    continue
                _v13 = Path(_v10.path)
                _v11 = _norm_key(_v13)
                if _v11 in _v27:
                    continue
                try:
                    _v31 = _v13.stat()
                except OSError as _v8:
                    _log.debug('扫描跳过不可读文件 %s：%s', _v13, _v8)
                    continue
                _v27.add(_v11)
                _v15.append(GalleryImage(path=str(_v13), root=_v18, rel='/'.join(_v12), mtime=_v31.st_mtime, size=_v31.st_size, platform=_guess_platform(_v12)))
    _v15.sort(key=lambda im: im.mtime, reverse=True)
    return _v15

def bucket_label(day: date, today: date | None=None) -> str:
    today = today or date.today()
    if day == today:
        return '今天'
    if day == today - timedelta(days=1):
        return '昨天'
    if day >= today - timedelta(days=today.weekday()):
        return '本周'
    if (day.year, day.month) == (today.year, today.month):
        return '本月'
    return '更早'
BUCKET_ORDER = ['今天', '昨天', '本周', '本月', '更早']

def group_images(images, mode: str='folder', today: date | None=None):
    _v0: dict[str, list[GalleryImage]] = {}
    for _v1 in images:
        if mode == 'folder':
            _v3 = _v1.rel.rsplit('/', 1)[0] if '/' in _v1.rel else '（输出根目录）'
        elif mode == 'bucket':
            _v3 = bucket_label(_v1.day, today)
        else:
            _v3 = _v1.day.isoformat()
        _v0.setdefault(_v3, []).append(_v1)
    if mode == 'bucket':
        return [(_v2, _v0[_v2]) for _v2 in BUCKET_ORDER if _v2 in _v0]
    if mode == 'folder':
        return sorted(_v0.items(), key=lambda kv: kv[0])
    return sorted(_v0.items(), reverse=True)

def filter_images(images, keyword: str='', platform: str='', date_from: date | None=None, date_to: date | None=None):
    if date_from and date_to and (date_from > date_to):
        date_from, date_to = (date_to, date_from)
    _v1 = keyword.strip().lower()
    _v2 = []
    for _v0 in images:
        if _v1 and _v1 not in _v0.rel.lower() and (_v1 not in _v0.path.lower()):
            continue
        if platform:
            if platform == 'other':
                if _v0.platform:
                    continue
            elif _v0.platform != platform:
                continue
        if date_from and _v0.day < date_from:
            continue
        if date_to and _v0.day > date_to:
            continue
        _v2.append(_v0)
    return _v2

def stats(images, today: date | None=None) -> dict:
    today = today or date.today()
    return {'today': sum((1 for im in images if im.day == today)), 'month': sum((1 for im in images if (im.day.year, im.day.month) == (today.year, today.month))), 'total': len(images), 'by_platform': {p: sum((1 for im in images if im.platform == p)) for p in ('flow', 'vidu', 'gpt', 'codex', 'arena', 'muse', 'gemini', 'aistudio', 'claude', '')}}

def _csv_safe(value):
    if isinstance(value, str) and value[:1] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + value
    return value

def export_csv(images) -> str:
    _v0 = io.StringIO()
    _v3 = csv.writer(_v0, lineterminator='\n')
    _v3.writerow(['日期', '时间', '平台', '相对路径', '大小KB', '完整路径'])
    for _v1 in images:
        _v2 = datetime.fromtimestamp(_v1.mtime)
        _v3.writerow([_v2.date().isoformat(), _v2.strftime('%H:%M:%S'), _v1.platform or '未知', _csv_safe(_v1.rel), round(_v1.size / 1024, 1), _csv_safe(_v1.path)])
    return _v0.getvalue()
_ILLEGAL_NAME_CHARS = '<>:"/\\|?*'
_RESERVED_NAMES = {'CON', 'PRN', 'AUX', 'NUL'} | {f'COM{i}' for i in range(1, 10)} | {f'LPT{i}' for i in range(1, 10)}

def sanitize_filename(name: str) -> str:
    _v0 = ''.join(('_' if ch in _ILLEGAL_NAME_CHARS or ord(ch) < 32 else ch for ch in str(name)))
    _v0 = _v0.strip().rstrip('. ').strip()
    _v3, _v1, _v2 = _v0.rpartition('.')
    if not _v1:
        _v3, _v2 = (_v0, '')
    if _v3.upper() in _RESERVED_NAMES:
        _v3 += '_'
    _v0 = f'{_v3}.{_v2}' if _v2 else _v3
    return _v0 or '_'

def rename_preview(files, template: str, start: int=1, digits: int=2, day: date | None=None):
    import re
    day = day or date.today()
    _v11 = [Path(_v3) for _v3 in files]
    _v13: list[str] = []
    for _v4, _v10 in enumerate(_v11):
        seq = start + _v4
        _v7 = template
        _v7 = re.sub('\\{seq:0(\\d+)d\\}', lambda m: str(seq).zfill(int(m.group(1))), _v7)
        _v7 = _v7.replace('{seq}', str(seq).zfill(max(digits, 1)))
        _v7 = _v7.replace('{name}', _v10.stem)
        _v7 = _v7.replace('{date}', day.strftime('%Y%m%d'))
        if not _v7.lower().endswith(_v10.suffix.lower()):
            _v7 += _v10.suffix
        _v13.append(sanitize_filename(_v7))
    _v5 = {_v8.name.casefold() for _v8, _v6 in zip(_v11, _v13) if _v6 != _v8.name}
    _v14: set[str] = set()
    for _v8 in _v11:
        if _v8.parent.is_dir():
            _v14.update((x.name.casefold() for x in _v8.parent.iterdir()))
    _v14 -= _v5
    _v12: set[str] = set()
    _v9 = []
    for _v10, _v7 in zip(_v11, _v13):
        _v0, _v2 = (Path(_v7).stem, Path(_v7).suffix)
        _v1, _v6 = (_v7, 1)
        while _v1.casefold() in _v12 or (_v1.casefold() in _v14 and _v1 != _v10.name):
            _v1 = f'{_v0}({_v6}){_v2}'
            _v6 += 1
        _v12.add(_v1.casefold())
        _v9.append((str(_v10), _v1))
    return _v9

def _unique_tmp(path: Path, prefix: str, index: int) -> Path:
    _v1 = path.with_name(f'{prefix}{os.getpid()}_{index}.tmp')
    _v0 = 0
    while _v1.exists():
        _v0 += 1
        _v1 = path.with_name(f'{prefix}{os.getpid()}_{index}_{_v0}.tmp')
    return _v1

def _rollback_renames(entries) -> None:
    _v6: list[tuple[Path, Path, bool]] = []
    for _v3, (_v0, _v5) in enumerate(entries):
        if _v0 == _v5 or not _v0.is_file():
            continue
        _v7 = _unique_tmp(_v0, '.afs_rollback_', _v3)
        try:
            rename_with_retry(_v0, _v7)
            _v6.append((_v7, _v5, False))
        except OSError as _v1:
            _log.error('重命名回滚暂存失败 %s：%s', _v0, _v1)
            _v6.append((_v0, _v5, True))
    for _v7, _v5, _v8 in _v6:
        if _v8:
            _log.error('重命名回滚文件仍被锁定在原位 %s，跳过恢复名探测', _v7)
            continue
        try:
            if _v5.exists():
                raise OSError(f'恢复名被占用：{_v5}')
            rename_with_retry(_v7, _v5)
        except OSError as _v1:
            _log.warning('重命名回滚落位失败 %s -> %s：%s，改可见恢复名', _v7, _v5, _v1)
            for _v4 in range(1, 10000):
                _v2 = _v5.with_name(f'{_v5.stem}.afs_recovered{_v4}{_v5.suffix}')
                if _v2.exists():
                    continue
                try:
                    _v7.rename(_v2)
                    break
                except OSError:
                    continue
            else:
                _log.error('重命名回滚彻底失败，文件保留在 %s', _v7)

def apply_rename(pairs):
    _v1 = []
    for _v5, _v3 in pairs:
        _v6 = Path(_v5)
        if _v6.name == _v3 or not _v6.is_file():
            continue
        _v1.append((_v6, _v6.with_name(sanitize_filename(_v3))))
    _v8: list[tuple[Path, Path, Path]] = []
    _v2: set[int] = set()
    try:
        for _v0, (_v6, _v4) in enumerate(_v1):
            _v9 = _unique_tmp(_v6, '.afs_rename_', _v0)
            rename_with_retry(_v6, _v9)
            _v8.append((_v9, _v6, _v4))
        _v7 = []
        for _v0, (_v9, _v6, _v4) in enumerate(_v8):
            if _v4.exists():
                raise FileExistsError(f'目标文件已存在：{_v4}')
            rename_with_retry(_v9, _v4)
            _v2.add(_v0)
            _v7.append((str(_v4), str(_v6)))
        return _v7
    except OSError:
        _rollback_renames([(_v4 if _v0 in _v2 else _v9, _v6) for _v0, (_v9, _v6, _v4) in enumerate(_v8)])
        raise

def exact_file_exists(path: str | Path) -> bool:
    _v0 = Path(path)
    if not _v0.is_file():
        return False
    try:
        return _v0.name in os.listdir(_v0.parent)
    except OSError:
        return True

def partition_undone_rename(record) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    _v3 = [(str(_v4), str(_v6)) for _v4, _v6 in record or []]
    dir_cache: dict[str, set[str] | None] = {}

    def _exact_in_dir(raw_path: str) -> bool:
        _v1 = Path(raw_path)
        _v2 = os.path.normcase(str(_v1.parent))
        _v0 = dir_cache.get(_v2, False)
        if _v0 is False:
            try:
                _v0 = set(os.listdir(_v1.parent)) if _v1.parent.is_dir() else set()
            except OSError:
                _v0 = None
            dir_cache[_v2] = _v0
        if _v0 is None:
            return _v1.is_file()
        return _v1.name in _v0 and _v1.is_file()
    _v11: set[int] = set()
    for _v2, (_v5, _v7) in enumerate(_v3):
        if _exact_in_dir(_v7) and (not _exact_in_dir(_v5)):
            _v11.add(_v2)
    _v0 = True
    while _v0:
        _v0 = False
        _v9 = {_v3[_v1][1] for _v1 in _v11}
        for _v2, (_v5, _v7) in enumerate(_v3):
            if _v2 in _v11:
                continue
            if _exact_in_dir(_v7) and _v5 in _v9:
                _v11.add(_v2)
                _v0 = True
    _v10 = [_v3[_v1] for _v1 in range(len(_v3)) if _v1 in _v11]
    _v8 = [_v3[_v1] for _v1 in range(len(_v3)) if _v1 not in _v11 and _exact_in_dir(_v3[_v1][0])]
    return (_v10, _v8)

def undo_rename(record) -> int:
    _v5 = [(Path(_v7), Path(_v8)) for _v7, _v8 in record or [] if exact_file_exists(_v7)]
    _v10 = {str(_v7).casefold() for _v7, _v0 in _v5}
    _v5 = [(_v7, _v8) for _v7, _v8 in _v5 if not _v8.exists() or str(_v8).casefold() in _v10]
    _v11 = []
    _v12: set[str] = set()
    for _v4, (_v7, _v8) in enumerate(_v5):
        _v14 = _unique_tmp(_v7, '.afs_undo_', _v4)
        try:
            rename_with_retry(_v7, _v14)
        except OSError as _v2:
            _log.warning('撤销重命名跳过 %s：%s', _v7, _v2)
            _v12.add(str(_v7).casefold())
            continue
        _v11.append((_v14, _v7, _v8))
    _v6: set[int] = set()
    _v3: set[int] = set()
    for _v4, (_v14, _v7, _v8) in enumerate(_v11):
        try:
            if str(_v8).casefold() in _v12 or _v8.exists():
                raise FileExistsError(f'撤销目标位置仍被占用：{_v8}')
            rename_with_retry(_v14, _v8)
            _v6.add(_v4)
        except OSError as _v2:
            _log.warning('撤销重命名落位失败 %s -> %s，回滚原名 %s：%s', _v14, _v8, _v7, _v2)
            _v3.add(_v4)
    _v9 = set(_v3)
    _v1 = True
    while _v1:
        _v1 = False
        _v13 = {str(_v11[_v4][1]).casefold() for _v4 in _v9}
        for _v4 in _v6 - _v9:
            if str(_v11[_v4][2]).casefold() in _v13:
                _v9.add(_v4)
                _v1 = True
    if _v9:
        _rollback_renames([(_v11[_v4][0] if _v4 in _v3 else _v11[_v4][2], _v11[_v4][1]) for _v4 in sorted(_v9)])
    return len(_v6 - _v9)

@dataclass(frozen=True)
class DirStat:
    rel_dir: str
    current: int
    recursive: int
    latest: date | None

def dir_stats(images) -> list[DirStat]:
    _v1: dict[str, int] = {}
    _v7: dict[str, int] = {}
    _v5: dict[str, date] = {}
    for _v4 in images:
        _v8 = _v4.rel.rsplit('/', 1)[0] if '/' in _v4.rel else ''
        _v1[_v8] = _v1.get(_v8, 0) + 1
        _v6 = _v8.split('/') if _v8 else []
        for _v3 in range(len(_v6) + 1):
            _v0 = '/'.join(_v6[:_v3])
            _v7[_v0] = _v7.get(_v0, 0) + 1
            if _v0 not in _v5 or _v4.day > _v5[_v0]:
                _v5[_v0] = _v4.day
    return [DirStat(rel_dir=_v2, current=_v1.get(_v2, 0), recursive=_v7[_v2], latest=_v5.get(_v2)) for _v2 in sorted(_v7)]

def export_dir_stats_csv(rows, summary: dict) -> str:
    _v0 = io.StringIO()
    _v2 = csv.writer(_v0, lineterminator='\n')
    _v2.writerow(['目录', '当前目录合格数', '递归总数', '最近日期'])
    for _v1 in rows:
        _v2.writerow([_csv_safe(_v1.rel_dir or '（输出根目录）'), _v1.current, _v1.recursive, _v1.latest.isoformat() if _v1.latest else ''])
    _v2.writerow(['合计（今日/本月/总计）', summary['today'], summary['month'], summary['total']])
    return _v0.getvalue()
