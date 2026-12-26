#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import collections
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable
from flow_studio.common.subprocess_env import UTF8_TEXT_KWARGS, utf8_env
_log = logging.getLogger('flow_studio.video_downloader')
_PROGRESS_RE = re.compile('PROGRESS:\\s*([\\d.]+)%')
_RESOLUTION_RE = re.compile('RESOLUTION:\\s*(\\d+|NA)')
RESOLUTION_OPTIONS: list[tuple[str, str]] = [('自动（最高）', 'best'), ('2K', '1440'), ('1080P', '1080'), ('720P', '720'), ('360P', '360'), ('仅音频 mp3', 'audio')]
_RESOLUTION_VALUES = {v for _label, v in RESOLUTION_OPTIONS}
SUPPORTED_SITES: dict[str, tuple[str, str]] = {'facebook.com': ('Facebook', '视频'), 'fb.watch': ('Facebook', '视频'), 'fb.com': ('Facebook', '视频'), 'youtube.com': ('YouTube', '视频'), 'youtu.be': ('YouTube', '视频'), 'tiktok.com': ('TikTok', '视频'), 'instagram.com': ('Instagram', '视频'), 'x.com': ('X', '视频'), 'twitter.com': ('X', '视频'), 'bilibili.com': ('Bilibili', '视频'), 'b23.tv': ('Bilibili', '视频'), 'vimeo.com': ('Vimeo', '视频'), 'twitch.tv': ('Twitch', '视频'), 'reddit.com': ('Reddit', '视频'), 'dailymotion.com': ('Dailymotion', '视频'), 'soundcloud.com': ('SoundCloud', '音频'), 'nicovideo.jp': ('Niconico', '视频'), 'weibo.com': ('微博', '视频'), 'douyin.com': ('抖音', '视频'), 'xiaohongshu.com': ('小红书', '视频'), 'kuaishou.com': ('快手', '视频')}

def site_info(url: str) -> dict:
    from urllib.parse import urlparse
    _v0 = (urlparse(url or '').hostname or '').removeprefix('www.')
    for _v3, (_v2, _v1) in SUPPORTED_SITES.items():
        if _v0 == _v3 or _v0.endswith('.' + _v3):
            return {'key': _v3, 'name': _v2, 'kind': _v1}
    return {'key': _v0, 'name': _v0 or '未知站点', 'kind': '视频'}

def is_supported_site(url: str) -> bool:
    return site_info(url)['key'] in SUPPORTED_SITES

def resolution_label(value: str) -> str:
    for _v0, _v1 in RESOLUTION_OPTIONS:
        if _v1 == str(value):
            return _v0
    return '自动（最高）'

def normalize_resolution(value) -> str:
    _v0 = str(value or 'best').strip().lower().removesuffix('p')
    _v0 = {'auth': 'best', 'auto': 'best', '2160': '1440', '480': '360'}.get(_v0, _v0)
    return _v0 if _v0 in _RESOLUTION_VALUES else 'best'

def format_selector(resolution: str) -> str:
    _v0 = normalize_resolution(resolution)
    if _v0 == 'audio':
        return 'bestaudio/best'
    if _v0 == 'best':
        return 'bestvideo+bestaudio/best'
    return f'bestvideo[height<={_v0}]+bestaudio/best[height<={_v0}]/best'

def actual_resolution_log(requested: str, actual_height) -> str:
    _v1 = normalize_resolution(requested)
    if _v1 == 'audio':
        return '实际下载：仅音频 mp3'
    try:
        _v0 = int(actual_height)
    except (TypeError, ValueError):
        return f'实际下载分辨率未知（目标 {resolution_label(_v1)}）'
    if _v1 != 'best' and _v0 < int(_v1):
        return f'实际下载 {_v0}p（源站无 {_v1}p 档，已自动降档）'
    return f'实际下载分辨率 {_v0}p'

def is_playlist_url(url: str) -> bool:
    from urllib.parse import parse_qs, urlparse
    _v1 = urlparse(url or '')
    _v0 = (_v1.hostname or '').removeprefix('www.')
    _v2 = parse_qs(_v1.query)
    if _v0 == 'youtube.com' or _v0.endswith('.youtube.com') or _v0 == 'youtu.be':
        return bool(_v2.get('list')) or '/playlist' in _v1.path
    if _v0 == 'bilibili.com' or _v0.endswith('.bilibili.com'):
        return '/medialist/' in _v1.path or bool(_v2.get('sid'))
    return False

