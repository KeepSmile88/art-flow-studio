#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import copy
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

def file_fingerprint(path: str | Path) -> tuple[str, int, int] | None:
    try:
        _v0 = Path(path).expanduser().resolve()
        _v1 = _v0.stat()
    except OSError:
        return None
    if _v1.st_size <= 0:
        return None
    return (str(_v0), int(_v1.st_size), int(_v1.st_mtime_ns))

def files_fingerprint(paths: list[str | Path]) -> tuple[tuple[str, int, int], ...] | None:
    _v2: list[tuple[str, int, int]] = []
    for _v1 in paths:
        _v0 = file_fingerprint(_v1)
        if _v0 is None:
            return None
        _v2.append(_v0)
    return tuple(_v2)

class TtlLruCache:

    def __init__(self, max_entries: int=256, default_ttl_sec: float=300.0):
        self.max_entries = max(1, int(max_entries))
        self.default_ttl_sec = max(0.0, float(default_ttl_sec))
        self._lock = threading.RLock()
        self._store: OrderedDict[Any, tuple[float, Any]] = OrderedDict()
        self._hits = 0
        self._misses = 0
        self._evictions = 0

    def get(self, key: Any, *, clone: bool=True) -> tuple[bool, Any]:
        _v2 = time.monotonic()
        with self._lock:
            _v0 = self._store.get(key)
            if _v0 is None:
                self._misses += 1
                return (False, None)
            _v1, _v3 = _v0
            if _v2 >= _v1:
                self._store.pop(key, None)
                self._misses += 1
                return (False, None)
            self._store.move_to_end(key)
            self._hits += 1
            return (True, copy.deepcopy(_v3) if clone else _v3)

    def set(self, key: Any, value: Any, *, ttl_sec: float | None=None, clone: bool=True) -> None:
        _v2 = self.default_ttl_sec if ttl_sec is None else float(ttl_sec)
        if _v2 <= 0:
            return
        _v0 = time.monotonic() + _v2
        _v1 = copy.deepcopy(value) if clone else value
        with self._lock:
            if key in self._store:
                self._store.pop(key, None)
            self._store[key] = (_v0, _v1)
            while len(self._store) > self.max_entries:
                self._store.popitem(last=False)
                self._evictions += 1

    def invalidate(self, prefix: str='') -> int:
        with self._lock:
            if not prefix:
                _v0 = len(self._store)
                self._store.clear()
                return _v0
            _v3 = []
            for _v2 in self._store:
                _v1 = _v2[0] if isinstance(_v2, tuple) and _v2 else _v2
                if str(_v1).startswith(prefix):
                    _v3.append(_v2)
            for _v2 in _v3:
                self._store.pop(_v2, None)
            return len(_v3)

    def clear(self) -> int:
        with self._lock:
            _v0 = len(self._store)
            self._store.clear()
            self._hits = 0
            self._misses = 0
            self._evictions = 0
            return _v0

    def stats(self) -> dict[str, Any]:
        with self._lock:
            _v1 = self._hits + self._misses
            _v0 = round(self._hits / _v1 * 100.0, 1) if _v1 > 0 else 0.0
            return {'entries': len(self._store), 'max_entries': self.max_entries, 'default_ttl_sec': self.default_ttl_sec, 'hits': self._hits, 'misses': self._misses, 'evictions': self._evictions, 'hit_rate_pct': _v0}
