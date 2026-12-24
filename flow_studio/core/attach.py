#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import json
import logging
import os
import shutil
import socket
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlparse
_log = logging.getLogger('flow_studio.attach')
SOURCE_MANAGED = 'managed'
SOURCE_ATTACHED = 'attached'
SOURCES = (SOURCE_MANAGED, SOURCE_ATTACHED)
SOURCE_LABELS = {SOURCE_MANAGED: '自养账号', SOURCE_ATTACHED: '复用浏览器'}
CAPABILITIES = {SOURCE_MANAGED: {'fingerprint': True, 'proxy': True, 'hide': True, 'auto_login': True, 'close_browser': True, 'limits': []}, SOURCE_ATTACHED: {'fingerprint': False, 'proxy': False, 'hide': False, 'auto_login': False, 'close_browser': False, 'limits': ['指纹跟随已有浏览器（不能改启动参数/注入档案）', '代理跟随已有浏览器（咱们的代理配置不生效）', '显隐只能窗口置前，不能移出屏幕隐藏', '自动登录受限：登录态复用已有会话，掉线转手动登录', '关闭=只断开连接，不关用户浏览器/原有标签']}}
DEFAULT_SCAN_PORTS = (9222, 9223, 9224, 9225, 9226, 9227, 9228, 9229, 9333, 9515)

def normalize_source(value) -> str:
    return SOURCE_ATTACHED if str(value or '').strip().lower() == SOURCE_ATTACHED else SOURCE_MANAGED

def capabilities_for(source) -> dict:
    return CAPABILITIES[normalize_source(source)]

def source_label(source) -> str:
    return SOURCE_LABELS[normalize_source(source)]

def valid_port(port) -> bool:
    try:
        return 1 <= int(port) <= 65535
    except (TypeError, ValueError):
        return False
MAX_SCAN_PORTS = 64

def parse_scan_ports(text) -> tuple[int, ...]:
    if not text:
        return DEFAULT_SCAN_PORTS
    if isinstance(text, (list, tuple)):
        _v4 = [int(_v2) for _v2 in text if valid_port(_v2)]
        return tuple(dict.fromkeys(_v4))[:MAX_SCAN_PORTS] or DEFAULT_SCAN_PORTS
    _v4: list[int] = []
    for _v3 in str(text).replace(';', ',').split(','):
        _v3 = _v3.strip()
        if not _v3:
            continue
        if '-' in _v3:
            _v1, _, _v0 = _v3.partition('-')
            if valid_port(_v1) and valid_port(_v0) and (int(_v1) <= int(_v0)):
                _v4.extend(range(int(_v1), int(_v0) + 1))
        elif valid_port(_v3):
            _v4.append(int(_v3))
        if len(_v4) >= MAX_SCAN_PORTS:
            break
    return tuple(dict.fromkeys(_v4))[:MAX_SCAN_PORTS] or DEFAULT_SCAN_PORTS

def is_loopback_host(host) -> bool:
    return str(host or '').strip().lower() in ('127.0.0.1', 'localhost', '::1', '[::1]')

def safe_url_for_log(url: str) -> str:
    try:
        _v0 = urlparse(url or '')
    except ValueError:
        return ''
    if not _v0.netloc:
        return (url or '').split('?')[0].split('#')[0]
    return f'{_v0.scheme}://{_v0.netloc}{_v0.path}'

def host_matches(url: str, hosts) -> bool:
    try:
        host = (urlparse(url or '').hostname or '').lower()
    except ValueError:
        return False
    if not host:
        return False
    return any((host == h.lower() or host.endswith('.' + h.lower()) for h in hosts or []))

def detect_platform_for_url(url: str, metas) -> str | None:
    for _v0 in metas:
        if host_matches(url, getattr(_v0, 'hosts', [])):
            return _v0.id
    return None

def pick_bound_page(urls, hosts, preferred_url: str='') -> int | None:
    urls = list(urls or [])
    if preferred_url and preferred_url in urls:
        return urls.index(preferred_url)
    for _v0, _v1 in enumerate(urls):
        if host_matches(_v1, hosts):
            return _v0
    return None

def chrome_candidates(platform_name: str | None=None, env=None) -> list[str]:
    platform_name = platform_name or sys.platform
    env = env if env is not None else os.environ
    if platform_name.startswith('win'):
        _v1 = [env.get('ProgramFiles', 'C:\\Program Files'), env.get('ProgramFiles(x86)', 'C:\\Program Files (x86)'), env.get('LOCALAPPDATA', '')]
        return [str(Path(_v0) / 'Google' / 'Chrome' / 'Application' / 'chrome.exe') for _v0 in _v1 if _v0]
    if platform_name == 'darwin':
        return ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome']
    return ['/usr/bin/google-chrome', '/usr/bin/google-chrome-stable', '/usr/bin/chromium', '/usr/bin/chromium-browser']

