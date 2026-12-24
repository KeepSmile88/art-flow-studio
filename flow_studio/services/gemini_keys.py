#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import threading
import time

class GeminiKeyPool:

    def __init__(self, vault, cooldown_sec: float=300):
        self.vault = vault
        self.cooldown_sec = cooldown_sec
        self._lock = threading.Lock()
        self._idx = 0
        self._cooling: dict[str, float] = {}

    def add_key(self, name: str, api_key: str) -> None:
        self.vault.set_credential(f'gemini/{name}', {'api_key': api_key})

    def delete_key(self, name: str) -> bool:
        with self._lock:
            self._cooling.pop(name, None)
        _v0 = getattr(self.vault, 'delete_credential', None)
        return bool(_v0(f'gemini/{name}')) if callable(_v0) else False

    def _prune_cooling(self, now: float | None=None) -> None:
        now = time.time() if now is None else now
        _v0 = [_v1 for _v1, _v3 in self._cooling.items() if _v3 <= now]
        for _v2 in _v0:
            del self._cooling[_v2]

    def names(self) -> list[str]:
        if not getattr(self.vault, 'unlocked', False):
            return []
        return [_v0.split('/', 1)[1] for _v0 in self.vault.keys() if _v0.startswith('gemini/')]

    def next_key(self) -> tuple[str, str] | None:
        with self._lock:
            _v3 = time.time()
            self._prune_cooling(_v3)
            _v2 = self.names()
            if not _v2:
                return None
            for _ in range(len(_v2)):
                _v1 = _v2[self._idx % len(_v2)]
                self._idx += 1
                if self._cooling.get(_v1, 0) <= _v3:
                    _v0 = self.vault.get_credential(f'gemini/{_v1}')
                    if _v0:
                        return (_v1, _v0['api_key'])
            return None

    def mark_failed(self, name: str) -> None:
        with self._lock:
            self._prune_cooling()
            self._cooling[name] = time.time() + self.cooldown_sec
