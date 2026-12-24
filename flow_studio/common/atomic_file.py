#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
_log = logging.getLogger('flow_studio.atomic_file')
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()
_REPLACE_BUDGET_SEC = 2.0
_RETRYABLE_WINERRORS = {5, 32, 33}

def path_lock(path: str | Path) -> threading.RLock:
    _v0 = os.path.normcase(str(Path(path).expanduser().resolve()))
    with _LOCKS_GUARD:
        _v1 = _LOCKS.get(_v0)
        if _v1 is None:
            _v1 = threading.RLock()
            _LOCKS[_v0] = _v1
        return _v1

def _retry_sharing_violation(op, what: str, budget: float=_REPLACE_BUDGET_SEC) -> None:
    _v0 = time.monotonic() + budget
    _v1 = 0.01
    while True:
        try:
            op()
            return
        except PermissionError:
            if time.monotonic() >= _v0:
                raise
        except OSError as _v2:
            if getattr(_v2, 'winerror', None) not in _RETRYABLE_WINERRORS or time.monotonic() >= _v0:
                raise
        _log.debug('文件被占用，退避重试 %s', what)
        time.sleep(_v1)
        _v1 = min(_v1 * 2, 0.2)

def _replace_with_retry(tmp: Path, dest: Path) -> None:
    _retry_sharing_violation(lambda: os.replace(tmp, dest), str(dest))

def replace_with_retry(tmp: str | Path, dest: str | Path) -> None:
    _replace_with_retry(Path(tmp), Path(dest))

def rename_with_retry(src: str | Path, dest: str | Path) -> None:
    src, dest = (Path(src), Path(dest))
    _retry_sharing_violation(lambda: src.rename(dest), str(src))

def _has_inflight_tmp(dest: Path) -> bool:
    try:
        _v0 = dest.parent
        if not _v0.is_dir():
            return False
        prefix = dest.name + '.'
        return any((entry.name.startswith(prefix) and entry.name.endswith('.tmp') for entry in os.scandir(_v0)))
    except OSError:
        return False

def read_json_dict(path: str | Path) -> dict:
    import stat as stat_mod
    _v3 = Path(path)
    with path_lock(_v3):
        _v1 = time.monotonic() + _REPLACE_BUDGET_SEC
        _v2 = 0.005
        _v5 = 0
        while True:
            try:
                _v7 = _v3.stat()
                if stat_mod.S_ISDIR(_v7.st_mode):
                    return {}
                _v0 = json.loads(_v3.read_text(encoding='utf-8'))
                return _v0 if isinstance(_v0, dict) else {}
            except IsADirectoryError:
                return {}
            except FileNotFoundError:
                _v5 += 1
                try:
                    _v6 = _v3.parent.is_dir()
                except OSError:
                    _v6 = False
                if not _v6 or time.monotonic() >= _v1:
                    return {}
                if _v5 > 2 and (not _has_inflight_tmp(_v3)):
                    return {}
            except ValueError as _v4:
                _log.warning('台账 JSON 损坏，按空台账重建 %s：%s', _v3, _v4)
                return {}
            except PermissionError:
                if time.monotonic() >= _v1:
                    raise
            except OSError as _v4:
                if getattr(_v4, 'winerror', None) not in _RETRYABLE_WINERRORS or time.monotonic() >= _v1:
                    raise
            _log.debug('台账读取被占用或替换在途，退避重试 %s', _v3)
            time.sleep(_v2)
            _v2 = min(_v2 * 2, 0.2)

def atomic_write_text(path: str | Path, text: str) -> None:
    _v0 = Path(path)
    with path_lock(_v0):
        _v0.parent.mkdir(parents=True, exist_ok=True)
        _v2, _v5 = tempfile.mkstemp(prefix=_v0.name + '.', suffix='.tmp', dir=str(_v0.parent))
        _v4 = Path(_v5)
        try:
            with os.fdopen(_v2, 'w', encoding='utf-8') as _v3:
                _v3.write(text)
                _v3.flush()
                os.fsync(_v3.fileno())
            _replace_with_retry(_v4, _v0)
        finally:
            try:
                _v4.unlink(missing_ok=True)
            except OSError as _v1:
                _log.debug('原子写 tmp 清理失败 %s：%s', _v4, _v1)

def atomic_write_json(path: str | Path, data) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2))
