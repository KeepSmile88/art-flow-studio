#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import hashlib
import logging
import threading
import time
from pathlib import Path
_log = logging.getLogger('flow_studio.transfer_store')

def file_sha256(path: str | Path) -> str:
    _v1 = hashlib.sha256()
    with open(path, 'rb') as fh:
        for _v0 in iter(lambda: fh.read(1024 * 1024), b''):
            _v1.update(_v0)
    return _v1.hexdigest()

def dedup_decision(existing: dict | None, policy: str='skip') -> str:
    if not existing or existing.get('status') != 'done':
        return 'proceed'
    return policy if policy in ('skip', 'redownload', 'ask') else 'skip'

class TransferStore:

    def __init__(self, db_path: str | Path, db=None):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._owns_db = db is None
        if db is None:
            from flow_studio.core.app_db import AppDB
            db = AppDB(self.path)
        self._db = db
        self._closed = False
        self._lock = threading.Lock()
        self._db.submit_write(lambda conn: conn.execute("\n                CREATE TABLE IF NOT EXISTS transfers (\n                    kind TEXT NOT NULL,\n                    key TEXT NOT NULL,\n                    path TEXT DEFAULT '',\n                    size INTEGER DEFAULT 0,\n                    sha256 TEXT DEFAULT '',\n                    status TEXT DEFAULT 'pending',\n                    updated_at REAL DEFAULT 0,\n                    PRIMARY KEY (kind, key))"))

    def _check_open(self) -> None:
        if self._closed:
            raise RuntimeError('TransferStore 已关闭')

    def record(self, kind: str, key: str, *, path: str='', size: int=0, sha256: str='', status: str='pending') -> None:
        self._check_open()
        self._db.submit_write(lambda conn: conn.execute('INSERT INTO transfers VALUES (?,?,?,?,?,?,?) ON CONFLICT(kind,key) DO UPDATE SET path=excluded.path,size=excluded.size,sha256=excluded.sha256,status=excluded.status,updated_at=excluded.updated_at', (kind, key, path, int(size), sha256, status, time.time())))

    def get(self, kind: str, key: str) -> dict | None:
        self._check_open()
        _v0 = self._db.read('SELECT * FROM transfers WHERE kind=? AND key=?', (kind, key))
        return _v0[0] if _v0 else None

    def recover_interrupted_downloads(self) -> int:
        self._check_open()
        return int(self._db.submit_write(lambda conn: conn.execute("UPDATE transfers SET status='failed', updated_at=? WHERE kind='download' AND status='downloading'", (time.time(),)).rowcount))

    def unfinished(self, kind: str | None=None) -> list[dict]:
        self._check_open()
        if kind:
            return self._db.read("SELECT * FROM transfers WHERE kind=? AND status!='done' ORDER BY updated_at", (kind,))
        return self._db.read("SELECT * FROM transfers WHERE status!='done' ORDER BY updated_at")

    def dedup_batch(self, kind: str, keys: list[str], policy: str='skip') -> tuple[list[str], int]:
        _v3, _v2 = ([], 0)
        _v1: set[str] = set()
        for _v0 in keys:
            if _v0 in _v1:
                _v2 += 1
                continue
            _v1.add(_v0)
            if dedup_decision(self.get(kind, _v0), policy) == 'skip':
                _v2 += 1
            else:
                _v3.append(_v0)
        return (_v3, _v2)

    def delete(self, kind: str, key: str) -> bool:
        self._check_open()
        return bool(self._db.submit_write(lambda conn: conn.execute('DELETE FROM transfers WHERE kind=? AND key=?', (kind, key)).rowcount))

    def count(self, kind: str, status: str | None=None) -> int:
        self._check_open()
        if status:
            _v0 = self._db.read('SELECT COUNT(*) AS n FROM transfers WHERE kind=? AND status=?', (kind, status))
        else:
            _v0 = self._db.read('SELECT COUNT(*) AS n FROM transfers WHERE kind=?', (kind,))
        return int(_v0[0]['n']) if _v0 else 0

    def clear(self, kind: str, status: str | None=None) -> int:
        self._check_open()
        if status:
            return int(self._db.submit_write(lambda conn: conn.execute('DELETE FROM transfers WHERE kind=? AND status=?', (kind, status)).rowcount))
        return int(self._db.submit_write(lambda conn: conn.execute('DELETE FROM transfers WHERE kind=?', (kind,)).rowcount))

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
        if self._owns_db:
            self._db.close()