def strip_playlist(url: str) -> str:
    from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
    _v1 = urlparse(url or '')
    _v2 = [(_v0, _v3) for _v0, _v3 in parse_qsl(_v1.query) if _v0 not in ('list', 'index', 'sid')]
    return urlunparse(_v1._replace(query=urlencode(_v2)))
_AUTH_ERROR_RE = re.compile('cookies|sign in|log ?in|login required|private video|age[- ]restricted|http error 403|请登录|登录后|需要登录', re.IGNORECASE)

def is_auth_error(text: str) -> bool:
    return bool(_AUTH_ERROR_RE.search(text or ''))
POSIX_SYSTEM_BIN_DIRS: tuple[str, ...] = ('/opt/homebrew/bin', '/usr/local/bin', '/opt/local/bin')

def _extra_posix_bin_dirs(name: str='') -> list[Path]:
    _v0 = [Path(_v2) for _v2 in POSIX_SYSTEM_BIN_DIRS]
    try:
        _v1 = Path.home()
        if name == 'deno':
            _v0.append(_v1 / '.deno' / 'bin')
        _v0.extend([_v1 / '.local' / 'bin', _v1 / 'bin'])
    except OSError:
        pass
    return _v0

def _link_binary_into_dir(real_bin: Path, link_path: Path) -> str:
    try:
        link_path.parent.mkdir(parents=True, exist_ok=True)
        if link_path.is_symlink() and (not link_path.exists()):
            link_path.unlink(missing_ok=True)
        if not link_path.exists() and (not link_path.is_symlink()):
            os.symlink(str(real_bin), str(link_path))
            _log.info('已为检测到的系统二进制创建软链接：%s -> %s', link_path, real_bin)
        if link_path.is_file():
            return str(link_path)
    except OSError as _v0:
        _log.debug('创建二进制软链接跳过（回退原路径 %s）：%s', real_bin, _v0)
    return str(real_bin)

def ensure_system_binary_symlink(name: str, bin_dir: str | Path | None=None, *, search_dirs: list[Path] | tuple[Path, ...] | None=None) -> str | None:
    if sys.platform == 'win32':
        return None
    _v2 = list(search_dirs) if search_dirs is not None else _extra_posix_bin_dirs(name)
    for _v3 in _v2:
        _v1 = Path(_v3) / name
        if not _v1.is_file() or not os.access(_v1, os.X_OK):
            continue
        if bin_dir is None:
            return str(_v1)
        _v0 = Path(bin_dir)
        _v4 = _link_binary_into_dir(_v1, _v0 / name)
        if name == 'ffmpeg':
            _v5 = _v1.parent / 'ffprobe'
            if _v5.is_file() and os.access(_v5, os.X_OK):
                _link_binary_into_dir(_v5, _v0 / 'ffprobe')
        return _v4
    return None

def find_binary(name: str, configured: str, bin_dir: str | Path) -> str | None:
    _v3 = name + ('.exe' if sys.platform == 'win32' else '')
    if configured:
        _v7 = Path(configured).expanduser()
        if _v7.is_file():
            return str(_v7)
        return None
    _v1 = Path(bin_dir) / _v3
    if _v1.is_symlink() and (not _v1.exists()):
        try:
            _v1.unlink(missing_ok=True)
        except OSError:
            pass
    if _v1.is_file():
        return str(_v1)
    _v4 = shutil.which(name)
    if _v4:
        try:
            _v2 = Path.cwd().resolve()
            _v5 = Path(_v4)
            if not _v5.is_absolute():
                _v5 = _v2 / _v5
            _v8 = _v5.resolve()
            if _v8.parent == _v2:
                _log.warning('忽略当前目录下的 %s（防 cwd 二进制劫持）：%s；请放进 bin/ 或在设置里指定路径', name, _v4)
                _v4 = None
            elif sys.platform == 'darwin' and bin_dir:
                _v0 = Path(bin_dir)
                _v6 = _link_binary_into_dir(Path(_v5), _v0 / _v3)
                if name == 'ffmpeg':
                    _v9 = Path(_v5).parent / 'ffprobe'
                    if _v9.is_file() and os.access(_v9, os.X_OK):
                        _link_binary_into_dir(_v9, _v0 / 'ffprobe')
                return _v6
        except OSError:
            _v4 = None
    if _v4:
        return _v4
    return ensure_system_binary_symlink(name, bin_dir)

