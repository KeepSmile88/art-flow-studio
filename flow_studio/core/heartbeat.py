#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import random
import re
STATE_OK = '正常'
STATE_UNFOCUSED = '失焦'
STATE_WOKEN = '已唤醒'
STATE_HUMANIZED = '拟人浏览'
STATE_ANOMALY = '异常'
STATE_LOGGED_OUT = '掉线'
STATE_RISK = '风控页'
STATE_STALE = '心跳超时'
STATE_DISABLED = '已关闭'
_RISK_RE = re.compile('captcha|recaptcha|verify you are human|人机验证|验证码|unusual traffic|异常流量|rate.?limit|too many requests|请求过于频繁', re.I)
_LOGIN_RE = re.compile('session expired|sign in to continue|登录已过期|请重新登录', re.I)

def next_delay(interval_sec: float, jitter_sec: float, rng: random.Random | None=None) -> float:
    _v1 = float(interval_sec or 0)
    if _v1 <= 0:
        return 0.0
    _v2 = max(0.0, float(jitter_sec or 0))
    _v3 = rng or random
    _v0 = _v1 + _v3.uniform(-_v2, _v2)
    return max(5.0, _v0)

def classify_probe(probe: dict | None) -> tuple[str, str]:
    if not probe or probe.get('error'):
        return (STATE_ANOMALY, str((probe or {}).get('error') or '页面无响应/标签已关闭'))
    _v0 = f"{probe.get('title', '')} {probe.get('text_sample', '')}"
    if _RISK_RE.search(_v0):
        return (STATE_RISK, '页面出现验证码/限流风控信号')
    if _LOGIN_RE.search(_v0):
        return (STATE_LOGGED_OUT, '页面提示登录过期')
    if probe.get('visibility') == 'hidden' or probe.get('has_focus') is False:
        return (STATE_UNFOCUSED, '标签隐藏或窗口失焦（可能被节流）')
    return (STATE_OK, '页面响应正常')

def plan_actions(probe: dict | None, *, busy: bool=False, taken_over: bool=False, wake: bool=True, humanize: bool=True, rng: random.Random | None=None) -> list[dict]:
    _v5, _v0 = classify_probe(probe)
    if _v5 in (STATE_ANOMALY, STATE_LOGGED_OUT, STATE_RISK):
        return [{'action': 'alert', 'state': _v5}]
    _v4 = rng or random
    _v1: list[dict] = []
    _v3 = (probe or {}).get('visibility') == 'hidden'
    if _v5 == STATE_UNFOCUSED and wake:
        if not busy or _v3:
            _v1.append({'action': 'wake', 'hold_sec': round(_v4.uniform(0.8, 1.6), 2)})
    if busy or taken_over or (not humanize):
        return _v1
    _v2 = str((probe or {}).get('active_tag') or '').lower()
    if _v2 in ('input', 'textarea', 'select') or (probe or {}).get('active_editable'):
        return _v1
    _v1.extend(humanize_plan(_v4))
    return _v1

def humanize_plan(rng: random.Random | None=None) -> list[dict]:
    _v2 = rng or random
    _v1: list[dict] = []
    _v3, _v4 = (_v2.randint(200, 900), _v2.randint(150, 600))
    _v1.append({'action': 'mouse_move', 'x': _v3, 'y': _v4, 'steps': _v2.randint(8, 20)})
    for _ in range(_v2.randint(1, 3)):
        _v0 = 1 if _v2.random() < 0.65 else -1
        _v1.append({'action': 'scroll', 'dy': _v0 * _v2.randint(120, 420)})
        _v1.append({'action': 'pause', 'sec': round(_v2.uniform(0.6, 2.2), 2)})
        _v3 = max(60, min(1200, _v3 + _v2.randint(-260, 260)))
        _v4 = max(60, min(800, _v4 + _v2.randint(-180, 180)))
        _v1.append({'action': 'mouse_move', 'x': _v3, 'y': _v4, 'steps': _v2.randint(6, 18)})
    return _v1
