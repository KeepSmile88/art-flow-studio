#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import logging
import re
from pathlib import Path
from urllib.parse import unquote, urlencode, urlparse
import certifi
from flow_studio.services.video_downloader import SUPPORTED_SITES
_VIDEO_HOSTS = tuple(SUPPORTED_SITES)
_DIRECT_EXTS = ('.mp4', '.mov', '.mkv', '.webm', '.mp3', '.wav', '.png', '.jpg', '.jpeg', '.webp', '.gif', '.zip', '.rar', '.7z', '.pdf', '.bin', '.exe', '.dmg')
_DRIVE_ID_RES = [re.compile('drive\\.google\\.com/file/d/([\\w-]{10,})'), re.compile('drive\\.google\\.com/open\\?id=([\\w-]{10,})'), re.compile('drive\\.google\\.com/uc\\?[^#]*\\bid=([\\w-]{10,})'), re.compile('docs\\.google\\.com/(?!spreadsheets/|forms/)\\w+/d/([\\w-]{10,})')]
_log = logging.getLogger('flow_studio.drive_download')

def drive_file_id(url: str) -> str:
    for _v1 in _DRIVE_ID_RES:
        _v0 = _v1.search(url or '')
        if _v0:
            return _v0.group(1)
    return ''

def classify_link(url: str) -> str:
    _v1 = (url or '').strip()
    if not _v1.startswith(('http://', 'https://')):
        return 'unknown'
    if drive_file_id(_v1):
        return 'drive'
    host = (urlparse(_v1).hostname or '').removeprefix('www.')
    if any((host == h or host.endswith('.' + h) for h in _VIDEO_HOSTS)):
        return 'video'
    _v0 = urlparse(_v1).path.lower()
    if _v0.endswith(_DIRECT_EXTS):
        return 'direct'
    return 'unknown'

def drive_download_url(file_id: str, confirm: str='', uuid: str='') -> str:
    _v0 = {'export': 'download', 'id': file_id}
    if confirm:
        _v0['confirm'] = confirm
    if uuid:
        _v0['uuid'] = uuid
    return 'https://drive.google.com/uc?' + urlencode(_v0)
_CONFIRM_PARAMS = ('id', 'export', 'confirm', 'uuid')

def parse_confirm_params(html: str) -> dict:
    import html as html_lib
    _v6 = html or ''
    _v4: dict[str, str] = {}
    for _v5 in re.findall('<input\\b[^>]*>', _v6, re.I):
        _v3 = re.search('name\\s*=\\s*"([^"]+)"', _v5, re.I) or re.search("name\\s*=\\s*'([^']+)'", _v5, re.I)
        _v7 = re.search('value\\s*=\\s*"([^"]*)"', _v5, re.I) or re.search("value\\s*=\\s*'([^']*)'", _v5, re.I)
        if _v3 and _v7 and (_v3.group(1) in _CONFIRM_PARAMS):
            _v4[_v3.group(1)] = html_lib.unescape(_v7.group(1))
    for _v1 in ('confirm', 'uuid'):
        if _v1 not in _v4:
            _v2 = re.search(f'[?&]{_v1}=([\\w-]+)', _v6) or re.search(f'"{_v1}"\\s*:\\s*"([^"]+)"', _v6)
            if _v2:
                _v4[_v1] = _v2.group(1)
    _v0 = re.search('<form\\b[^>]*\\baction\\s*=\\s*"([^"]+)"', _v6, re.I)
    if _v0:
        _v4['_action'] = html_lib.unescape(_v0.group(1))
    return _v4

