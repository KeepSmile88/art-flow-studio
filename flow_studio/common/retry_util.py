#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import random
import re
import time
_PATTERNS = [('rate_limit', re.compile('429|rate.?limit|too many|quota|限流|频率|冷却', re.I)), ('auth', re.compile('401|403|unauthorized|forbidden|登录|密码|验证码|captcha|permission|invalid_grant', re.I)), ('timeout', re.compile('timed? ?out|超时|deadline', re.I)), ('network', re.compile('connection|network|dns|ssl|proxy|连接|网络|reset|eof|503|502|504|backend error', re.I)), ('page_changed', re.compile('selector|element.*not|locator|页面|找不到元素|strict mode', re.I)), ('database', re.compile('sqlite|database|locked|数据库', re.I)), ('subprocess', re.compile('exit code|returncode|子进程|yt-dlp|ffmpeg.*error', re.I)), ('io', re.compile('permission denied|no such file|disk|ioerror|oserror|文件|目录|空间', re.I))]
RETRYABLE = {'network', 'timeout', 'rate_limit', 'subprocess', 'database', 'unknown'}

def classify_error(error) -> str:
    _v2 = f'{type(error).__name__}: {error}' if isinstance(error, BaseException) else str(error)
    for _v0, _v1 in _PATTERNS:
        if _v1.search(_v2):
            return _v0
    if isinstance(error, (TimeoutError,)):
        return 'timeout'
    if isinstance(error, (ConnectionError,)):
        return 'network'
    if isinstance(error, OSError):
        return 'io'
    return 'unknown'

def backoff_delay(attempt: int, base: float=1.0, cap: float=60.0, kind: str='network', jitter: float=0.3, rng: random.Random | None=None) -> float:
    _v1 = 4.0 if kind == 'rate_limit' else 1.0
    _v0 = min(cap, base * _v1 * 2 ** (attempt - 1))
    if jitter > 0:
        _v2 = rng or random
        _v0 *= 1.0 + _v2.uniform(-jitter, jitter)
    return max(0.0, min(cap * (1 + jitter), _v0))

def retry_call(fn, max_attempts: int=4, base: float=1.0, cap: float=60.0, max_total_sec: float=300.0, on_retry=None, sleep=time.sleep, rng=None, retryable: set | None=None):
    retryable = retryable if retryable is not None else RETRYABLE
    _v5 = time.monotonic()
    _v4 = None
    for _v0 in range(1, max_attempts + 1):
        try:
            return fn()
        except Exception as _v2:
            _v4 = _v2
            _v3 = classify_error(_v2)
            if _v3 not in retryable or _v0 >= max_attempts:
                raise
            _v1 = backoff_delay(_v0, base, cap, _v3, rng=rng)
            if time.monotonic() - _v5 + _v1 > max_total_sec:
                raise
            if on_retry:
                on_retry(_v0, _v3, _v1, _v2)
            sleep(_v1)
    raise _v4