def find_chrome_executable(configured: str='', platform_name: str | None=None, env=None, exists=None, which=None) -> str:
    exists = exists or (lambda p: Path(p).exists())
    which = which or shutil.which
    if configured and exists(configured):
        return configured
    for _v0 in chrome_candidates(platform_name, env):
        if exists(_v0):
            return _v0
    for _v2 in ('chrome', 'google-chrome', 'google-chrome-stable', 'chromium'):
        _v1 = which(_v2)
        if _v1:
            return _v1
    return ''

def chrome_launch_command(exe: str, port: int, user_data_dir: str | Path, url: str='') -> list[str]:
    if not valid_port(port):
        raise ValueError(f'CDP 端口不合法：{port}')
    _v0 = [exe, f'--remote-debugging-port={int(port)}', '--remote-debugging-address=127.0.0.1', f'--user-data-dir={user_data_dir}', '--no-first-run', '--no-default-browser-check']
    if url:
        _v0.append(url)
    return _v0

def launch_script_text(cmd: list[str], platform_name: str | None=None) -> str:
    platform_name = platform_name or sys.platform
    _v0 = ' '.join((f'"{c}"' if ' ' in c or '\\' in c else c for c in cmd))
    if platform_name.startswith('win'):
        return f'@echo off\r\nrem flow_studio：带 CDP 调试端口启动 Chrome（端口仅本机）\r\nstart "" {_v0}\r\n'
    return f'#!/bin/sh\n# flow_studio：带 CDP 调试端口启动 Chrome（端口仅本机）\nexec {_v0} &\n'

def port_in_use(port: int, host: str='127.0.0.1', timeout: float=0.3) -> bool:
    if not valid_port(port):
        return False
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False

def probe_cdp(port: int, host: str='127.0.0.1', timeout: float=1.0, opener=None) -> dict | None:
    if not valid_port(port):
        return None
    _v5 = f'http://{host}:{int(port)}/json/version'
    try:
        if opener is not None:
            _v2 = opener(_v5, timeout)
        else:
            _v3 = urllib.request.Request(_v5)
            _v1 = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with _v1.open(_v3, timeout=timeout) as _v4:
                _v2 = _v4.read()
        _v0 = json.loads(_v2.decode('utf-8', 'replace') if isinstance(_v2, (bytes, bytearray)) else _v2)
    except Exception:
        _log.debug('可预期异常回退默认值（probe_cdp）', exc_info=True)
        return None
    if not isinstance(_v0, dict) or 'Browser' not in _v0:
        return None
    return {'port': int(port), 'browser': str(_v0.get('Browser', '')), 'protocol': str(_v0.get('Protocol-Version', '')), 'ws_url': str(_v0.get('webSocketDebuggerUrl', ''))}

def scan_cdp_ports(ports=None, host: str='127.0.0.1', probe=None) -> list[dict]:
    probe = probe or (lambda p: probe_cdp(p, host=host))
    _v0 = []
    for _v2 in ports or DEFAULT_SCAN_PORTS:
        _v1 = probe(_v2)
        if _v1:
            _v0.append(_v1)
    return _v0
CDP_SECURITY_NOTE = '安全提示：CDP 调试端口只绑本机 127.0.0.1，局域网连不进来；但本机其他程序也能连这个端口并操作该浏览器（等同登录态），只在可信电脑上开启，用完可关掉该浏览器。'

def chrome_user_data_dirs(platform_name: str | None=None, env=None, home=None) -> list[Path]:
    platform_name = platform_name or sys.platform
    env = env if env is not None else os.environ
    home = Path(home) if home else Path.home()
    if platform_name.startswith('win'):
        _v1 = env.get('LOCALAPPDATA', '')
        _v0 = Path(_v1) if _v1 else home / 'AppData' / 'Local'
        return [_v0 / 'Google' / 'Chrome' / 'User Data', _v0 / 'Google' / 'Chrome Beta' / 'User Data', _v0 / 'Chromium' / 'User Data']
    if platform_name == 'darwin':
        return [home / 'Library' / 'Application Support' / 'Google' / 'Chrome', home / 'Library' / 'Application Support' / 'Chromium']
    return [home / '.config' / 'google-chrome', home / '.config' / 'chromium', home / '.config' / 'google-chrome-beta']

def parse_local_state_profiles(local_state: dict, user_data_dir: str | Path='') -> list[dict]:
    _v2 = ((local_state or {}).get('profile') or {}).get('info_cache') or {}
    _v4 = []
    for _v0, _v1 in _v2.items():
        _v1 = _v1 or {}
        _v3 = str(_v1.get('name') or _v0).strip() or _v0
        _v4.append({'dir': str(_v0), 'name': _v3, 'email': str(_v1.get('user_name') or ''), 'avatar_icon': str(_v1.get('avatar_icon') or ''), 'is_default': str(_v0) == 'Default', 'path': str(Path(user_data_dir) / str(_v0)) if user_data_dir else str(_v0)})

    def sort_key(p):
        _v0 = __import__('re').search('(\\d+)$', p['dir'])
        return (0 if p['is_default'] else 1, int(_v0.group(1)) if _v0 else 0, p['dir'])
    return sorted(_v4, key=sort_key)

