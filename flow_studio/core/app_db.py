#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import concurrent.futures
import json
import logging
import queue
import sqlite3
import threading
import time
from pathlib import Path
from flow_studio.common.lock_order import LockRank, OrderedLock
_log = logging.getLogger('flow_studio.app_db')
SCHEMA = "\nCREATE TABLE IF NOT EXISTS tasks (\n    id TEXT PRIMARY KEY, platform TEXT, batch_id TEXT, batch_name TEXT,\n    state TEXT, account_id TEXT, cost INTEGER DEFAULT 0,\n    created_at REAL, updated_at REAL, payload TEXT NOT NULL);\nCREATE INDEX IF NOT EXISTS idx_tasks_state ON tasks(state);\nCREATE INDEX IF NOT EXISTS idx_tasks_batch ON tasks(batch_id);\nCREATE TABLE IF NOT EXISTS accounts (\n    platform TEXT NOT NULL, id TEXT NOT NULL, email TEXT DEFAULT '',\n    status TEXT DEFAULT '', points REAL DEFAULT 0,\n    payload TEXT NOT NULL, PRIMARY KEY (platform, id));\nCREATE TABLE IF NOT EXISTS points_ledger (\n    seq INTEGER PRIMARY KEY AUTOINCREMENT, platform TEXT, account_id TEXT,\n    delta REAL, reason TEXT, balance_after REAL, created_at REAL);\nCREATE TABLE IF NOT EXISTS uploads (\n    user_id TEXT NOT NULL, local_path TEXT NOT NULL,\n    size INTEGER NOT NULL, mtime REAL NOT NULL,\n    sha256 TEXT DEFAULT '', drive_id TEXT DEFAULT '',\n    drive_parent TEXT DEFAULT '', status TEXT DEFAULT 'uploaded',\n    uploaded_at REAL DEFAULT 0,\n    PRIMARY KEY (user_id, local_path));\nCREATE TABLE IF NOT EXISTS naming_schemes (\n    name TEXT PRIMARY KEY, template TEXT NOT NULL);\nCREATE TABLE IF NOT EXISTS stats (\n    key TEXT PRIMARY KEY, value TEXT);\nCREATE TABLE IF NOT EXISTS secrets (\n    key TEXT PRIMARY KEY, ciphertext BLOB NOT NULL, updated_at REAL);\nCREATE TABLE IF NOT EXISTS account_tombstones (\n    platform TEXT NOT NULL, id TEXT NOT NULL, deleted_at REAL NOT NULL,\n    PRIMARY KEY (platform, id));\n"

