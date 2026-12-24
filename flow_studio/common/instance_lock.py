#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import sys
from pathlib import Path

def instance_lock_path(data_dir: str | Path) -> Path:
    return Path(data_dir) / '.instance.lock'

class InstanceLock:

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._fh = None

    def try_acquire(self) -> bool:
        if self._fh is not None:
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        _v0 = open(self.path, 'a+b')
        try:
            if sys.platform.startswith('win'):
                import msvcrt
                _v0.seek(0)
                msvcrt.locking(_v0.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(_v0.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            _v0.close()
            return False
        self._fh = _v0
        return True

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            if sys.platform.startswith('win'):
                import msvcrt
                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        self._fh.close()
        self._fh = None
