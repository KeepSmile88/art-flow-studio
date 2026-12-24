#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import logging
import queue
import threading
_log = logging.getLogger('flow_studio.daemon_pool')

class _DaemonPool:

    def __init__(self, max_threads: int=32, idle_timeout: float=15.0):
        self._max = max(1, int(max_threads))
        self._idle_timeout = idle_timeout
        self._queue: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._capacity = 1
        self._total = 0
        self._idle = 0
        self._shutdown = False

    def ensure_capacity(self, n: int) -> None:
        with self._lock:
            self._capacity = max(self._capacity, min(self._max, max(1, int(n))))

    def set_capacity(self, n: int) -> None:
        with self._lock:
            self._capacity = min(self._max, max(1, int(n)))

    @property
    def max_threads(self) -> int:
        return self._max

    @property
    def capacity(self) -> int:
        with self._lock:
            return self._capacity

    def stats(self) -> dict:
        with self._lock:
            return {'capacity': self._capacity, 'threads': self._total, 'idle': self._idle, 'queued': self._queue.qsize()}

    def submit(self, fn, *args) -> None:
        with self._lock:
            if self._shutdown:
                raise RuntimeError('任务引擎已停机，拒绝新派发')
            self._queue.put((fn, args))
            if self._queue.qsize() > self._idle and self._total < self._capacity:
                self._total += 1
                threading.Thread(target=self._worker, daemon=True, name='task-worker').start()

    def _worker(self) -> None:
        while True:
            with self._lock:
                if self._total > self._capacity and self._queue.empty():
                    self._total -= 1
                    return
                self._idle += 1
            try:
                _v2 = self._queue.get(timeout=self._idle_timeout)
            except queue.Empty:
                with self._lock:
                    self._idle -= 1
                    if self._queue.empty():
                        self._total -= 1
                        return
                continue
            with self._lock:
                self._idle -= 1
            if _v2 is None:
                with self._lock:
                    self._total -= 1
                return
            _v1, _v0 = _v2
            try:
                _v1(*_v0)
            except Exception:
                _log.exception('守护线程池工作函数异常（已兜底）')

    def shutdown(self) -> None:
        with self._lock:
            if self._shutdown:
                return
            self._shutdown = True
            for _ in range(self._total):
                self._queue.put(None)