def normalize_url(url: str) -> str:
    from urllib.parse import parse_qs, urlparse
    _v8 = (url or '').strip()
    _v5 = urlparse(_v8)
    host = (_v5.hostname or '').removeprefix('www.')

    def _host_is(suffix: str) -> bool:
        return host == suffix or host.endswith('.' + suffix)
    if _host_is('facebook.com'):
        _v2 = re.match('/reel/(\\d+)', _v5.path)
        if _v2:
            return f'https://www.facebook.com/reel/{_v2.group(1)}'
        if _v5.path.rstrip('/') == '/watch':
            _v9 = (parse_qs(_v5.query).get('v') or [''])[0]
            if _v9.isdigit():
                return f'https://www.facebook.com/watch/?v={_v9}'
    _v6 = parse_qs(_v5.query)
    if host in ('youtube.com', 'm.youtube.com', 'music.youtube.com'):
        _v9 = (_v6.get('v') or [''])[0]
        _v2 = re.search('/(?:shorts|live|embed)/([\\w-]{6,})', _v5.path)
        if _v2:
            _v9 = _v2.group(1)
        if _v9:
            _v0 = f'https://www.youtube.com/watch?v={_v9}'
            _v1 = (_v6.get('list') or [''])[0]
            return _v0 + (f'&list={_v1}' if _v1 else '')
        _v1 = (_v6.get('list') or [''])[0]
        if _v1:
            return f'https://www.youtube.com/playlist?list={_v1}'
    if host == 'youtu.be':
        _v9 = _v5.path.strip('/').split('/')[0]
        if _v9:
            _v0 = f'https://www.youtube.com/watch?v={_v9}'
            _v1 = (_v6.get('list') or [''])[0]
            return _v0 + (f'&list={_v1}' if _v1 else '')
    if _host_is('bilibili.com'):
        _v2 = re.match('/video/(BV[\\w]+|av\\d+)', _v5.path)
        if _v2:
            _v0 = f'https://www.bilibili.com/video/{_v2.group(1)}'
            _v4 = []
            try:
                _v3 = int((_v6.get('p') or ['1'])[0])
            except (TypeError, ValueError):
                _v3 = 1
            if _v3 > 1:
                _v4.append(f'p={_v3}')
            _v7 = (_v6.get('sid') or [''])[0]
            if _v7:
                from urllib.parse import quote
                _v4.append(f"sid={quote(_v7, safe='')}")
            return _v0 + ('?' + '&'.join(_v4) if _v4 else '')
    if _host_is('tiktok.com'):
        _v2 = re.match('/(@[\\w.-]+)/video/(\\d+)', _v5.path)
        if _v2:
            return f'https://www.tiktok.com/{_v2.group(1)}/video/{_v2.group(2)}'
    if _host_is('instagram.com'):
        _v2 = re.match('/(reel|p|tv)/([\\w-]+)', _v5.path)
        if _v2:
            return f'https://www.instagram.com/{_v2.group(1)}/{_v2.group(2)}/'
    if _host_is('x.com') or _host_is('twitter.com'):
        _v2 = re.match('/(\\w+)/status/(\\d+)', _v5.path)
        if _v2:
            return f'https://x.com/{_v2.group(1)}/status/{_v2.group(2)}'
    _v8 = re.sub('[?&](fbclid|igsh|_t|_r|share_id|si|feature|utm_\\w+)=[^&]*', '', _v8)
    return _v8.rstrip('?&')

def group_key(url: str) -> str:
    from urllib.parse import urlparse
    _v2 = normalize_url(url)
    _v3 = urlparse(_v2)
    _v0 = site_info(_v2)
    _v5 = []
    for _v4 in _v3.path.split('/'):
        if not _v4:
            continue
        if _v4.isdigit() or len(_v4) >= 12 or _v4.startswith('BV'):
            _v5.append('*')
        else:
            _v5.append(_v4.lower())
    _v6 = '/'.join(_v5[:2])
    _v1 = f"{_v0['name']} · {_v0['kind']}"
    return f'{_v1}（{_v6}）' if _v6 else _v1