def list_chrome_profiles(user_data_dir: str | Path | None=None, platform_name: str | None=None, env=None, home=None) -> list[dict]:
    _v1 = [Path(user_data_dir)] if user_data_dir else chrome_user_data_dirs(platform_name, env, home)
    for _v0 in _v1:
        _v5 = _v0 / 'Local State'
        try:
            _v2 = json.loads(_v5.read_text(encoding='utf-8', errors='replace'))
        except (OSError, ValueError):
            continue
        _v4 = parse_local_state_profiles(_v2, _v0)
        for _v3 in _v4:
            _v3['user_data_dir'] = str(_v0)
        if _v4:
            return _v4
    return []

def chrome_profile_launch_command(exe: str, port: int, user_data_dir: str | Path, profile_dir: str, url: str='') -> list[str]:
    _v0 = _safe_profile_subdir_name(profile_dir)
    _v1 = chrome_launch_command(exe, port, user_data_dir, url)
    _v1.insert(-1 if url else len(_v1), f'--profile-directory={_v0}')
    return _v1

def chrome_normal_profile_command(exe: str, user_data_dir: str | Path, profile_dir: str, url: str='') -> list[str]:
    _v0 = _safe_profile_subdir_name(profile_dir)
    _v1 = [exe, f'--user-data-dir={user_data_dir}', f'--profile-directory={_v0}', '--no-first-run', '--no-default-browser-check']
    if url:
        _v1.append(url)
    return _v1

def append_fs_account_param(url: str, account_key: str, bind_token: str='') -> str:
    _v5 = str(url or '').strip()
    _v1 = str(account_key or '').strip()
    _v6 = str(bind_token or '').strip()
    if not _v5 or not _v1:
        return _v5
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
    _v4 = urlsplit(_v5)
    if _v4.scheme not in ('http', 'https') or not _v4.netloc:
        return _v5
    _v3 = [(_v0, _v7) for _v0, _v7 in parse_qsl(_v4.query, keep_blank_values=True) if _v0 not in ('fs_account', 'fs_bind')]
    _v3.append(('fs_account', _v1))
    if _v6:
        _v3.append(('fs_bind', _v6))
    _v2 = _v4.path or '/'
    return urlunsplit((_v4.scheme, _v4.netloc, _v2, urlencode(_v3), _v4.fragment))

def is_default_chrome_user_data_dir(user_data_dir: str | Path, platform_name: str | None=None, env=None, home=None) -> bool:
    _v2 = str(user_data_dir or '').strip()
    if not _v2:
        return True
    try:
        _v4 = Path(_v2).expanduser().resolve()
    except OSError:
        _v4 = Path(_v2)
    _v5 = os.path.normcase(str(_v4)).rstrip('\\/')
    for _v0 in chrome_user_data_dirs(platform_name, env, home):
        try:
            _v3 = Path(_v0).expanduser().resolve()
        except OSError:
            _v3 = Path(_v0)
        _v1 = os.path.normcase(str(_v3)).rstrip('\\/')
        if _v5 == _v1:
            return True
    return False

def next_free_cdp_port(start_port: int=9222, reserved: set[int] | None=None, host: str='127.0.0.1', max_tries: int=64) -> int:
    _v0 = int(start_port) if valid_port(start_port) else 9222
    _v4 = {int(_v3) for _v3 in reserved or set() if valid_port(_v3)}
    for _v2 in range(max(1, int(max_tries))):
        _v1 = _v0 + _v2
        if _v1 > 65535:
            break
        if _v1 in _v4:
            continue
        if not port_in_use(_v1, host=host):
            return _v1
    return _v0

def _safe_profile_subdir_name(profile_dir: str) -> str:
    _v0 = str(profile_dir or 'Default').strip() or 'Default'
    if _v0 in ('.', '..') or '/' in _v0 or '\\' in _v0 or (':' in _v0):
        raise ValueError(f'非法的 Chrome 配置档目录名：{profile_dir}')
    return _v0

def profile_in_use(user_data_dir: str | Path) -> bool:
    _v0 = Path(user_data_dir)
    return (_v0 / 'SingletonLock').exists() or (_v0 / 'SingletonCookie').exists()

def reuse_guidance(running: bool) -> str:
    _v0 = '检测到该配置档浏览器已在运行：新开窗口会被合并进已运行实例、调试端口不监听，这不是未登录。' if running else '复用已有浏览器两条路径：'
    return _v0 + '\n① 插件通道（主推）：在你已打开已登录的浏览器装配套 MV3 插件（extension/ 目录开发者模式加载），生成/下载/收藏/读点数直接在该标签执行，无需调试端口、无需重开浏览器。\n② CDP 通道：关掉该配置档窗口后，由程序带调试端口+独立 user-data-dir 启动（Chrome 136+ 默认目录忽略调试端口）；复制 profile 目录可迁移登录态，但占磁盘且复制时浏览器必须关闭，Cookie 可能因加密绑定失效需重登。'