class DownloadCancelled(RuntimeError):
    pass

def download_range(url: str, dest: str | Path, *, opener=None, chunk_size: int=256 * 1024, on_progress=None, ssrf_allowlist=(), proxies: dict | None=None, config_get=None, cancel_event=None, resolve: bool | None=None) -> Path:
    from flow_studio.common.proxy_util import resolve_requests_proxies
    from flow_studio.common.ssrf_guard import SsrfBlockedError, validate_public_url
    proxies = resolve_requests_proxies(config_get, 'download', proxies)
    _v19 = bool(config_get('general.ssrf_proxy_remote_dns', False)) if callable(config_get) else False
    if resolve is not None:
        _v20 = bool(resolve)
    elif opener is not None:
        _v20 = False
    else:
        _v20 = not (bool(proxies) and _v19)
    validate_public_url(url, allowlist=ssrf_allowlist, resolve=_v20)
    if cancel_event is not None and cancel_event.is_set():
        raise DownloadCancelled('下载已取消，.part 保留可续传')
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    _v17 = dest.with_suffix(dest.suffix + '.part')
    _v7 = _v17.stat().st_size if _v17.exists() else 0
    _v12 = {'Range': f'bytes={_v7}-'} if _v7 else {}
    if opener is None:
        _v10 = bool(proxies) and any((str(proxy_url).lower().startswith(('socks5://', 'socks5h://', 'socks4://', 'socks4a://')) for proxy_url in proxies.values()))
        if _v10:

            def opener(u, h):
                import requests

                class _RequestsStreamBody:

                    def __init__(self, resp, csize: int):
                        self._resp = resp
                        self._csize = max(1024, int(csize))

                    def __iter__(self):
                        return self._resp.iter_content(chunk_size=self._csize)

                    def close(self) -> None:
                        self._resp.close()
                _v0 = requests.get(u, headers=h, proxies=dict(proxies), timeout=30, allow_redirects=False, stream=True)
                return (int(_v0.status_code), dict(_v0.headers), _RequestsStreamBody(_v0, chunk_size))
        else:

            def opener(u, h):
                import urllib.error
                import urllib.request

                class _NoRedirect(urllib.request.HTTPRedirectHandler):

                    def redirect_request(self, *args, **kwargs):
                        return None
                _v5 = urllib.request.Request(u, headers=h)
                _v2 = [_NoRedirect]
                if proxies:
                    for _v0, _v4 in proxies.items():
                        if not str(_v4).lower().startswith(('http://', 'https://')):
                            from flow_studio.common.proxy_util import ProxyError, mask_proxy
                            raise ProxyError(f'不支持的直链代理协议（{mask_proxy(str(_v4))}）')
                    _v2.append(urllib.request.ProxyHandler(dict(proxies)))
                _v3 = urllib.request.build_opener(*_v2)
                try:
                    _v6 = _v3.open(_v5, timeout=30)
                except urllib.error.HTTPError as _v1:
                    return (_v1.code, dict(_v1.headers or {}), _v1)
                return (_v6.status, dict(_v6.headers), _v6)
    from urllib.parse import urljoin

    def _close(obj) -> None:
        _v0 = getattr(obj, 'close', None)
        if callable(_v0):
            try:
                _v0()
            except Exception as _v1:
                _log.debug('关闭响应/会话失败（忽略）：%s', _v1)
    _v5 = url
    _v24, _v21, body = (0, {}, None)
    for _v13 in range(6):
        if cancel_event is not None and cancel_event.is_set():
            raise DownloadCancelled('下载已取消，.part 保留可续传')
        try:
            _v24, _v21, body = opener(_v5, dict(_v12))
        except Exception as _v6:
            _v3 = getattr(_v6, 'code', None) or getattr(_v6, 'status', None)
            if _v3 is None or int(_v3) < 300:
                raise
            _v24 = int(_v3)
            _v21 = dict(getattr(_v6, 'headers', None) or {})
            body = _v6
        _v24 = int(_v24)
        _v21 = dict(_v21 or {})
        if not 300 <= _v24 < 400:
            break
        _v14 = next((v for k, v in _v21.items() if str(k).lower() == 'location'), '')
        _close(body)
        if not _v14:
            raise IOError(f'直链返回重定向 HTTP {_v24} 但缺 Location，.part 已保留可重试')
        if _v13 >= 5:
            raise IOError('直链重定向次数过多（>5 跳），.part 已保留可重试')
        _v16 = urljoin(_v5, str(_v14))
        try:
            validate_public_url(_v16, allowlist=ssrf_allowlist, resolve=_v20)
        except SsrfBlockedError as _v6:
            raise IOError(f'直链重定向目标被 SSRF 策略拒绝：{_v6}') from _v6
        _v5 = _v16

    def _close_body():
        _close(body)
    if _v24 == 416:
        _close_body()
        _v4 = _v21.get('Content-Range') or _v21.get('content-range') or ''
        _v27 = _v4.rsplit('/', 1)[-1].strip()
        if _v7 and _v27.isdigit() and (int(_v27) == _v7):
            _v17.replace(dest)
            return dest
        raise IOError('直链续传范围不满足（416），.part 已保留，请删除 .part 后重试')
    if _v24 >= 400:
        _close_body()
        raise IOError(f'直链下载 HTTP {_v24}，.part 已保留可重试')
    _v0 = bool(_v7 and _v24 == 206)
    if _v0:
        _v4 = _v21.get('Content-Range') or _v21.get('content-range') or ''
        _v11 = _v4.split('-', 1)[0].replace('bytes', '').strip()
        if not _v11.isdigit():
            _close_body()
            raise IOError('直链续传返回 206 但缺 Content-Range，.part 已保留可重试')
        if int(_v11) != _v7:
            _close_body()
            raise IOError(f'直链续传范围错位 {_v4}，.part 已保留')
    _v22 = _v17.with_suffix('.part.restart') if _v7 and (not _v0) else None
    _v25 = _v22 or _v17
    _v15 = 'ab' if _v0 else 'wb'
    _v28 = _v7 if _v0 else 0
    chunk_size = max(1024, int(chunk_size))
    try:
        with open(_v25, _v15) as _v9:
            _v2 = iter(lambda: body.read(chunk_size), b'') if hasattr(body, 'read') else body
            for _v1 in _v2:
                if cancel_event is not None and cancel_event.is_set():
                    raise DownloadCancelled('下载已取消，.part 保留可续传')
                if not _v1:
                    continue
                for _v23 in range(0, len(_v1), chunk_size):
                    _v18 = _v1[_v23:_v23 + chunk_size]
                    _v9.write(_v18)
                    _v28 += len(_v18)
                    if on_progress:
                        on_progress(_v28)
    except BaseException:
        if _v22 is not None:
            _v22.unlink(missing_ok=True)
        raise
    finally:
        _close_body()
    _v26 = _v21.get('Content-Length') or _v21.get('content-length')
    if _v26 is not None:
        _v8 = int(_v26) + (_v7 if _v0 else 0)
        if _v28 != _v8:
            if _v22 is not None:
                _v22.unlink(missing_ok=True)
            raise IOError(f'下载不完整：{_v28}/{_v8} 字节，.part 已保留可续传')
    _v25.replace(dest)
    if _v22 is not None:
        _v17.unlink(missing_ok=True)
    return dest