def domain_summary(url: str) -> str:
    from urllib.parse import parse_qs, urlparse
    _v1 = urlparse(url or '')
    _v0 = site_info(url)['name']
    _v3 = _v1.path.rstrip('/').rsplit('/', 1)[-1]
    if _v3 in ('watch', 'playlist', ''):
        _v2 = parse_qs(_v1.query)
        _v3 = (_v2.get('v') or _v2.get('list') or [''])[0]
    return f'{_v0} · …{_v3[-18:]}' if _v3 else _v0

def sequence_name(seq: int, width: int) -> str:
    return f'{int(seq):0{max(1, int(width))}d}'
_MAX_SUB_PLAYLISTS = 6

def _looks_like_playlist_url(url: str) -> bool:
    from urllib.parse import urlparse
    _v0 = (urlparse(str(url or '')).path or '').lower()
    return _v0.endswith(('.m3u8', '.m3u'))

def _is_playlist_or_text_response(url: str, content_type: str) -> bool:
    _v0 = (content_type or '').split(';', 1)[0].strip().lower()
    return _looks_like_playlist_url(url) or 'mpegurl' in _v0 or _v0.startswith('text/')

def validate_entry_redirects(url: str, allowlist=(), proxy_url: str='', timeout: float=10.0, *, resolve: bool=True, _depth: int=0, _visited: set[str] | None=None) -> None:
    from urllib.parse import urljoin
    import requests
    from flow_studio.common.proxy_util import redact_proxy_text
    from flow_studio.common.ssrf_guard import SsrfBlockedError, validate_public_url
    _v10 = _visited if _visited is not None else set()
    _v7 = {'http': proxy_url, 'https': proxy_url} if proxy_url else None
    _v1 = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36'}
    _v3 = validate_public_url(str(url or ''), allowlist=allowlist, resolve=resolve)
    for _v0 in range(6):
        _v5 = _looks_like_playlist_url(_v3)
        _v8 = dict(_v1)
        if not _v5:
            _v8['Range'] = 'bytes=0-2047'
        try:
            _v9 = requests.get(_v3, headers=_v8, proxies=_v7, timeout=timeout, allow_redirects=False, stream=True)
        except requests.RequestException as _v4:
            raise SsrfBlockedError(f'入口重定向预检失败，已拒绝下载（fail-closed，防预检绕过）：{redact_proxy_text(str(_v4))[:200]}') from _v4
        try:
            if not 300 <= _v9.status_code < 400:
                _v2 = _v9.headers.get('Content-Type') or ''
                if _v9.status_code in (200, 206) and _is_playlist_or_text_response(_v3, _v2):
                    _v10.add(_v3)
                    _validate_m3u8_segments(_v9, _v3, allowlist, proxy_url=proxy_url, timeout=timeout, resolve=resolve, _depth=_depth, _visited=_v10, ranged_probe=not _v5 and _v9.status_code == 206, base_headers=_v1, proxies=_v7)
                return
            _v6 = _v9.headers.get('Location', '')
            if not _v6:
                return
            if _v0 >= 5:
                raise SsrfBlockedError('入口重定向次数过多（>5 跳），已拒绝下载')
            _v3 = validate_public_url(urljoin(_v3, _v6), allowlist=allowlist, resolve=resolve)
        finally:
            _v9.close()
_preflight_unknown_url = validate_entry_redirects

def _read_bounded_playlist_text(resp, cap: int=2 * 1024 * 1024) -> str:
    from flow_studio.common.ssrf_guard import SsrfBlockedError
    _v1, _v3 = ([], 0)
    try:
        for _v0 in resp.iter_content(chunk_size=65536):
            if not _v0:
                continue
            _v3 += len(_v0)
            if _v3 > cap:
                raise SsrfBlockedError('m3u8 播放列表过大（>2MiB），无法完整校验分片目标，已拒绝下载（fail-closed）')
            _v1.append(_v0)
    except SsrfBlockedError:
        raise
    except Exception as _v2:
        raise SsrfBlockedError(f'm3u8 播放列表读取失败，已拒绝下载：{_v2}') from _v2
    return b''.join(_v1).decode('utf-8', 'replace')