def confirm_download_url(file_id: str, html: str) -> str:
    _v2 = parse_confirm_params(html)
    _v5 = _v2.get('confirm') or parse_confirm_token(html)
    if not _v5:
        return ''
    _v4 = {'id': file_id, 'export': 'download', 'confirm': _v5}
    if _v2.get('uuid'):
        _v4['uuid'] = _v2['uuid']
    _v0 = _v2.get('_action', '')
    _v3 = urlparse(_v0)
    _v1 = (_v3.hostname or '').lower()
    if _v3.scheme == 'https' and (_v1 == 'google.com' or _v1.endswith('.google.com') or _v1.endswith('.googleusercontent.com')):
        return f'{_v3.scheme}://{_v3.netloc}{_v3.path}?' + urlencode(_v4)
    return drive_download_url(file_id, _v5, uuid=_v2.get('uuid', ''))

def parse_confirm_token(html: str) -> str:
    _v2 = html or ''
    for _v1 in ('name="confirm"\\s+value="([^"]+)"', 'confirm=([\\w-]+)', '"confirm"\\s*:\\s*"([^"]+)"'):
        _v0 = re.search(_v1, _v2)
        if _v0 and _v0.group(1) not in ('t',):
            return _v0.group(1)
    if re.search('name="confirm"\\s+value="t"', _v2) or 'virus scan' in _v2.lower() or '病毒' in _v2 or ('download anyway' in _v2.lower()):
        return 't'
    return ''

def _safe_basename(name: str, fallback: str) -> str:
    _v1 = str(name or '').replace('\x00', '').replace('\\', '/')
    _v0 = Path(_v1).name.strip(' .')
    if not _v0 or _v0 in ('.', '..'):
        return fallback
    if re.match('^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\\.|$)', _v0, re.I):
        _v0 = '_' + _v0
    return _v0

def filename_from_disposition(header: str, fallback: str) -> str:
    _v1 = header or ''
    _v0 = re.search("filename\\*=UTF-8''([^;]+)", _v1, re.I)
    if _v0:
        return _safe_basename(unquote(_v0.group(1)), fallback)
    _v0 = re.search('filename="([^"]+)"', _v1)
    if _v0:
        return _safe_basename(_v0.group(1), fallback)
    _v0 = re.search('filename=([^;]+)', _v1)
    if _v0:
        return _safe_basename(_v0.group(1).strip(), fallback)
    return _safe_basename(fallback, 'download.bin')

class DriveDownloadError(RuntimeError):
    pass

