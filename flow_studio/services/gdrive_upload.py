#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import hashlib
import json
import logging
import mimetypes
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
_log = logging.getLogger('flow_studio.gdrive_upload')
SCOPES = ['https://www.googleapis.com/auth/drive.file']
FOLDER_MIME = 'application/vnd.google-apps.folder'
DEFAULT_CHUNK = 8 * 1024 * 1024

class DriveError(RuntimeError):
    pass

class UploadDB:

    def __init__(self, db_path: str | Path, db=None):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._owns_db = db is None
        if db is None:
            from flow_studio.core.app_db import AppDB
            db = AppDB(self.path)
        self._db = db
        self._closed = False
        self._db.submit_write(self._init_schema)

    def _init_schema(self, conn) -> None:
        conn.execute("\n            CREATE TABLE IF NOT EXISTS uploads (\n                user_id TEXT NOT NULL,\n                local_path TEXT NOT NULL,\n                size INTEGER NOT NULL,\n                mtime REAL NOT NULL,\n                sha256 TEXT DEFAULT '',\n                drive_id TEXT DEFAULT '',\n                drive_parent TEXT DEFAULT '',\n                status TEXT DEFAULT 'uploaded',\n                uploaded_at REAL DEFAULT 0,\n                link TEXT DEFAULT '',        -- webViewLink 回传链接\n                PRIMARY KEY (user_id, local_path)\n            )")
        conn.execute('CREATE INDEX IF NOT EXISTS idx_uploads_status ON uploads(status)')
        _v0 = [_v1[1] for _v1 in conn.execute('PRAGMA table_info(uploads)')]
        if 'link' not in _v0:
            conn.execute("ALTER TABLE uploads ADD COLUMN link TEXT DEFAULT ''")

    def _check_open(self) -> None:
        if self._closed:
            raise RuntimeError('UploadDB 已关闭')

    def _write(self, fn):
        self._check_open()
        return self._db.submit_write(fn)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._owns_db:
            self._db.close()

    def upsert(self, user_id: str, local_path: str, size: int, mtime: float, sha256: str='', drive_id: str='', drive_parent: str='', status: str='uploaded', uploaded_at: float | None=None, link: str='') -> None:

        def op(conn):
            conn.execute("INSERT INTO uploads (user_id, local_path, size, mtime, sha256, drive_id, drive_parent, status, uploaded_at, link) VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id, local_path) DO UPDATE SET size=excluded.size, mtime=excluded.mtime, sha256=excluded.sha256, drive_id=excluded.drive_id, drive_parent=excluded.drive_parent, status=excluded.status, uploaded_at=excluded.uploaded_at, link=CASE WHEN excluded.link='' THEN uploads.link ELSE excluded.link END", (user_id, local_path, size, mtime, sha256, drive_id, drive_parent, status, uploaded_at if uploaded_at is not None else time.time(), link))
        self._write(op)

    def delete(self, user_id: str, local_path: str) -> None:
        self._write(lambda conn: conn.execute('DELETE FROM uploads WHERE user_id=? AND local_path=?', (user_id, local_path)))

    def get(self, user_id: str, local_path: str) -> dict | None:
        self._check_open()
        _v0 = self._db.read('SELECT * FROM uploads WHERE user_id=? AND local_path=?', (user_id, local_path))
        return _v0[0] if _v0 else None

    def count(self, user_id: str | None=None) -> int:
        self._check_open()
        if user_id:
            _v0 = self._db.read('SELECT COUNT(*) c FROM uploads WHERE user_id=?', (user_id,))
        else:
            _v0 = self._db.read('SELECT COUNT(*) c FROM uploads')
        return int(_v0[0]['c'])

    def list_recent(self, user_id: str | None=None, limit: int=100) -> list[dict]:
        self._check_open()
        _v1 = 'SELECT * FROM uploads'
        _v0: tuple = ()
        if user_id:
            _v1 += ' WHERE user_id=?'
            _v0 = (user_id,)
        _v1 += ' ORDER BY uploaded_at DESC LIMIT ?'
        return self._db.read(_v1, _v0 + (limit,))

def file_sha256(path: Path) -> str:
    _v1 = hashlib.sha256()
    with open(path, 'rb') as f:
        for _v0 in iter(lambda: f.read(1024 * 1024), b''):
            _v1.update(_v0)
    return _v1.hexdigest()