class AppDB:

    def __init__(self, db_path: str | Path):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._queue: queue.Queue = queue.Queue()
        self._submit_lock = OrderedLock('appdb.submit', LockRank.APPDB)
        self._closed = False
        self._read_local = threading.local()
        self._read_conns: set[sqlite3.Connection] = set()
        self._read_conn_meta: dict[int, list] = {}
        self._read_conns_lock = threading.Lock()
        self._read_gate = threading.Condition()
        self._active_reads = 0
        self._ready = threading.Event()
        self._writer = threading.Thread(target=self._write_loop, daemon=True, name='app-db-writer')
        self._writer.start()
        self._ready.wait(timeout=10)
        self._submit(lambda conn: conn.executescript(SCHEMA)).result(timeout=10)

    def _connect(self, is_writer: bool=False) -> sqlite3.Connection:
        _v0 = sqlite3.connect(str(self.path), timeout=30, check_same_thread=False)
        try:
            _v0.row_factory = sqlite3.Row
            if is_writer:
                _v0.execute('PRAGMA journal_mode=WAL')
                _v0.execute('PRAGMA synchronous=NORMAL')
            else:
                _v0.execute('PRAGMA query_only=ON')
            _v0.execute('PRAGMA busy_timeout=30000')
        except BaseException:
            try:
                _v0.close()
            except Exception:
                pass
            raise
        return _v0

    def _write_loop(self) -> None:
        _v0 = self._connect(is_writer=True)
        self._ready.set()
        while True:
            _v4 = self._queue.get()
            if _v4 is None:
                break
            _v2, _v3 = _v4
            try:
                _v5 = _v2(_v0)
                _v0.commit()
                _v3.set_result(_v5)
            except Exception as _v1:
                _v0.rollback()
                _v3.set_exception(_v1)
        _v0.close()

    def _submit(self, fn):
        with self._submit_lock:
            if self._closed:
                raise RuntimeError('AppDB 已关闭，拒绝写入')
            _v0 = concurrent.futures.Future()
            self._queue.put((fn, _v0))
            return _v0

    def submit_write(self, fn, timeout: float=30):
        return self._submit(fn).result(timeout=timeout)

    def transaction(self, fn):
        return self.submit_write(fn)

    def close(self) -> None:
        with self._submit_lock:
            if self._closed:
                return
            self._closed = True
            self._queue.put(None)
        self._writer.join(timeout=5)
        with self._read_gate:
            _v2 = self._read_gate.wait_for(lambda: self._active_reads == 0, timeout=10)
        if not _v2:
            _log.warning('AppDB close 等待在途读超时，强制关闭读连接')
        with self._read_conns_lock:
            _v1 = list(self._read_conns)
            self._read_conns.clear()
            self._read_conn_meta.clear()
        for _v0 in _v1:
            try:
                _v0.close()
            except sqlite3.Error:
                _log.debug('关闭读连接失败', exc_info=True)
        self._read_local.conn = None
    _READ_CONN_PRUNE_AT = 32
    _READ_CONN_IDLE_SEC = 60.0

    def _prune_dead_read_conns_locked(self) -> None:
        _v0 = {_v11.ident for _v11 in threading.enumerate()}
        _v0.add(threading.get_ident())
        _v10 = time.monotonic()
        _v7 = self._READ_CONN_IDLE_SEC
        for _v3, _v9 in list(self._read_conn_meta.items()):
            _v5, _v2, _v8, _v1 = _v9
            if _v1 > 0:
                continue
            if _v5 not in _v0 or _v10 - _v8 > _v7:
                del self._read_conn_meta[_v3]
                self._read_conns.discard(_v2)
                try:
                    _v2.close()
                except sqlite3.Error:
                    _log.debug('回收读连接关闭失败', exc_info=True)
        _v4 = len(self._read_conn_meta) - self._READ_CONN_PRUNE_AT
        if _v4 > 0:
            _v6 = sorted((m for m in self._read_conn_meta.values() if m[3] == 0), key=lambda m: m[2])
            for _v9 in _v6[:_v4]:
                _v2 = _v9[1]
                self._read_conn_meta.pop(id(_v2), None)
                self._read_conns.discard(_v2)
                try:
                    _v2.close()
                except sqlite3.Error:
                    _log.debug('回收读连接关闭失败', exc_info=True)

    def _read_conn(self, mark_busy: bool=True) -> sqlite3.Connection:
        if self._closed:
            raise RuntimeError('AppDB 已关闭，拒绝读取')
        _v0 = getattr(self._read_local, 'conn', None)
        if _v0 is not None:
            with self._read_conns_lock:
                _v1 = self._read_conn_meta.get(id(_v0))
                if _v1 is not None and _v1[1] is _v0:
                    _v1[2] = time.monotonic()
                    if mark_busy:
                        _v1[3] += 1
                    return _v0
            try:
                _v0.execute('SELECT 1').fetchone()
            except sqlite3.Error:
                _v0 = None
                self._read_local.conn = None
            else:
                with self._read_conns_lock:
                    if self._closed:
                        _v0.close()
                        raise RuntimeError('AppDB 已关闭，拒绝读取')
                    self._read_conns.add(_v0)
                    self._read_conn_meta[id(_v0)] = [threading.get_ident(), _v0, time.monotonic(), 1 if mark_busy else 0]
                return _v0
        _v0 = self._connect(is_writer=False)
        _v0.isolation_level = None
        with self._read_conns_lock:
            if self._closed:
                _v0.close()
                raise RuntimeError('AppDB 已关闭，拒绝读取')
            self._prune_dead_read_conns_locked()
            _v2 = threading.get_ident()
            for _v3, _v1 in list(self._read_conn_meta.items()):
                if _v1[0] == _v2 and _v1[3] == 0:
                    del self._read_conn_meta[_v3]
                    self._read_conns.discard(_v1[1])
                    try:
                        _v1[1].close()
                    except sqlite3.Error:
                        _log.debug('关同 ident 旧读连接失败', exc_info=True)
            self._read_conns.add(_v0)
            self._read_conn_meta[id(_v0)] = [_v2, _v0, time.monotonic(), 1 if mark_busy else 0]
        self._read_local.conn = _v0
        return _v0

    def _release_read_conn(self, conn) -> None:
        with self._read_conns_lock:
            _v0 = self._read_conn_meta.get(id(conn))
            if _v0 is not None and _v0[1] is conn:
                _v0[3] = max(0, _v0[3] - 1)
                _v0[2] = time.monotonic()

    def _read(self, sql: str, args: tuple=()) -> list[dict]:
        with self._read_gate:
            if self._closed:
                raise RuntimeError('AppDB 已关闭，拒绝读取')
            self._active_reads += 1
        _v0 = None
        try:
            _v0 = self._read_conn(mark_busy=True)
            return [dict(_v1) for _v1 in _v0.execute(sql, args)]
        finally:
            if _v0 is not None:
                self._release_read_conn(_v0)
            with self._read_gate:
                self._active_reads -= 1
                if self._active_reads == 0:
                    self._read_gate.notify_all()

    def read(self, sql: str, args: tuple=()) -> list[dict]:
        return self._read(sql, args)

    def read_connection(self):
        import contextlib

        @contextlib.contextmanager
        def _ctx():
            with self._read_gate:
                if self._closed:
                    raise RuntimeError('AppDB 已关闭，拒绝读取')
                self._active_reads += 1
            _v0 = None
            try:
                _v0 = self._read_conn(mark_busy=True)
                yield _v0
            finally:
                if _v0 is not None:
                    self._release_read_conn(_v0)
                with self._read_gate:
                    self._active_reads -= 1
                    if self._active_reads == 0:
                        self._read_gate.notify_all()
        return _ctx()

    def upsert_tasks(self, tasks: list[dict]) -> None:

        def op(conn):
            for _v0 in tasks:
                conn.execute('INSERT INTO tasks (id, platform, batch_id, batch_name, state, account_id, cost, created_at, updated_at, payload) VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET platform=excluded.platform, batch_id=excluded.batch_id, batch_name=excluded.batch_name, state=excluded.state, account_id=excluded.account_id, cost=excluded.cost, updated_at=excluded.updated_at, payload=excluded.payload', (_v0['id'], _v0.get('platform', ''), _v0.get('batch_id', ''), _v0.get('batch_name', ''), _v0.get('state', ''), _v0.get('account_id', ''), _v0.get('cost', 0), _v0.get('created_at', 0), _v0.get('updated_at', 0), json.dumps(_v0, ensure_ascii=False)))
        self._submit(op).result(timeout=30)

    def load_tasks(self) -> list[dict]:
        _v1 = self._read('SELECT payload FROM tasks ORDER BY created_at')
        return [json.loads(_v0['payload']) for _v0 in _v1]

    def task_count(self) -> int:
        return self._read('SELECT COUNT(*) c FROM tasks')[0]['c']

    def upsert_accounts(self, accounts: list[dict]) -> None:

        def op(conn):
            for _v0 in accounts:
                conn.execute('INSERT INTO accounts (platform, id, email, status, points, payload) VALUES (?,?,?,?,?,?) ON CONFLICT(platform, id) DO UPDATE SET email=excluded.email, status=excluded.status, points=excluded.points, payload=excluded.payload', (_v0.get('platform', ''), _v0['id'], _v0.get('email', ''), _v0.get('status', ''), _v0.get('points', 0), json.dumps(_v0, ensure_ascii=False)))
                conn.execute('DELETE FROM account_tombstones WHERE platform=? AND id=?', (_v0.get('platform', ''), _v0['id']))
        self._submit(op).result(timeout=30)

    def load_accounts(self) -> list[dict]:
        _v1 = self._read('SELECT payload FROM accounts')
        return [json.loads(_v0['payload']) for _v0 in _v1]

    def delete_account(self, platform: str, account_id: str, deleted_at: float | None=None) -> None:
        stamp = float(deleted_at if deleted_at is not None else time.time())

        def op(conn):
            conn.execute('DELETE FROM accounts WHERE platform=? AND id=?', (platform, account_id))
            conn.execute('INSERT INTO account_tombstones (platform, id, deleted_at) VALUES (?,?,?) ON CONFLICT(platform, id) DO UPDATE SET deleted_at=excluded.deleted_at', (platform, account_id, stamp))
        self._submit(op).result(timeout=30)

    def load_account_tombstones(self) -> list[dict]:
        return self._read('SELECT platform, id, deleted_at FROM account_tombstones')

    def clear_account_tombstones(self, keys: list) -> None:
        if not keys:
            return

        def op(conn):
            for _v1, _v0 in keys:
                conn.execute('DELETE FROM account_tombstones WHERE platform=? AND id=?', (_v1, _v0))
        self._submit(op).result(timeout=30)

    def add_points_entry(self, platform: str, account_id: str, delta: float, reason: str, balance_after: float) -> None:
        self._submit(lambda conn: conn.execute('INSERT INTO points_ledger (platform, account_id, delta, reason, balance_after, created_at) VALUES (?,?,?,?,?,?)', (platform, account_id, delta, reason, balance_after, time.time()))).result(timeout=30)

    def points_entries(self, platform: str='', account_id: str='') -> list[dict]:
        _v1 = 'SELECT * FROM points_ledger'
        _v0: tuple = ()
        if platform and account_id:
            _v1 += ' WHERE platform=? AND account_id=?'
            _v0 = (platform, account_id)
        return self._read(_v1 + ' ORDER BY seq', _v0)

    def set_naming_scheme(self, name: str, template: str) -> None:
        self._submit(lambda conn: conn.execute('INSERT INTO naming_schemes (name, template) VALUES (?,?) ON CONFLICT(name) DO UPDATE SET template=excluded.template', (name, template))).result(timeout=30)

    def naming_schemes(self) -> dict:
        return {_v0['name']: _v0['template'] for _v0 in self._read('SELECT * FROM naming_schemes')}

    def set_stat(self, key: str, value) -> None:
        self._submit(lambda conn: conn.execute('INSERT INTO stats (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, json.dumps(value, ensure_ascii=False)))).result(timeout=30)

    def get_stat(self, key: str, default=None):
        _v0 = self._read('SELECT value FROM stats WHERE key=?', (key,))
        return json.loads(_v0[0]['value']) if _v0 else default

    def set_secret(self, key: str, plaintext: str, vault) -> None:
        ciphertext = vault.encrypt_field(plaintext, key=key)
        self._submit(lambda conn: conn.execute('INSERT INTO secrets (key, ciphertext, updated_at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET ciphertext=excluded.ciphertext, updated_at=excluded.updated_at', (key, ciphertext, time.time()))).result(timeout=30)

    def get_secret(self, key: str, vault) -> str | None:
        _v2 = self._read('SELECT ciphertext FROM secrets WHERE key=?', (key,))
        if not _v2:
            return None
        _v0 = _v2[0]['ciphertext']
        _v1 = vault.migrate_field(_v0, key)
        if _v1 is not None:
            self.set_secret_ciphertext(key, _v1)
            _v0 = _v1
        return vault.decrypt_field(_v0, key=key)

    def secret_keys(self) -> list[str]:
        return [_v0['key'] for _v0 in self._read('SELECT key FROM secrets ORDER BY key')]

    def secret_ciphertexts(self) -> dict:
        return {_v0['key']: bytes(_v0['ciphertext']) for _v0 in self._read('SELECT key, ciphertext FROM secrets ORDER BY key')}

    def set_secret_ciphertext(self, key: str, ciphertext: bytes) -> None:
        blob = bytes(ciphertext)
        self._submit(lambda conn: conn.execute('INSERT INTO secrets (key, ciphertext, updated_at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET ciphertext=excluded.ciphertext, updated_at=excluded.updated_at', (key, blob, time.time()))).result(timeout=30)

    def migrate_secrets(self, vault) -> int:
        _v2 = 0
        for _v1, _v0 in self.secret_ciphertexts().items():
            try:
                _v3 = vault.migrate_field(_v0, _v1)
            except Exception:
                logging.getLogger('flow_studio.app_db').warning('secrets 历史密文迁移失败：%s', _v1, exc_info=True)
                continue
            if _v3 is not None:
                self.set_secret_ciphertext(_v1, _v3)
                _v2 += 1
        return _v2
