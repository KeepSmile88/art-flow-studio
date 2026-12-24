#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import glob
import os
import re
import shlex
import subprocess
import time
from datetime import datetime
from pathlib import Path
from flow_studio.common.subprocess_env import UTF8_TEXT_KWARGS, utf8_env

def safe_name(text: str, fallback: str='未命名') -> str:
    _v0 = re.sub('[\\\\/:*?"<>|\\x00-\\x1f]+', '_', str(text or ''))
    _v0 = _v0.strip(' .')
    _v0 = _v0[:60].rstrip(' .')
    if re.match('^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\\.|$)', _v0, re.I):
        _v0 = '_' + _v0
    return _v0 or fallback
TEMPLATE_VARS = ('task_id', 'batch', 'product', 'segment', 'copy', 'platform', 'model', 'date', 'time', 'seq', 'prompt_head', 'resolution', 'ext', 'path', 'dir', 'count')
NAMING_PRESETS = {'默认 TaskID': '{task_id}{ext}', '日期-序号': '{date}_{seq:04d}{ext}', '批次-产品-段': '{batch}/{product}_{segment}_{copy}{ext}', 'Prompt 前缀': '{prompt_head}_{seq:03d}{ext}', '平台-模型-日期': '{platform}_{model}_{date}_{seq:03d}{ext}', '批次/日期-序号': '{batch}/{date}_{seq:04d}{ext}'}
LEGACY_TEMPLATES = {'image': '{task_id}_raw{ext}', 'video': '{task_id}{ext}', 'text': '{task_id}_prompts{ext}'}

class OutputDirError(RuntimeError):
    pass

def ensure_dir(path: str | Path) -> Path:
    _v1 = Path(path)
    try:
        _v1.mkdir(parents=True, exist_ok=True)
    except OSError as _v0:
        raise OutputDirError(f'输出目录创建失败：{_v1}（{_v0}）') from _v0
    if not _v1.is_dir():
        raise OutputDirError(f'输出路径不是目录：{_v1}')
    return _v1

def _prompt_head(prompt: str, limit: int=24) -> str:
    _v0 = ''
    for _v1 in (prompt or '').splitlines():
        if _v1.strip():
            _v0 = _v1.strip()
            break
    return safe_name(_v0[:limit], 'prompt')

def template_context(task, seq: int=1, ext: str='', now: float | None=None) -> dict:
    _v0 = datetime.fromtimestamp(now if now is not None else time.time())
    _v1 = getattr(task, 'settings', {}) or {}
    return {'task_id': getattr(task, 'id', ''), 'batch': getattr(task, 'batch_name', ''), 'product': getattr(task, 'product_name', ''), 'segment': getattr(task, 'segment_name', ''), 'copy': getattr(task, 'copy', 1), 'platform': getattr(task, 'platform', ''), 'model': _v1.get('model', ''), 'date': _v0.strftime('%Y-%m-%d'), 'time': _v0.strftime('%H%M%S'), 'seq': seq, 'prompt_head': _prompt_head(getattr(task, 'prompt', '')), 'resolution': _v1.get('download_resolution', 'original'), 'ext': ext}
_VAR_RE = re.compile('\\{(\\w+)(?::([^}]+))?\\}')

def render_template(template: str, context: dict, sanitize: bool=True) -> str:

    def repl(m: re.Match) -> str:
        _v1, _v0 = (m.group(1), m.group(2))
        if _v1 not in context:
            return m.group(0)
        _v3 = context[_v1]
        if _v0:
            try:
                _v2 = format(_v3, _v0)
            except (ValueError, TypeError):
                _v2 = str(_v3)
        else:
            _v2 = str(_v3)
        if sanitize and _v1 != 'ext':
            _v2 = safe_name(_v2, _v1)
        return _v2
    return _VAR_RE.sub(repl, template or '')

def validate_template(template: str) -> list[str]:
    _v1 = []
    for _v0 in _VAR_RE.findall(template or ''):
        if _v0[0] not in TEMPLATE_VARS:
            _v1.append(f'未知变量 {{{_v0[0]}}}')
    _v2 = (template or '').strip()
    if _v2.startswith(('/', '\\')) or re.match('^[A-Za-z]:[\\\\/]', _v2):
        _v1.append('命名模板不能是绝对路径（目录请在输出目录设置）')
    if '..' in Path(_v2.replace('\\', '/')).parts:
        _v1.append('命名模板不能含 .. 越界')
    return _v1

def resolve_output_path(base_dir: str | Path, template: str, context: dict, ext: str) -> Path:
    _v4 = validate_template(template)
    if _v4:
        raise OutputDirError('命名模板不合法：' + '；'.join(_v4))
    _v0 = dict(context)
    _v0.setdefault('ext', ext)
    if '{ext}' not in template and (not template.rstrip().endswith(ext)):
        template = template + '{ext}'
    _v5 = render_template(template, _v0)
    _v3 = [safe_name(_v2, '未命名') if not _v2.endswith(ext) else safe_name(_v2[:-len(ext)], '未命名') + ext for _v2 in _v5.replace('\\', '/').split('/') if _v2.strip()]
    if not _v3:
        _v3 = [safe_name(_v0.get('task_id', 'task'), 'task') + ext]
    _v1 = Path(base_dir).joinpath(*_v3)
    ensure_dir(_v1.parent)
    return unique_path(_v1)