def scan_source_dirs(source_dirs: list[str | Path], recursive: bool=True) -> list[tuple[Path, Path]]:
    _v3: list[tuple[Path, Path]] = []
    for _v6 in source_dirs:
        _v5 = Path(_v6).expanduser()
        if not _v5.exists():
            raise DriveError(f'上传源目录不存在：{_v5}（源目录不自动创建，请确认路径后再上传，避免误传空目录）')
        if _v5.is_file():
            _v3.append((_v5, _v5.parent))
            continue
        if recursive:
            for dirpath, _v0, _v1 in os.walk(_v5):
                _v0[:] = sorted((d for d in _v0 if not (Path(dirpath) / d).is_symlink()))
                for _v2 in sorted(_v1):
                    _v4 = Path(dirpath) / _v2
                    if _v4.is_file() and (not _v4.is_symlink()):
                        _v3.append((_v4, _v5))
        else:
            for _v4 in sorted(_v5.iterdir()):
                if _v4.is_file() and (not _v4.is_symlink()):
                    _v3.append((_v4, _v5))
    return _v3

def refresh_credentials(creds, timeout: float=30, proxies: dict | None=None) -> None:
    from google.auth.transport.requests import Request
    _v0 = None
    if proxies:
        import requests
        _v0 = requests.Session()
        _v0.proxies.update(proxies)
    inner = Request(session=_v0)

    def _request(url, method='GET', body=None, headers=None, timeout=None, **kwargs):
        return inner(url, method=method, body=body, headers=headers, timeout=timeout if timeout is not None else timeout_default, **kwargs)
    timeout_default = timeout
    try:
        creds.refresh(_request)
    finally:
        if _v0 is not None:
            _v0.close()

