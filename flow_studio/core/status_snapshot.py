#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import time
from datetime import datetime
STATUS_STYLE = {'idle': ('空闲', '#9e9e9e'), 'busy': ('运行中', '#2e9e5b'), 'cooldown': ('冷却', '#3d7bd9'), 'rate_limited': ('限流', '#e67e22'), 'error': ('异常', '#c62828'), 'logged_out': ('掉线', '#7e57c2'), 'unusable': ('不能用', '#616161')}

def mask_email(email: str) -> str:
    if not email or '@' not in email:
        return email or ''
    _v1, _v0 = email.split('@', 1)
    _v2 = _v1[:2] if len(_v1) > 2 else _v1[:1]
    return f'{_v2}***@{_v0}'

def fmt_duration(sec: float) -> str:
    sec = max(0, int(sec))
    if sec < 60:
        return f'{sec}秒'
    if sec < 3600:
        return f'{sec // 60}分{sec % 60:02d}秒'
    return f'{sec // 3600}时{sec % 3600 // 60:02d}分'

def global_metrics(tasks, accounts, now: float | None=None) -> dict:
    now = time.time() if now is None else now
    today = datetime.fromtimestamp(now).date()
    _v7 = sum((1 for _v10 in tasks if _v10.state == 'PENDING'))
    _v8 = sum((1 for _v10 in tasks if _v10.state in ('RUNNING', 'GENERATED', 'DOWNLOADED', 'SPLIT', 'QC_PENDING')))
    _v3 = sum((1 for _v10 in tasks if _v10.state == 'APPROVED'))
    _v5 = sum((1 for _v10 in tasks if _v10.state == 'FAILED'))
    _v11 = sum((1 for _v10 in tasks if _v10.state == 'APPROVED' and _v10.finished_at and (datetime.fromtimestamp(_v10.finished_at).date() == today)))
    _v6 = _v3 + _v5
    _v9 = _v3 / _v6 * 100 if _v6 else None
    _v4 = [_v10.finished_at - _v10.started_at for _v10 in tasks if _v10.started_at and _v10.finished_at and (_v10.finished_at > _v10.started_at)]
    _v1 = sum(_v4) / len(_v4) if _v4 else None
    _v0 = sum((1 for a in accounts if a.logged_in and a.status in ('idle', 'cooldown') and (now >= a.cooldown_until)))
    _v2 = sum((1 for a in accounts if a.status in ('cooldown', 'rate_limited') and a.cooldown_until > now))
    return {'pending': _v7, 'running': _v8, 'done': _v3, 'failed': _v5, 'today_done': _v11, 'success_rate': _v9, 'avg_sec': _v1, 'available_accounts': _v0, 'cooling_accounts': _v2, 'total_accounts': len(accounts)}

def account_card(account, tasks, session=None, live_stage: dict | None=None, now: float | None=None, *, plugin_connected: bool=False) -> dict:
    now = now or time.time()
    live_stage = live_stage or {}
    _v2 = None
    for _v9 in tasks:
        if _v9.account_id == account.id and _v9.platform == account.platform and (_v9.state in ('RUNNING', 'GENERATED', 'DOWNLOADED', 'SPLIT', 'QC_PENDING')):
            _v2 = _v9
            break
    _v4, _v0 = STATUS_STYLE.get(account.status, (account.status, '#9e9e9e'))
    _v7 = ''
    _v3 = None
    _v10 = ''
    if _v2 is not None:
        _v7 = live_stage.get(_v2.id) or (getattr(session, 'current_stage', '') if session else '') or _v2.stage
        _v8 = _v2.started_at or (getattr(session, 'task_started_at', 0) if session else 0)
        _v3 = now - _v8 if _v8 else None
        _v10 = f'{_v2.product_name}/{_v2.segment_name}'
        if _v2.copy > 1:
            _v10 += f'#{_v2.copy}'
    _v1 = account.cooldown_until - now if account.cooldown_until > now else 0
    _v5 = ''
    if getattr(account, 'buckets', False):
        _v5 = f'错峰 {account.offpeak_left}/{account.offpeak_daily} 条'
        if account.daily_login_points:
            _v5 += f' · 登录分 {account.daily_login_balance:.0f}'
        if account.plan:
            _v5 += f' · {account.plan}'
    _v6 = account.refresh_at - now if getattr(account, 'refresh_at', 0) > now else 0
    return {'key': f'{account.platform}/{account.id}', 'platform': account.platform, 'source': getattr(account, 'source', 'managed'), 'source_label': getattr(account, 'source_label', '自养账号'), 'account_id': account.id, 'title': getattr(account, 'display_title', '') or account.label or account.id, 'browser_display': account.attached_browser_display() if hasattr(account, 'attached_browser_display') else '', 'email_masked': mask_email(account.email), 'status': account.status, 'status_label': _v4, 'status_color': _v0, 'task_label': _v10, 'stage': _v7, 'elapsed_sec': _v3, 'points': account.points, 'quota_text': _v5, 'offpeak_left': getattr(account, 'offpeak_left', 0), 'offpeak_daily': getattr(account, 'offpeak_daily', 0), 'daily_login_balance': getattr(account, 'daily_login_balance', 0.0), 'plan': getattr(account, 'plan', ''), 'reset_left_sec': _v6, 'cooldown_left_sec': _v1, 'success': account.success_count, 'fail': account.fail_count, 'visible': bool(getattr(session, 'visible', False)) if session else True if plugin_connected else None, 'screenshot': getattr(session, 'last_screenshot', '') if session else '', 'note': account.note}