def download_drive_file(url: str, dest_dir: str | Path, stem: str='', on_progress=None, session=None, chunk_size: int=256 * 1024, proxies: dict | None=None, config_get=None, cancel_event=None) -> Path:
    from flow_studio.common.proxy_util import resolve_requests_proxies
    proxies = resolve_requests_proxies(config_get, 'drive-download', proxies)
    _v15 = {'proxies': proxies} if proxies else {}
    _v9 = drive_file_id(url)
    if not _v9:
        raise DriveDownloadError(f'不是 Google Drive 文件链接：{url}')
    _v13 = session is None
    if _v13:
        import requests
        session = requests.Session()
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    _v24 = certifi.where()
    _v17 = None
    try:
        _v17 = session.get(drive_download_url(_v9), stream=True, verify=_v24, timeout=60, allow_redirects=True, **_v15)
        _v3 = _v17.headers.get('Content-Type', '')
        if 'text/html' in _v3:
            from urllib.parse import urlparse
            _v11 = _v17.text
            _v18 = (urlparse(_v17.url or '').hostname or '').lower()
            if _v18 == 'accounts.google.com' or 'Sign in' in _v11:
                raise DriveDownloadError('该 Drive 文件需要授权（私有文件）：请改为公开链接，或用已授权的 Drive 账号 API 下载')
            _v2 = confirm_download_url(_v9, _v11)
            if not _v2:
                raise DriveDownloadError('Drive 返回确认页但未解析到 confirm token，请在浏览器手动确认后重试')
            _v17.close()
            _v17 = session.get(_v2, stream=True, verify=_v24, timeout=60, allow_redirects=True, **_v15)
            if 'text/html' in _v17.headers.get('Content-Type', ''):
                raise DriveDownloadError('Drive 确认后仍返回网页（可能需授权），请检查分享权限或走已授权账号 API')
        if _v17.status_code >= 400:
            raise DriveDownloadError(f'Drive 下载 HTTP {_v17.status_code}')
        _v16 = filename_from_disposition(_v17.headers.get('Content-Disposition', ''), f'{_v9}.bin')
        _v21 = Path(_v16).suffix or '.bin'
        if not re.fullmatch('\\.[A-Za-z0-9]{1,10}', _v21):
            _v21 = '.bin'
        _v20 = _safe_basename(stem, '') if stem else ''
        _v5 = dest_dir / (f'{_v20}{_v21}' if _v20 else _v16)
        if _v5.resolve().parent != dest_dir.resolve():
            raise DriveDownloadError(f'下载文件名越界，已拒绝：{_v16!r}')
        _v14 = _v5.with_suffix(_v5.suffix + '.part')
        _v7 = _v14.stat().st_size if _v14.exists() else 0
        _v23 = int(_v17.headers.get('Content-Length') or 0)
        if _v7 and _v23 and (_v7 == _v23):
            _v14.replace(_v5)
            if on_progress:
                on_progress(100.0)
            return _v5
        _v0 = False
        _v19 = None
        if _v7 and _v23 and (_v7 < _v23):
            _v10 = _v17.url
            _v17.close()
            _v17 = session.get(_v10, stream=True, verify=_v24, timeout=60, allow_redirects=True, headers={'Range': f'bytes={_v7}-'}, **_v15)
            if _v17.status_code == 416:
                raise DriveDownloadError('Drive 续传范围不满足（416），.part 已保留，请删除 .part 后重试')
            if _v17.status_code >= 400:
                raise DriveDownloadError(f'Drive 续传 HTTP {_v17.status_code}，.part 已保留可重试')
            if 'text/html' in _v17.headers.get('Content-Type', ''):
                raise DriveDownloadError('Drive 续传返回网页（可能需重新授权），.part 已保留可重试')
            if _v17.status_code == 206:
                _v4 = _v17.headers.get('Content-Range', '')
                _v12 = re.match('bytes (\\d+)-', _v4 or '')
                if not _v12:
                    raise DriveDownloadError('Drive 续传返回 206 但缺 Content-Range，.part 已保留可重试')
                if int(_v12.group(1)) != _v7:
                    raise DriveDownloadError(f'Drive 续传范围错位 {_v4}，.part 已保留')
                _v0 = True
            else:
                _v19 = _v14.with_suffix('.part.restart')
        if _v7 and (not _v0) and (_v19 is None):
            _v19 = _v14.with_suffix('.part.restart')
        _v22 = _v19 or _v14
        _v25 = _v7 if _v0 else 0
        try:
            with open(_v22, 'ab' if _v0 else 'wb') as _v8:
                for _v1 in _v17.iter_content(chunk_size=chunk_size):
                    if cancel_event is not None and cancel_event.is_set():
                        from flow_studio.services.transfer_store import DownloadCancelled
                        raise DownloadCancelled('下载已取消，.part 保留可续传')
                    if not _v1:
                        continue
                    _v8.write(_v1)
                    _v25 += len(_v1)
                    if on_progress and _v23:
                        on_progress(min(100.0, _v25 / _v23 * 100))
        except BaseException:
            if _v19 is not None:
                _v19.unlink(missing_ok=True)
            raise
        if _v23 and _v25 < _v23:
            if _v19 is not None:
                _v19.unlink(missing_ok=True)
            raise DriveDownloadError(f'下载不完整：{_v25}/{_v23} 字节，.part 已保留可续传')
        _v22.replace(_v5)
        if _v19 is not None:
            _v14.unlink(missing_ok=True)
        if on_progress:
            on_progress(100.0)
        return _v5
    finally:
        if _v17 is not None:
            try:
                _v17.close()
            except Exception as _v6:
                _log.debug('关闭响应/会话失败（忽略）：%s', _v6)
        if _v13:
            try:
                session.close()
            except Exception as _v6:
                _log.debug('关闭响应/会话失败（忽略）：%s', _v6)