def unique_path(dest: str | Path) -> Path:
    dest = Path(dest)
    if not dest.exists():
        return dest
    for _v1 in range(1, 10000):
        _v0 = dest.with_name(f'{dest.stem}({_v1}){dest.suffix}')
        if not _v0.exists():
            return _v0
    raise OutputDirError(f'重名序号耗尽：{dest}')

def unique_stem(out_dir: str | Path, stem: str) -> str:
    out_dir = Path(out_dir)

    def taken(name: str) -> bool:
        if not out_dir.is_dir():
            return False
        _v0 = glob.escape(name)
        return any((p.is_file() for p in out_dir.glob(_v0 + '.*')))
    if not taken(stem):
        return stem
    for _v1 in range(1, 10000):
        _v0 = f'{stem}({_v1})'
        if not taken(_v0):
            return _v0
    raise OutputDirError(f'重名序号耗尽：{out_dir / stem}')

def preview_name(template: str, ext: str='.png') -> str:

    class _Demo:
        id = 't_abc123def456'
        batch_name = '西非祷告'
        product_name = '成品1'
        segment_name = '段1'
        copy = 1
        platform = 'flow'
        prompt = '侧身闭眼大哭祷告的女子，夕阳逆光'
        settings = {'model': 'Omni 1.2 Flash', 'download_resolution': '2k'}
    _v0 = template_context(_Demo(), seq=7, ext=ext)
    if '{ext}' not in template:
        template = template + '{ext}'
    return render_template(template, _v0)

def render_command(template: str, context: dict) -> str:
    return render_template(template, context, sanitize=False)
_SHELL_OPERATORS = {'|', '||', '&&', ';', '>', '>>', '<', '2>', '2>>'}

def _split_command(template: str) -> list[str]:
    if not (template or '').strip():
        return []
    template = template.lstrip()
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        _v0 = ctypes.c_int(0)
        _v4 = ctypes.windll.shell32
        _v4.CommandLineToArgvW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
        _v4.CommandLineToArgvW.restype = ctypes.POINTER(wintypes.LPWSTR)
        _v3 = ctypes.windll.kernel32
        _v3.LocalFree.argtypes = [ctypes.c_void_p]
        _v3.LocalFree.restype = ctypes.c_void_p
        _v1 = _v4.CommandLineToArgvW(template, ctypes.byref(_v0))
        if not _v1:
            raise ValueError('命令模板分词失败')
        try:
            return [_v1[_v2] for _v2 in range(_v0.value)]
        finally:
            _v3.LocalFree(ctypes.cast(_v1, ctypes.c_void_p))
    return shlex.split(template)

def build_command_argv(template: str, context: dict) -> list[str]:
    try:
        _v3 = _split_command(template or '')
    except ValueError as _v1:
        raise ValueError(f'命令模板分词失败（引号未闭合？）：{_v1}') from _v1
    _v0 = []
    for _v2 in _v3:
        if _v2 in _SHELL_OPERATORS:
            raise ValueError(f'命令含 shell 操作符 {_v2!r}：下载后命令已改为参数列表执行（防注入），不支持管道/重定向/&&；需要时请写成脚本文件再调用，如 python myscript.py {{path}}')
        _v0.append(render_template(_v2, context, sanitize=False))
    if not _v0 or not _v0[0].strip():
        raise ValueError('命令模板为空')
    return _v0

def run_command(template: str, context: dict, log=None, timeout_sec: float=120) -> dict:
    try:
        _v0 = build_command_argv(template, context)
    except ValueError as _v3:
        _v6 = {'ok': False, 'command': render_command(template, context), 'returncode': None, 'output': '', 'error': str(_v3)}
        if log:
            log.error('下载后命令不合法，未执行', str(_v3))
        return _v6
    _v1 = subprocess.list2cmdline(_v0) if os.name == 'nt' else shlex.join(_v0)
    if log:
        log.info('执行下载后命令', _v1)
    _v2 = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    try:
        _v5 = subprocess.run(_v0, shell=False, capture_output=True, env=utf8_env(), timeout=timeout_sec, creationflags=_v2, **UTF8_TEXT_KWARGS)
        _v4 = (_v5.stdout or '') + (_v5.stderr or '')
        _v6 = {'ok': _v5.returncode == 0, 'command': _v1, 'returncode': _v5.returncode, 'output': _v4.strip()[-500:], 'error': ''}
    except subprocess.TimeoutExpired:
        _v6 = {'ok': False, 'command': _v1, 'returncode': None, 'output': '', 'error': f'命令超时（{timeout_sec}s）已终止'}
    except OSError as _v3:
        _v6 = {'ok': False, 'command': _v1, 'returncode': None, 'output': '', 'error': str(_v3)}
    if log:
        if _v6['ok']:
            log.info('下载后命令完成', _v6['output'][:200])
        else:
            log.error('下载后命令失败', _v6['error'] or f"退出码 {_v6['returncode']}: {_v6['output'][:200]}")
    return _v6