def _range_response_truncated(resp, read_bytes_len: int) -> bool:
    _v0 = resp.headers.get('Content-Range') or resp.headers.get('content-range') or ''
    if '/' not in _v0:
        return read_bytes_len >= 2048
    _v1 = _v0.rsplit('/', 1)[-1].strip()
    if _v1.isdigit():
        return int(_v1) > read_bytes_len
    return True

def _validate_m3u8_segments(resp, base_url: str, allowlist, *, proxy_url: str='', timeout: float=10.0, resolve: bool=True, _depth: int=0, _visited: set[str] | None=None, ranged_probe: bool=False, base_headers: dict | None=None, proxies: dict | None=None) -> None:
    from urllib.parse import urljoin, urlparse
    import requests
    from flow_studio.common.proxy_util import redact_proxy_text
    from flow_studio.common.ssrf_guard import SsrfBlockedError, validate_public_url
    _v17 = _read_bounded_playlist_text(resp)
    _v12 = _v17.lstrip('\ufeff').lstrip()
    if not _v12.startswith('#EXTM3U'):
        return
    if ranged_probe and _range_response_truncated(resp, len(_v17.encode('utf-8'))):
        try:
            _v4 = requests.get(base_url, headers=dict(base_headers or {}), proxies=proxies, timeout=timeout, allow_redirects=False, stream=True)
        except requests.RequestException as _v2:
            raise SsrfBlockedError(f'm3u8 完整清单拉取失败，已拒绝下载（fail-closed）：{redact_proxy_text(str(_v2))[:200]}') from _v2
        try:
            _v17 = _read_bounded_playlist_text(_v4)
            _v12 = _v17.lstrip('\ufeff').lstrip()
            if not _v12.startswith('#EXTM3U'):
                return
        finally:
            _v4.close()
    _v16: list[tuple[str, bool]] = []
    _v3 = False
    for _v10 in _v12.splitlines():
        _v9 = _v10.strip()
        if not _v9:
            continue
        if _v9.startswith('#'):
            _v18 = _v9.upper()
            _v7 = _v18.startswith(('#EXT-X-MEDIA:', '#EXT-X-I-FRAME-STREAM-INF:'))
            for _v19 in re.findall('URI="([^"]+)"', _v9):
                _v16.append((_v19, _v7))
            _v3 = _v18.startswith('#EXT-X-STREAM-INF')
        else:
            _v16.append((_v9, _v3))
            _v3 = False
    _v1: set[str] = set()
    _v13: list[str] = []
    _v11: set[str] = set()
    for _v15, _v8 in _v16:
        _v0 = urljoin(base_url, _v15)
        _v5 = (urlparse(_v0).hostname or '').lower()
        if _v5 and _v5 in _v1:
            validate_public_url(_v0, allowlist=allowlist, resolve=False)
        else:
            validate_public_url(_v0, allowlist=allowlist, resolve=resolve)
            if _v5:
                _v1.add(_v5)
        if (_v8 or _looks_like_playlist_url(_v0)) and _v0 not in _v11:
            _v11.add(_v0)
            _v13.append(_v0)
    if _depth <= 1 and _v13:
        _v20 = _visited if _visited is not None else {base_url}
        _v6 = 0
        for _v14 in _v13:
            if _v14 in _v20:
                continue
            if _v6 >= _MAX_SUB_PLAYLISTS:
                break
            _v6 += 1
            validate_entry_redirects(_v14, allowlist=allowlist, proxy_url=proxy_url, timeout=timeout, resolve=resolve, _depth=_depth + 1, _visited=_v20)

def download_filename_stem(filename: str) -> str:
    from flow_studio.common.output_naming import safe_name
    _v0 = Path(str(filename or 'video').replace('\\', '/')).name
    return safe_name(_v0.replace('%', '_'), 'video')

