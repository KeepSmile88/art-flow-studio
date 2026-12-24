#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import re
import threading
from datetime import datetime
from pathlib import Path
CATEGORIES = ('login', 'rate_limit', 'captcha', 'selector', 'network', 'download', 'qc', 'account', 'system', 'other')
_PATTERNS = [('captcha', re.compile('captcha|验证码|人机验证', re.I)), ('rate_limit', re.compile('rate.?limit|限流|too many|429|quota|额度', re.I)), ('login', re.compile('login|sign.?in|登录|掉线|密码|password', re.I)), ('selector', re.compile('selector|选择器|not found|找不到元素|timeout.*locator', re.I)), ('network', re.compile('network|连接|dns|ssl|proxy|timed? ?out', re.I)), ('download', re.compile('download|下载|expect_download', re.I)), ('qc', re.compile('\\bqc\\b|质检|审图', re.I)), ('account', re.compile('account|账号|冷却|cooldown', re.I))]
_SECRET_RE = re.compile('(password|passwd|pwd|secret|token|api[_-]?key|2fa|totp)\\s*[:=]\\s*\\S+', re.I)
_URL_CRED_RE = re.compile('(://[^/\\s:@]+):[^/\\s@]+@')
_AUTH_RE = re.compile('(authorization\\s*[:=]\\s*(?:bearer|basic)?\\s*)\\S+', re.I)

def classify(message: str) -> str:
    for _v0, _v1 in _PATTERNS:
        if _v1.search(message or ''):
            return _v0
    return 'other'

def redact(message: str) -> str:
    from flow_studio.common.proxy_util import redact_proxy_text
    _v0 = redact_proxy_text(message or '')
    _v0 = _URL_CRED_RE.sub('\\1:***@', _v0)
    _v0 = _AUTH_RE.sub('\\1***', _v0)
    return _SECRET_RE.sub('\\1=***', _v0)

class RunLog:

    def __init__(self, log_dir: str | Path, echo: bool=False):
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.echo = echo
        self._lock = threading.Lock()
        self._listeners = []
        self._recent: list[str] = []

    def add_listener(self, fn) -> None:
        with self._lock:
            self._listeners.append(fn)

    def log(self, level: str, what: str, why: str='', account: str='', task: str='') -> dict:
        _v7 = datetime.now()
        _v1 = {'time': _v7.strftime('%Y-%m-%d %H:%M:%S'), 'level': level, 'category': classify(f'{what} {why}') if level in ('WARN', 'ERROR') else 'other', 'account': account, 'task': task, 'what': redact(what), 'why': redact(why)}
        _v5 = f"[{_v1['time']}] [{level}]" + (f" [{_v1['category']}]" if level in ('WARN', 'ERROR') else '') + (f' acct={account}' if account else '') + (f' task={task}' if task else '') + f" {_v1['what']}" + (f" | {_v1['why']}" if why else '')
        with self._lock:
            _v8 = self.log_dir / f'run-{_v7:%Y-%m-%d}.log'
            with open(_v8, 'a', encoding='utf-8') as _v2:
                _v2.write(_v5 + '\n')
            self._recent = (self._recent + [_v5])[-20:]
            _v6 = list(self._listeners)
        if self.echo:
            print(_v5)
        try:
            import logging as _logging
            _v4 = {'INFO': _logging.INFO, 'WARN': _logging.WARNING, 'ERROR': _logging.ERROR}
            _v0 = _v5.split('] ', 1)[1] if '] ' in _v5 else _v5
            _logging.getLogger('flow_studio.run').log(_v4.get(level, _logging.INFO), '%s', _v0)
        except Exception:
            pass
        for _v3 in _v6:
            try:
                _v3(_v1)
            except Exception:
                pass
        return _v1

    def recent(self, n: int=5) -> list[str]:
        with self._lock:
            return self._recent[-n:]

    def info(self, what, why='', account='', task=''):
        return self.log('INFO', what, why, account, task)

    def warn(self, what, why='', account='', task=''):
        return self.log('WARN', what, why, account, task)

    def error(self, what, why='', account='', task=''):
        return self.log('ERROR', what, why, account, task)

    def __call__(self, what, why='', account='', task=''):
        text = str(what)
        _v0 = 'WARN' if any((k in text for k in ('失败', '兜底', '异常', '超时'))) else 'INFO'
        return self.log(_v0, text, why, account, task)
