#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import csv
import io
import re

def gviz_url(sheet_link: str, sheet_name: str='') -> str:
    _v0 = re.search('docs\\.google\\.com/spreadsheets/d/([\\w-]+)', sheet_link or '')
    if not _v0:
        raise ValueError('不是有效的 Google Sheets 链接')
    _v1 = f'https://docs.google.com/spreadsheets/d/{_v0.group(1)}/gviz/tq?tqx=out:csv'
    if sheet_name:
        from urllib.parse import quote
        _v1 += f'&sheet={quote(sheet_name)}'
    return _v1

def parse_prompts_csv(text: str, column: int=0, skip_header: bool=True) -> list[str]:
    _v2 = list(csv.reader(io.StringIO(text or '')))
    if skip_header and _v2:
        _v2 = _v2[1:]
    _v0 = []
    for _v1 in _v2:
        if column < len(_v1) and _v1[column].strip():
            _v0.append(_v1[column].strip())
    return _v0

def parse_rows_csv(text: str) -> list[list[str]]:
    return [_v0 for _v0 in csv.reader(io.StringIO(text or '')) if any((c.strip() for c in _v0))]

def _fetch_csv_text(sheet_link: str, sheet_name: str='', proxies: dict | None=None, config_get=None) -> str:
    import requests
    from flow_studio.common.proxy_util import resolve_requests_proxies
    _v5 = requests.get(gviz_url(sheet_link, sheet_name), timeout=30, proxies=resolve_requests_proxies(config_get, 'sheets', proxies))
    _v5.raise_for_status()
    _v2 = getattr(_v5, 'url', '') or ''
    _v0 = ''
    _v4 = getattr(_v5, 'headers', None) or {}
    try:
        _v0 = str(_v4.get('Content-Type', '') or '')
    except AttributeError:
        _v0 = ''
    _v5.encoding = 'utf-8'
    _v6 = _v5.text or ''
    from urllib.parse import urlparse
    _v3 = _v6.lstrip()[:512].lower()
    _v1 = (urlparse(_v2).hostname or '').lower()
    if _v1 == 'accounts.google.com' or 'text/html' in _v0.lower() or _v3.startswith(('<!doctype html', '<html')):
        raise ValueError('Google Sheets 未授权：该表不是公开/链接共享，返回了登录页而非 CSV。请把表设为「知道链接的任何人可查看」后重试')
    return _v6

def fetch_rows(sheet_link: str, sheet_name: str='', proxies: dict | None=None, config_get=None) -> list[list[str]]:
    return parse_rows_csv(_fetch_csv_text(sheet_link, sheet_name, proxies=proxies, config_get=config_get))

def fetch_prompts(sheet_link: str, sheet_name: str='', column: int=0, proxies: dict | None=None, config_get=None) -> list[str]:
    return parse_prompts_csv(_fetch_csv_text(sheet_link, sheet_name, proxies=proxies, config_get=config_get), column=column)