def build_download_cmd(yt_dlp: str, url: str, out_dir: str | Path, cookies_from_browser: bool=False, max_filesize_mb: int=0, socket_timeout: int=15, retries: int=3, extractor_retries: int=2, proxy_url: str='', filename: str='video', resolution: str='best', subtitles: bool=False, playlist_expand: bool=False, ffmpeg_path: str='', write_info_json: bool=False) -> list[str]:
    _v2 = download_filename_stem(filename)
    _v1 = normalize_resolution(resolution)
    _v3 = f'{_v2}-%(playlist_index)03d.%(ext)s' if playlist_expand else f'{_v2}.%(ext)s'
    _v0 = [yt_dlp, '-f', format_selector(_v1), '-o', str(Path(out_dir) / _v3), '-q', '--no-warnings', '--newline', '--progress-template', 'PROGRESS:%(progress._percent_str)s', '--print', 'after_move:RESOLUTION:%(height)s', '--yes-playlist' if playlist_expand else '--no-playlist', '--ies', 'facebook.*,generic' if site_info(url)['name'] == 'Facebook' else 'default', '--no-cache-dir', '--continue', '--js-runtimes', 'deno', '--socket-timeout', str(socket_timeout), '--retries', str(retries), '--extractor-retries', str(extractor_retries)]
    if _v1 == 'audio':
        _v0 += ['-x', '--audio-format', 'mp3']
    if subtitles and site_info(url)['name'] == 'YouTube':
        _v0 += ['--write-subs', '--write-auto-subs', '--sub-langs', 'zh.*,en.*', '--convert-subs', 'srt']
    if ffmpeg_path:
        _v0 += ['--ffmpeg-location', ffmpeg_path]
    if proxy_url:
        _v0 += ['--proxy', proxy_url]
    if cookies_from_browser:
        _v0 += ['--cookies-from-browser', 'chrome']
    if max_filesize_mb > 0:
        _v0 += ['--max-filesize', f'{max_filesize_mb}M']
    if write_info_json:
        _v0 += ['--write-info-json']
    _v0 += ['--', normalize_url(url)]
    return _v0

def parse_video_viral_metadata(video_or_info_path: str | Path, source_url: str='') -> dict:
    import json
    _v11 = Path(video_or_info_path)
    _v6: Path | None = None
    if _v11.suffix.lower() == '.json' and _v11.is_file():
        _v6 = _v11
    else:
        _v0 = _v11.with_suffix('.info.json')
        _v1 = Path(str(_v11) + '.info.json')
        if _v0.is_file():
            _v6 = _v0
        elif _v1.is_file():
            _v6 = _v1
        elif _v11.parent.is_dir():
            _v10 = sorted(_v11.parent.glob(f'{_v11.stem}*.info.json'))
            if _v10:
                _v6 = _v10[0]
    raw: dict = {}
    if _v6 is not None and _v6.is_file():
        try:
            if _v6.stat().st_size <= 10 * 1024 * 1024:
                _v9 = json.loads(_v6.read_text(encoding='utf-8', errors='replace'))
                if isinstance(_v9, dict):
                    raw = _v9
        except (OSError, ValueError):
            _log.warning('解析视频元数据 info.json 失败：%s', _v6, exc_info=True)
    _v12 = str(raw.get('title') or raw.get('fulltitle') or '').strip()
    _v3 = str(raw.get('description') or '').strip()
    _v2 = _v3 or _v12
    _v7 = [_v8.strip() for _v8 in _v2.splitlines() if _v8.strip()]
    _v5 = _v7[0] if _v7 else _v12
    _v4 = re.findall('#[\\w\\u00C0-\\u024F\\u4e00-\\u9fff]+', _v2)

    def _safe_int(key: str) -> int:
        _v0 = raw.get(key)
        try:
            return max(0, int(_v0)) if _v0 is not None else 0
        except (TypeError, ValueError):
            return 0
    return {'source_url': str(source_url or raw.get('webpage_url') or raw.get('original_url') or ''), 'info_json_path': str(_v6) if _v6 else '', 'title': _v12[:500], 'description': _v3[:4000], 'hook_line': _v5[:300], 'hashtags': _v4[:30], 'uploader': str(raw.get('uploader') or raw.get('channel') or '')[:120], 'duration_sec': round(float(raw.get('duration') or 0.0), 2), 'view_count': _safe_int('view_count'), 'like_count': _safe_int('like_count'), 'comment_count': _safe_int('comment_count'), 'repost_count': _safe_int('repost_count') or _safe_int('share_count')}
_external_procs: dict = {}
_external_lock = threading.Lock()

def register_external_proc(proc) -> None:
    with _external_lock:
        _external_procs[id(proc)] = proc

def unregister_external_proc(proc) -> None:
    with _external_lock:
        _external_procs.pop(id(proc), None)