class DriveUserManager:

    def __init__(self, data_dir: str | Path, vault=None, proxy_url: str='', config_get=None):
        self._proxy_url = proxy_url
        self._config_get = config_get
        self.root = Path(data_dir) / 'gdrive'
        self.clients_dir = self.root / 'clients'
        self.tokens_dir = self.root / 'tokens'
        for _v0 in (self.root, self.clients_dir, self.tokens_dir):
            _v0.mkdir(parents=True, exist_ok=True)
        self.registry_path = self.root / 'users.json'
        self._pending_delete_path = self.root / 'pending_vault_deletes.json'
        self.vault = vault
        self._lock = threading.RLock()
        self._creds_lock = threading.RLock()
        self._users: dict[str, dict] = {}
        if self.registry_path.exists():
            try:
                self._users = json.loads(self.registry_path.read_text(encoding='utf-8'))
            except (json.JSONDecodeError, OSError):
                self._users = {}

    def _resolved_proxy_url(self) -> str:
        if self._config_get is not None:
            from flow_studio.common.proxy_util import ProxyResolver
            return ProxyResolver(self._config_get).for_account('gdrive') or ''
        return self._proxy_url or ''

    def _requests_proxies(self) -> dict | None:
        _v0 = self._resolved_proxy_url()
        return {'http': _v0, 'https': _v0} if _v0 else None

    def _authorized_http(self, creds):
        import google_auth_httplib2
        import httplib2
        if getattr(httplib2, 'socks', None) is None:
            raise DriveError('已配置代理但缺 PySocks（socks 模块），Drive 出站已阻止以防直连泄漏真实 IP；请安装 PySocks>=1.7.1 后重试')
        from flow_studio.common.proxy_util import parse_proxy
        _v1 = parse_proxy(self._resolved_proxy_url())
        _v2 = 2 if _v1['scheme'].startswith('socks') else 3
        _v0 = httplib2.ProxyInfo(proxy_type=_v2, proxy_host=_v1['host'], proxy_port=_v1['port'], proxy_user=_v1['username'] or None, proxy_pass=_v1['password'] or None)
        return google_auth_httplib2.AuthorizedHttp(creds, http=httplib2.Http(proxy_info=_v0))

    def _save_registry(self) -> None:
        _v0 = self.registry_path.with_suffix('.json.tmp')
        _v0.write_text(json.dumps(self._users, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(_v0, self.registry_path)

    @staticmethod
    def _write_private(path: Path, text: str) -> None:
        path.write_text(text, encoding='utf-8')
        try:
            os.chmod(path, 384)
        except OSError:
            _log.debug('可预期异常已忽略（_write_private）', exc_info=True)
        if os.name == 'nt':
            import subprocess
            _v0 = os.environ.get('USERNAME', '')
            if _v0:
                try:
                    subprocess.run(['icacls', str(path), '/inheritance:r', '/grant:r', f'{_v0}:F'], capture_output=True, timeout=15, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                except (OSError, subprocess.SubprocessError):
                    _log.debug('icacls 收紧 ACL 失败', exc_info=True)

    def _save_client_json(self, user_id: str, data: dict) -> None:
        if self.vault is not None and self.vault.unlocked:
            self.vault.set_credential(f'gdrive_client/{user_id}', {'client_json': json.dumps(data, ensure_ascii=False)})
            (self.clients_dir / f'{user_id}.json').unlink(missing_ok=True)
        else:
            self._write_private(self.clients_dir / f'{user_id}.json', json.dumps(data, ensure_ascii=False))

    def _load_client_json(self, user_id: str) -> dict | None:
        _v2 = self.clients_dir / f'{user_id}.json'
        if _v2.is_file():
            try:
                _v1 = json.loads(_v2.read_text(encoding='utf-8'))
            except (json.JSONDecodeError, OSError):
                _v1 = None
            if _v1 is not None:
                if self.vault is not None and self.vault.unlocked:
                    self._save_client_json(user_id, _v1)
                return _v1
        if self.vault is not None and self.vault.unlocked:
            _v0 = self.vault.get_credential(f'gdrive_client/{user_id}')
            if _v0 and _v0.get('client_json'):
                try:
                    return json.loads(_v0['client_json'])
                except json.JSONDecodeError:
                    return None
        return None

    def import_client_json(self, client_json_path: str | Path, label: str='') -> dict:
        _v6 = Path(client_json_path)
        if not _v6.is_file():
            raise DriveError(f'客户端 JSON 不存在：{_v6}')
        try:
            _v1 = json.loads(_v6.read_text(encoding='utf-8'))
        except (json.JSONDecodeError, OSError) as _v2:
            raise DriveError(f'客户端 JSON 无法解析：{_v2}') from _v2
        _v4 = _v1.get('installed') or _v1.get('web') or {}
        _v0 = _v4.get('client_id', '')
        if not _v0:
            raise DriveError('客户端 JSON 缺少 installed.client_id，请从 Google Cloud Console 下载桌面应用凭据')
        with self._lock:
            _v8 = 'user_' + hashlib.sha256(_v0.encode()).hexdigest()[:10]
            _v5 = _v8 in self._pending_deletes()
            _v3 = self._users.get(_v8)
            if _v5 and self.vault is not None and self.vault.unlocked:
                self.vault.delete_credential(f'gdrive/{_v8}')
                self._cancel_pending_delete(_v8)
                _v5 = False
            self._save_client_json(_v8, _v1)
            if _v3 is not None:
                _v7 = dict(_v3)
                if label:
                    _v7['label'] = label
            else:
                _v7 = {'id': _v8, 'label': label or f'Drive 用户 {len(self._users) + 1}', 'client_id_masked': _v0[:8] + '****', 'email': '', 'authorized_at': 0}
            self._users[_v8] = _v7
            self._save_registry()
            return dict(_v7)

    def _pending_deletes(self) -> list[str]:
        with self._lock:
            try:
                _v0 = json.loads(self._pending_delete_path.read_text(encoding='utf-8'))
                return [str(_v1) for _v1 in _v0] if isinstance(_v0, list) else []
            except (OSError, json.JSONDecodeError):
                return []

    def _is_pending_delete(self, user_id: str) -> bool:
        _v1 = getattr(self, '_pending_deletes', None)
        _v0 = _v1() if callable(_v1) else _v1 or ()
        return user_id in _v0

    def _save_pending_deletes(self, user_ids: list[str]) -> None:
        with self._lock:
            if user_ids:
                self._pending_delete_path.write_text(json.dumps(sorted(set(user_ids)), ensure_ascii=False), encoding='utf-8')
            else:
                self._pending_delete_path.unlink(missing_ok=True)

    def _cancel_pending_delete(self, user_id: str) -> None:
        with self._lock:
            _v0 = self._pending_deletes()
            if user_id in _v0:
                self._save_pending_deletes([_v1 for _v1 in _v0 if _v1 != user_id])

    def purge_pending_deletes(self) -> int:
        with self._lock:
            return self._purge_pending_deletes_locked()

    def _purge_pending_deletes_locked(self) -> int:
        if self.vault is None or not self.vault.unlocked:
            return 0
        _v1 = self._pending_deletes()
        if not _v1:
            return 0
        _v3, _v2 = ([], 0)
        for _v6 in _v1:
            _v5 = self._users.get(_v6)
            if _v5 is not None:
                _v0 = self.clients_dir / f'{_v6}.json'
                if _v0.is_file():
                    try:
                        self._save_client_json(_v6, json.loads(_v0.read_text(encoding='utf-8')))
                    except (json.JSONDecodeError, OSError):
                        _log.warning('重导 client JSON 迁移失败：%s', _v6, exc_info=True)
            if _v5 is None:
                self.vault.delete_credential(f'gdrive/{_v6}')
                self.vault.delete_credential(f'gdrive_client/{_v6}')
                _v2 += 1
            elif float(_v5.get('authorized_at') or 0) > 0:
                _v4 = self.tokens_dir / f'{_v6}.json'
                if _v4.is_file():
                    self.vault.set_credential(f'gdrive/{_v6}', {'token_json': _v4.read_text(encoding='utf-8')})
                    _v4.unlink(missing_ok=True)
                else:
                    self.vault.delete_credential(f'gdrive/{_v6}')
                _v2 += 1
            else:
                self.vault.delete_credential(f'gdrive/{_v6}')
                _v2 += 1
        self._save_pending_deletes(_v3)
        return _v2

    def vault_locked(self) -> bool:
        return bool(self.vault is not None and getattr(self.vault, 'exists', True) and (not self.vault.unlocked))

    def list_users(self) -> list[dict]:
        with self._lock:
            self.purge_pending_deletes()
            return [dict(_v0, status=self.user_status(_v0['id']), vault_locked=self.vault_locked()) for _v0 in self._users.values()]

    def remove_user(self, user_id: str) -> bool:
        with self._lock:
            if user_id not in self._users:
                return False
            del self._users[user_id]
            self._save_registry()
            (self.clients_dir / f'{user_id}.json').unlink(missing_ok=True)
            (self.tokens_dir / f'{user_id}.json').unlink(missing_ok=True)
            if self.vault is not None and self.vault.unlocked:
                self.vault.delete_credential(f'gdrive/{user_id}')
                self.vault.delete_credential(f'gdrive_client/{user_id}')
            elif self.vault is not None:
                self._save_pending_deletes(self._pending_deletes() + [user_id])
            return True

    def _save_token(self, user_id: str, token_json: str) -> None:
        if self.vault is not None and self.vault.unlocked:
            self.vault.set_credential(f'gdrive/{user_id}', {'token_json': token_json})
            (self.tokens_dir / f'{user_id}.json').unlink(missing_ok=True)
        else:
            self._write_private(self.tokens_dir / f'{user_id}.json', token_json)

    def _load_token_json(self, user_id: str) -> str | None:
        with self._lock:
            self.purge_pending_deletes()
            if user_id in self._pending_deletes():
                _v2 = self._users.get(user_id) or {}
                if float(_v2.get('authorized_at') or 0) <= 0:
                    return None
                _v1 = self.tokens_dir / f'{user_id}.json'
                return _v1.read_text(encoding='utf-8') if _v1.is_file() else None
            if self.vault is not None and self.vault.unlocked:
                _v0 = self.vault.get_credential(f'gdrive/{user_id}')
                if _v0 and _v0.get('token_json'):
                    return _v0['token_json']
            _v1 = self.tokens_dir / f'{user_id}.json'
            if _v1.is_file():
                return _v1.read_text(encoding='utf-8')
            return None

    def user_status(self, user_id: str) -> str:
        self.purge_pending_deletes()
        _v3 = self._load_token_json(user_id)
        if not _v3:
            if self.vault_locked():
                return '保险库未解锁（解锁后查看授权状态）'
            return '未授权'
        try:
            _v0 = json.loads(_v3)
        except json.JSONDecodeError:
            return '未授权'
        _v2 = _v0.get('expiry') or ''
        if _v2:
            try:
                from datetime import datetime, timezone
                _v1 = datetime.fromisoformat(_v2.replace('Z', '+00:00'))
                if _v1 < datetime.now(timezone.utc):
                    return '已过期' if _v0.get('refresh_token') else '未授权'
            except ValueError:
                _log.debug('可预期异常已忽略（user_status）', exc_info=True)
        return '已授权'

    def authorize(self, user_id: str, flow_factory=None, open_browser: bool=True) -> dict:
        self.purge_pending_deletes()
        _v1 = self.clients_dir / f'{user_id}.json'
        _v0 = self._load_client_json(user_id)
        if _v0 is None:
            raise DriveError(f'用户 {user_id} 无客户端 JSON，请先导入')
        with self._lock:
            _v3 = self._users.get(user_id)
            if _v3 is None:
                raise KeyError(f'用户不存在或已被删除：{user_id}')
            _v8 = self._is_pending_delete(user_id)
        if flow_factory is None:
            from google_auth_oauthlib.flow import InstalledAppFlow
            _v4 = InstalledAppFlow.from_client_config(_v0, SCOPES)
        else:
            _v4 = flow_factory(str(_v1), SCOPES)
        _v5 = self._requests_proxies()
        if _v5:
            _v6 = getattr(_v4, 'oauth2session', None)
            if _v6 is not None:
                try:
                    _v6.proxies.update(_v5)
                except Exception:
                    _log.warning('OAuth session 代理设置失败，授权流量可能直连', exc_info=True)
        _v2 = _v4.run_local_server(port=0, open_browser=open_browser)
        _v7 = _v2.to_json()
        with self._lock:
            if user_id not in self._users or self._users.get(user_id) is not _v3 or (not _v8 and self._is_pending_delete(user_id)):
                raise KeyError(f'授权等待期间用户已被删除：{user_id}')
            self._save_token(user_id, _v7)
            if self.vault is not None and self.vault.unlocked:
                self._cancel_pending_delete(user_id)
            if _v1.is_file() and self.vault is not None and self.vault.unlocked:
                self._save_client_json(user_id, _v0)
            self._users[user_id]['authorized_at'] = time.time()
            self._save_registry()
        return {'id': user_id, 'status': self.user_status(user_id)}

    def credentials(self, user_id: str, creds_factory=None):
        self.purge_pending_deletes()
        _v1 = self._load_token_json(user_id)
        if not _v1:
            raise DriveError(f'用户 {user_id} 未授权，请先完成 Google 授权')
        if creds_factory is not None:
            return creds_factory(user_id, _v1)
        from google.oauth2.credentials import Credentials
        _v0 = Credentials.from_authorized_user_info(json.loads(_v1), SCOPES)
        if _v0.expired and _v0.refresh_token:
            refresh_credentials(_v0, timeout=30, proxies=self._requests_proxies())
            self._save_token(user_id, _v0.to_json())
        return _v0

    def service_factory(self, user_id: str, service_factory=None):

        def factory():
            with self._creds_lock:
                if service_factory is not None:
                    return service_factory(user_id)
                from googleapiclient.discovery import build
                _v0 = self.credentials(user_id)
                if self._resolved_proxy_url():
                    return build('drive', 'v3', http=self._authorized_http(_v0), cache_discovery=False)
                return build('drive', 'v3', credentials=_v0, cache_discovery=False)
        return factory

    def build_service(self, user_id: str, service_factory=None):
        _v0 = self.service_factory(user_id, service_factory)
        _v1 = _v0()
        try:
            _v1._service_factory_for_threads = _v0
        except Exception:
            pass
        return _v1

class DriveUploader:

    def __init__(self, db: UploadDB, log=None, concurrency: int=2, chunk_size: int=DEFAULT_CHUNK, hash_check: bool=False, changed_policy: str='overwrite', max_retries: int=3, media_factory=None, share_anyone: bool=False, service_factory=None):
        self.db = db
        self.log = log
        self.concurrency = max(1, min(8, concurrency))
        self.chunk_size = chunk_size
        self.hash_check = hash_check
        self.changed_policy = changed_policy
        self.max_retries = max_retries
        self.media_factory = media_factory
        self.share_anyone = share_anyone
        self.service_factory = service_factory
        self._folder_cache: dict[tuple[str, str], str] = {}
        self._folder_lock = threading.Lock()
        self._folder_key_locks: dict[tuple[str, str], threading.Lock] = {}

    @staticmethod
    def _escape_query_value(value: str) -> str:
        return str(value).replace('\\', '\\\\').replace("'", "\\'")

    def _find_folder(self, service, name: str, parent_id: str) -> str | None:
        _v3 = self._escape_query_value(name)
        _v4 = self._escape_query_value(parent_id)
        _v1 = f"name='{_v3}' and mimeType='{FOLDER_MIME}' and '{_v4}' in parents and trashed=false"
        _v2 = service.files().list(q=_v1, fields='files(id,name)', pageSize=10).execute()
        _v0 = _v2.get('files') or []
        return _v0[0]['id'] if _v0 else None

    def ensure_folder_path(self, service, user_id: str, folder: str) -> str:
        folder = (folder or '').strip()
        if folder in ('', 'root', '/'):
            return 'root'
        if '/' not in folder and len(folder) >= 20 and (' ' not in folder):
            return folder
        _v6 = 'root'
        _v8 = ''
        for _v7 in [_v5 for _v5 in folder.split('/') if _v5.strip()]:
            _v8 = f'{_v8}/{_v7}'
            _v3 = (user_id, _v8)
            with self._folder_lock:
                _v4 = self._folder_key_locks.setdefault(_v3, threading.Lock())
            with _v4:
                with self._folder_lock:
                    _v0 = self._folder_cache.get(_v3)
                if _v0:
                    _v6 = _v0
                    continue
                _v2 = self._find_folder(service, _v7, _v6)
                if not _v2:
                    _v1 = service.files().create(body={'name': _v7, 'mimeType': FOLDER_MIME, 'parents': [_v6]}, fields='id').execute()
                    _v2 = _v1['id']
                with self._folder_lock:
                    self._folder_cache[_v3] = _v2
                _v6 = _v2
        return _v6

    def expected_parent_id(self, service, user_id: str, item: dict, target_folder: str) -> str:
        _v1: Path = item['path']
        _v2 = _v1.parent.relative_to(item['root']) if _v1.parent != item['root'] else Path('.')
        _v0 = self.ensure_folder_path(service, user_id, target_folder)
        if str(_v2) != '.':
            return self.ensure_subpath(service, user_id, _v0, _v2.parts)
        return _v0

    def ensure_subpath(self, service, user_id: str, base_id: str, parts: list[str] | tuple[str, ...]) -> str:
        _v6 = base_id
        _v8 = ''
        for _v7 in [_v5 for _v5 in parts if _v5 and _v5.strip() and (_v5 != '.')]:
            _v8 = f'{_v8}/{_v7}'
            _v3 = (user_id, f'{base_id}::{_v8}')
            with self._folder_lock:
                _v4 = self._folder_key_locks.setdefault(_v3, threading.Lock())
            with _v4:
                with self._folder_lock:
                    _v0 = self._folder_cache.get(_v3)
                if _v0:
                    _v6 = _v0
                    continue
                _v2 = self._find_folder(service, _v7, _v6)
                if not _v2:
                    _v1 = service.files().create(body={'name': _v7, 'mimeType': FOLDER_MIME, 'parents': [_v6]}, fields='id').execute()
                    _v2 = _v1['id']
                with self._folder_lock:
                    self._folder_cache[_v3] = _v2
                _v6 = _v2
        return _v6

    def plan(self, user_id: str, files: list[tuple[Path, Path]]) -> list[dict]:
        _v3 = []
        for _v2, _v5 in files:
            _v6 = _v2.stat()
            _v4 = self.db.get(user_id, str(_v2))
            _v1 = ''
            _v0, _v7 = ('upload', '新文件')
            if _v4 and _v4['status'] == 'uploaded' and _v4['drive_id']:
                if _v4['size'] == _v6.st_size and abs(_v4['mtime'] - _v6.st_mtime) < 1e-06:
                    _v0, _v7 = ('skip', '未变化（大小/mtime 一致）')
                elif self.hash_check:
                    _v1 = file_sha256(_v2)
                    if _v4['sha256'] and _v4['sha256'] == _v1:
                        _v0, _v7 = ('skip', '未变化（sha256 一致）')
                    else:
                        _v7 = '内容变化'
                else:
                    _v7 = '大小/mtime 变化'
            if self.hash_check and (not _v1) and (_v0 == 'upload'):
                _v1 = file_sha256(_v2)
            _v3.append({'path': _v2, 'root': _v5, 'size': _v6.st_size, 'mtime': _v6.st_mtime, 'sha256': _v1, 'action': _v0, 'why': _v7, 'record': _v4})
        return _v3

    def _make_media(self, path: Path):
        if self.media_factory is not None:
            return self.media_factory(str(path), self.chunk_size)
        from googleapiclient.http import MediaFileUpload
        _v0 = mimetypes.guess_type(str(path))[0] or 'application/octet-stream'
        return MediaFileUpload(str(path), mimetype=_v0, resumable=True, chunksize=self.chunk_size)

    def _upload_one(self, service, user_id: str, item: dict, target_folder: str, on_progress=None, on_progress_detail=None, cancel_event: threading.Event | None=None) -> dict:
        _v12: Path = item['path']
        if cancel_event is not None and cancel_event.is_set():
            return {'path': str(_v12), 'ok': False, 'error': '已取消', 'action': 'cancelled'}
        _v11 = self.expected_parent_id(service, user_id, item, target_folder)
        _v14 = item.get('record') or {}
        _v10 = _v14.get('drive_id') if self.changed_policy == 'overwrite' else ''
        if _v10 and _v14.get('drive_parent') and (_v14.get('drive_parent') != _v11):
            _v10 = ''
        _v7 = ''
        _v19 = False
        _v5 = False
        _v16 = None
        _v17 = None
        _v1 = ''
        _v8 = ''
        _v0 = 0
        while _v0 < self.max_retries:
            if cancel_event is not None and cancel_event.is_set():
                return {'path': str(_v12), 'ok': False, 'error': '已取消', 'action': 'cancelled'}
            _v0 += 1
            _v13 = 'upload'
            try:
                if _v17 is None:
                    if _v16 is None:
                        _v9 = self._make_media(_v12)
                        if _v10:
                            _v16 = service.files().update(fileId=_v10, media_body=_v9, fields='id,name,size,webViewLink,webContentLink')
                        else:
                            _v16 = service.files().create(body={'name': _v12.name, 'parents': [_v11]}, media_body=_v9, fields='id,name,size,webViewLink,webContentLink')
                    _v21 = time.monotonic()
                    while _v17 is None:
                        if cancel_event is not None and cancel_event.is_set():
                            return {'path': str(_v12), 'ok': False, 'error': '已取消', 'action': 'cancelled'}
                        _v22, _v17 = _v16.next_chunk()
                        if _v22 is not None:
                            _v6 = _v22.progress()
                            if on_progress:
                                on_progress(_v12, _v6)
                            if on_progress_detail:
                                _v18 = int(item['size'] * _v6)
                                _v3 = max(0.001, time.monotonic() - _v21)
                                _v20 = _v18 / _v3
                                _v4 = (item['size'] - _v18) / _v20 if _v20 > 0 else 0
                                on_progress_detail({'path': str(_v12), 'fraction': _v6, 'sent_bytes': _v18, 'total_bytes': item['size'], 'speed_bps': _v20, 'eta_sec': _v4, 'state': 'uploading'})
                    if _v17.get('id'):
                        _v1 = _v17['id']
                        _v10 = _v1
                    _v15 = _v17.get('size')
                    if _v15 is not None and int(_v15) != int(item['size']):
                        raise RuntimeError(f"Drive 产物校验失败：远端大小 {_v15} ≠ 本地 {item['size']}")
                    _v1 = _v17['id']
                    _v8 = _v17.get('webViewLink') or _v17.get('webContentLink') or f'https://drive.google.com/file/d/{_v1}/view'
                    self.db.upsert(user_id, str(_v12), item['size'], item['mtime'], item['sha256'], _v1, _v11, 'uploaded', link=_v8)
                _v13 = 'share'
                if self.share_anyone and (not _v19):
                    service.permissions().create(fileId=_v1, body={'type': 'anyone', 'role': 'reader'}, fields='id').execute()
                    _v19 = True
                _v13 = 'record'
                self.db.upsert(user_id, str(_v12), item['size'], item['mtime'], item['sha256'], _v1, _v11, 'uploaded', link=_v8)
                if on_progress:
                    on_progress(_v12, 1.0)
                if on_progress_detail:
                    on_progress_detail({'path': str(_v12), 'fraction': 1.0, 'sent_bytes': item['size'], 'total_bytes': item['size'], 'speed_bps': 0, 'eta_sec': 0, 'state': 'done', 'link': _v8})
                return {'path': str(_v12), 'ok': True, 'drive_id': _v1, 'link': _v8, 'action': 'uploaded'}
            except Exception as _v2:
                _v22 = getattr(getattr(_v2, 'resp', None), 'status', None)
                if _v13 == 'upload' and _v17 is None and _v10 and (not _v5) and (_v22 == 404):
                    _v10 = ''
                    _v16 = None
                    _v5 = True
                    _v0 -= 1
                    continue
                _v7 = str(_v2)
                if self.log:
                    self.log.warn('Drive 上传重试', f'第{_v0}次 {_v12.name}: {_v7[:160]}')
                if _v0 < self.max_retries:
                    time.sleep(min(2 ** _v0, 8) * 0.1 if os.environ.get('FLOW_STUDIO_TEST') else min(2 ** _v0, 30))
        self.db.upsert(user_id, str(_v12), item['size'], item['mtime'], item['sha256'], _v1 or _v10 or _v14.get('drive_id', ''), _v11, 'failed', link=_v8)
        return {'path': str(_v12), 'ok': False, 'error': _v7, 'action': 'failed'}

    def upload_batch(self, service, user_id: str, source_dirs: list[str | Path], target_folder: str='', recursive: bool=True, on_progress=None, on_file_done=None, on_progress_detail=None, on_batch_progress=None, service_factory=None, cancel_event: threading.Event | None=None) -> dict:
        _v1 = scan_source_dirs(source_dirs, recursive=recursive)
        _v9 = self.plan(user_id, _v1)
        for _v6 in _v9:
            _v12 = _v6.get('record') or {}
            if _v6['action'] != 'skip' or not _v12.get('drive_parent'):
                continue
            try:
                _v19 = self.expected_parent_id(service, user_id, _v6, target_folder)
            except Exception:
                continue
            if _v19 and _v19 != _v12['drive_parent']:
                _v6['action'], _v6['why'] = ('upload', '目标文件夹变化/旧落点不一致')
        _v17 = [_v5 for _v5 in _v9 if _v5['action'] == 'upload']
        _v15 = [_v5 for _v5 in _v9 if _v5['action'] == 'skip']
        _v14 = [{'path': str(_v5['path']), 'ok': True, 'action': 'skipped', 'why': _v5['why'], 'drive_id': (_v5.get('record') or {}).get('drive_id', ''), 'link': (_v5.get('record') or {}).get('link', '')} for _v5 in _v15]
        _v18 = sum((_v5['size'] for _v5 in _v9))
        _v0 = sum((_v5['size'] for _v5 in _v15))
        if on_batch_progress:
            on_batch_progress({'files_done': len(_v15), 'files_total': len(_v9), 'bytes_done': _v0, 'bytes_total': _v18})
        if self.log:
            self.log.info(f'Drive 批量上传：共 {len(_v9)}，待传 {len(_v17)}，跳过 {len(_v15)}', f"用户 {user_id} → {target_folder or '根目录'}")
        if _v17:
            factory = service_factory or self.service_factory or getattr(service, '_service_factory_for_threads', None)
            thread_state = threading.local()
            shared_lock = threading.Lock()

            def run_one(item):
                if cancel_event is not None and cancel_event.is_set():
                    return {'path': str(item['path']), 'ok': False, 'error': '已取消', 'action': 'cancelled'}
                if factory is not None:
                    _v0 = getattr(thread_state, 'service', None)
                    if _v0 is None:
                        _v0 = factory()
                        thread_state.service = _v0
                    return self._upload_one(_v0, user_id, item, target_folder, on_progress, on_progress_detail, cancel_event=cancel_event)
                if self.concurrency > 1:
                    with shared_lock:
                        return self._upload_one(service, user_id, item, target_folder, on_progress, on_progress_detail, cancel_event=cancel_event)
                return self._upload_one(service, user_id, item, target_folder, on_progress, on_progress_detail, cancel_event=cancel_event)
            if factory is None and self.concurrency > 1 and self.log:
                self.log.warn('Drive 上传未提供 service_factory，串行使用同一 service 防 httplib2 线程不安全（并发降为 1）')
            with ThreadPoolExecutor(max_workers=self.concurrency, thread_name_prefix='gdrive-up') as _v10:
                _v4 = {_v10.submit(run_one, _v7): _v7 for _v7 in _v17}
                _v2 = len(_v15)
                for _v3 in as_completed(_v4):
                    _v7 = _v4[_v3]
                    if cancel_event is not None and cancel_event.is_set():
                        for _v8 in _v4:
                            if not _v8.done():
                                _v8.cancel()
                    if _v3.cancelled():
                        _v13 = {'path': str(_v7['path']), 'ok': False, 'error': '已取消', 'action': 'cancelled'}
                    else:
                        _v13 = _v3.result()
                    _v14.append(_v13)
                    _v2 += 1
                    _v0 += _v7['size'] if _v13['ok'] else 0
                    if on_batch_progress:
                        on_batch_progress({'files_done': _v2, 'files_total': len(_v9), 'bytes_done': _v0, 'bytes_total': _v18})
                    if on_file_done:
                        on_file_done(_v13)
        _v16 = {'total': len(_v9), 'uploaded': sum((1 for _v11 in _v14 if _v11['action'] == 'uploaded')), 'skipped': len(_v15), 'failed': sum((1 for _v11 in _v14 if _v11['action'] == 'failed')), 'cancelled': sum((1 for _v11 in _v14 if _v11['action'] == 'cancelled')), 'stopped': bool(cancel_event is not None and cancel_event.is_set()), 'results': _v14, 'links': [_v11['link'] for _v11 in _v14 if _v11.get('link')]}
        if self.log:
            self.log.info(f"Drive 上传完成：成功 {_v16['uploaded']}，跳过 {_v16['skipped']}，失败 {_v16['failed']}")
        return _v16
