#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import os
import threading
from enum import IntEnum

class LockRank(IntEnum):
    PIPELINE = 5
    CLAIM = 10
    ENGINE_DEDUCT = 15
    ENGINE_BATCH_CMD = 16
    COND = 20
    LEDGER = 30
    POOL = 40
    CONTROL = 45
    VAULT = 50
    CONFIG = 60
    APPDB = 70
    BROWSER = 80
    MISC = 90

class LockOrderError(RuntimeError):
    pass
_debug = os.environ.get('FLOW_STUDIO_LOCK_DEBUG') == '1'
_local = threading.local()

def set_lock_debug(enabled: bool) -> None:
    global _debug
    _debug = bool(enabled)

def lock_debug_enabled() -> bool:
    return _debug

def _stack() -> list:
    _v0 = getattr(_local, 'stack', None)
    if _v0 is None:
        _v0 = _local.stack = []
    return _v0

class OrderedLock:

    def __init__(self, name: str, rank: LockRank, rlock: bool=False, condition: bool=False):
        self.name = name
        self.rank = LockRank(rank)
        self._raw = threading.RLock() if rlock or condition else threading.Lock()
        self._cond = threading.Condition(self._raw) if condition else None
        self._reentrant = bool(rlock or condition)

    def _check_order(self) -> None:
        _v1 = _stack()
        if any((e[2] == id(self) for e in _v1)):
            if self._reentrant:
                return
            raise LockOrderError(f'死锁：非 RLock {self.name}({int(self.rank)}) 同线程重入获取，必然自死锁')
        if not _debug:
            return
        if _v1 and self.rank <= max((e[0] for e in _v1)):
            _v0 = ' → '.join((f'{n}({r})' for r, n, _ in _v1))
            raise LockOrderError(f'锁序违规：持 {_v0} 时获取 {self.name}({int(self.rank)})，嵌套等级必须递增（见 common/lock_order.py 锁序表）')

    def acquire(self, blocking: bool=True, timeout: float=-1) -> bool:
        self._check_order()
        if timeout is None or timeout < 0:
            _v0 = self._raw.acquire(blocking)
        else:
            _v0 = self._raw.acquire(blocking, timeout)
        if _v0:
            _stack().append((int(self.rank), self.name, id(self)))
        return _v0

    def release(self) -> None:
        self._raw.release()
        _v1 = _stack()
        for _v0 in range(len(_v1) - 1, -1, -1):
            if _v1[_v0][2] == id(self):
                del _v1[_v0]
                break

    def locked(self) -> bool:
        return self._raw.locked() if hasattr(self._raw, 'locked') else False

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()
        return False

    def wait(self, timeout: float | None=None) -> bool:
        if self._cond is None:
            raise RuntimeError(f'{self.name} 不是 Condition 锁')
        _v3 = _stack()
        if _debug and any((_v0[2] != id(self) and _v0[0] > int(self.rank) for _v0 in _v3)):
            _v1 = ' → '.join((f'{n}({r})' for r, n, _ in _v3))
            raise LockOrderError(f'锁序违规：持 {_v1} 时 {self.name}({int(self.rank)}) wait() 不是栈顶，会带着下级锁睡眠构成逆序死锁')
        _v2 = list(_v3)
        _local.stack = [_v0 for _v0 in _v3 if _v0[2] != id(self)]
        try:
            return self._cond.wait(timeout)
        finally:
            _local.stack = _v2

    def notify(self, n: int=1) -> None:
        if self._cond is None:
            raise RuntimeError(f'{self.name} 不是 Condition 锁')
        self._cond.notify(n)

    def notify_all(self) -> None:
        if self._cond is None:
            raise RuntimeError(f'{self.name} 不是 Condition 锁')
        self._cond.notify_all()