class _TrackExternal:

    def __init__(self, proc):
        self.proc = proc

    def __enter__(self):
        register_external_proc(self.proc)
        return self.proc

    def __exit__(self, *exc):
        unregister_external_proc(self.proc)
        return False

def track_external_proc(proc):
    return _TrackExternal(proc)

def _kill_proc_tree(proc) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        if sys.platform == 'win32':
            subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], capture_output=True, timeout=10, check=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        else:
            proc.kill()
    except (OSError, subprocess.SubprocessError):
        try:
            proc.kill()
        except OSError:
            _log.debug('可预期异常已忽略（_kill_proc_tree）', exc_info=True)

class SubprocessJob:
    _registry: set['SubprocessJob'] = set()
    _registry_lock = threading.Lock()

    def __init__(self, cmd: list[str], on_line: Callable[[str], None] | None=None, env_extra: dict | None=None, on_done: Callable[[int | None], None] | None=None):
        self.cmd = cmd
        self.on_line = on_line
        self.on_done = on_done
        self.env_extra = env_extra or {}
        self.proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self.returncode: int | None = None
        self.output_lines: collections.deque = collections.deque(maxlen=2000)

    def start(self) -> None:
        _v0: dict = dict(stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=utf8_env(self.env_extra), **UTF8_TEXT_KWARGS)
        if sys.platform == 'win32':
            _v0['creationflags'] = subprocess.CREATE_NO_WINDOW
        else:
            _v0['start_new_session'] = True
        self.proc = subprocess.Popen(self.cmd, **_v0)
        with SubprocessJob._registry_lock:
            SubprocessJob._registry.add(self)
        self._thread = threading.Thread(target=self._pump, daemon=True)
        self._thread.start()

    def _pump(self) -> None:
        assert self.proc and self.proc.stdout
        for _v0 in self.proc.stdout:
            _v0 = _v0.rstrip('\r\n')
            self.output_lines.append(_v0)
            if self.on_line:
                try:
                    self.on_line(_v0)
                except Exception:
                    _log.debug('可预期异常已忽略（_pump）', exc_info=True)
        try:
            self.proc.stdout.close()
        except Exception:
            _log.debug('可预期异常已忽略（stdout close）', exc_info=True)
        self.returncode = self.proc.wait()
        with SubprocessJob._registry_lock:
            SubprocessJob._registry.discard(self)
        if self.on_done:
            try:
                self.on_done(self.returncode)
            except Exception:
                _log.debug('可预期异常已忽略（_pump）', exc_info=True)

    def _kill_tree(self, force: bool) -> None:
        _v0 = self.proc
        if _v0 is None or _v0.poll() is not None:
            return
        try:
            if sys.platform == 'win32':
                subprocess.run(['taskkill', '/PID', str(_v0.pid), '/T', '/F'], capture_output=True, timeout=10, check=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            else:
                os.killpg(os.getpgid(_v0.pid), signal.SIGKILL if force else signal.SIGTERM)
        except (OSError, subprocess.SubprocessError):
            try:
                if force or sys.platform == 'win32':
                    _v0.kill()
                else:
                    _v0.terminate()
            except OSError:
                _log.debug('可预期异常已忽略（_kill_tree）', exc_info=True)

    def cancel(self, grace_sec: float=3.0) -> None:
        if not self.proc or self.proc.poll() is not None:
            return
        self._kill_tree(force=False)
        try:
            self.proc.wait(timeout=grace_sec)
        except subprocess.TimeoutExpired:
            self._kill_tree(force=True)
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                _log.error('子进程树强杀后仍未退出 pid=%s', self.proc.pid)

    def wait(self, timeout: float | None=None) -> int | None:
        if self._thread:
            self._thread.join(timeout)
        return self.returncode

    @classmethod
    def kill_all(cls) -> None:
        with cls._registry_lock:
            _v2 = list(cls._registry)
        with _external_lock:
            _v0 = list(_external_procs.values())
        for _v3 in _v0:
            try:
                _kill_proc_tree(_v3)
            except Exception:
                _log.exception('kill_all 外部子进程回收失败')
        for _v1 in _v2:
            try:
                _v1.cancel(grace_sec=1.0)
            except Exception:
                _log.exception('kill_all 单个子进程回收失败')

class VideoDownloader:

    def __init__(self, bin_dir: str | Path, config_get: Callable):
        self.bin_dir = Path(bin_dir)
        self._get = config_get

    def yt_dlp(self) -> str:
        _v0 = find_binary('yt-dlp', self._get('downloader.yt_dlp_path', ''), self.bin_dir)
        if not _v0:
            raise FileNotFoundError(f'找不到 yt-dlp：请把 yt-dlp.exe 放到 {self.bin_dir}，或在设置里指定路径，或加入系统 PATH')
        return _v0

    def deno_env(self) -> dict:
        _v0 = find_binary('deno', self._get('downloader.deno_path', ''), self.bin_dir)
        if _v0:
            return {'PATH': str(Path(_v0).parent) + os.pathsep + os.environ.get('PATH', '')}
        return {}

    def download(self, url: str, out_dir: str | Path, on_progress: Callable[[float], None] | None=None, on_line: Callable[[str], None] | None=None, filename: str='video', on_done: Callable[[int | None], None] | None=None, resolution: str | None=None, subtitles: bool | None=None, playlist_expand: bool=False, on_resolution: Callable[[str], None] | None=None, write_info_json: bool=False) -> SubprocessJob:
        from flow_studio.common.proxy_util import ProxyResolver
        from flow_studio.common.ssrf_guard import allowlist_from_config, validate_public_url
        _v5 = ProxyResolver(self._get).for_account('downloader') or ''
        _v6 = bool(self._get('general.ssrf_proxy_remote_dns', False))
        _v7 = not (bool(_v5) and _v6)
        _v0 = allowlist_from_config(self._get)
        validate_public_url(str(url or ''), allowlist=_v0, resolve=_v7)
        if not is_supported_site(str(url or '')):
            try:
                _v4 = float(self._get('downloader.socket_timeout', 15) or 15)
            except (TypeError, ValueError):
                _v4 = 15.0
            validate_entry_redirects(str(url or ''), allowlist=_v0, proxy_url=_v5, timeout=min(max(_v4, 1.0), 10.0), resolve=_v7)
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        res = normalize_resolution(resolution if resolution is not None else self._get('downloader.resolution', 'best'))
        _v8 = bool(self._get('downloader.youtube_subtitles', False)) if subtitles is None else bool(subtitles)
        _v2 = find_binary('ffmpeg', self._get('downloader.ffmpeg_path', ''), self.bin_dir) or ''
        _v1 = build_download_cmd(self.yt_dlp(), url, out_dir, cookies_from_browser=bool(self._get('downloader.cookies_from_browser', False)), max_filesize_mb=int(self._get('downloader.max_filesize_mb', 0)), socket_timeout=int(self._get('downloader.socket_timeout', 15)), retries=int(self._get('downloader.retries', 3)), extractor_retries=int(self._get('downloader.extractor_retries', 2)), proxy_url=_v5, filename=filename, resolution=res, subtitles=_v8, playlist_expand=playlist_expand, ffmpeg_path=_v2, write_info_json=write_info_json)

        def _line(line: str) -> None:
            _v0 = _PROGRESS_RE.search(line)
            if _v0 and on_progress:
                on_progress(float(_v0.group(1)))
            _v2 = _RESOLUTION_RE.search(line)
            if _v2:
                _v1 = actual_resolution_log(res, _v2.group(1))
                if on_resolution:
                    on_resolution(_v1)
                elif on_line:
                    on_line(_v1)
                return
            if on_line:
                on_line(line)
        _v3 = SubprocessJob(_v1, on_line=_line, env_extra=self.deno_env(), on_done=on_done)
        _v3.start()
        return _v3

    def update_engine(self, on_line: Callable[[str], None]) -> SubprocessJob:
        _v0 = SubprocessJob([self.yt_dlp(), '-U'], on_line=on_line, env_extra=self.deno_env())
        _v0.start()
        return _v0

def transcode_h265_to_h264(ffmpeg: str, src: str | Path, on_line: Callable[[str], None] | None=None) -> SubprocessJob:
    src = Path(src).resolve()
    _v2 = src.with_suffix('.h264.mp4')
    _v0 = [ffmpeg, '-y', '-i', str(src), '-c:v', 'libx264', '-preset', 'fast', '-c:a', 'aac', str(_v2)]
    _v1 = SubprocessJob(_v0, on_line=on_line)
    _v1.start()
    return _v1
