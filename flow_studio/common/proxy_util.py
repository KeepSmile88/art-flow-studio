#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import hashlib
import re
from urllib.parse import quote, unquote, urlparse
_CRED_SCHEME_RE = re.compile('(://[^/\\s:@]+):[^/\\s@]+@')
_CRED_BARE_RE = re.compile('(?<![\\w./-])([^\\s/:@]+):[^\\s/@]+@(?=[^\\s/@]+:\\d+(?:[/?#\\s]|$))')

def redact_proxy_text(text: str) -> str:
    _v0 = _CRED_SCHEME_RE.sub('\\1:•••@', str(text or ''))
    return _CRED_BARE_RE.sub('\\1:•••@', _v0)

class ProxyError(RuntimeError):
    pass

def parse_proxy(url: str) -> dict:
    url = (url or '').strip()
    if not url:
        raise ProxyError('代理地址为空')
    if '://' not in url:
        url = 'http://' + url
    _v1 = urlparse(url)
    if _v1.scheme not in ('http', 'https', 'socks5', 'socks5h', 'socks4', 'socks4a'):
        raise ProxyError(f'不支持的代理协议：{_v1.scheme}')
    try:
        _v2 = _v1.port
    except ValueError as _v0:
        raise ProxyError(f'代理端口不合法：{redact_proxy_text(url)}') from _v0
    if not _v1.hostname or not _v2:
        raise ProxyError(f'代理地址缺少主机/端口：{redact_proxy_text(url)}')
    return {'scheme': _v1.scheme, 'host': _v1.hostname, 'port': _v2, 'username': unquote(_v1.username or ''), 'password': unquote(_v1.password or '')}

def _hostport(host: str, port) -> str:
    _v0 = str(host or '')
    if ':' in _v0 and (not _v0.startswith('[')):
        _v0 = f'[{_v0}]'
    return f'{_v0}:{port}'

def proxy_url(parsed: dict, with_auth: bool=True) -> str:
    _v0 = ''
    if with_auth and parsed.get('username'):
        _v0 = quote(parsed['username'], safe='')
        if parsed.get('password'):
            _v0 += ':' + quote(parsed['password'], safe='')
        _v0 += '@'
    return f"{parsed['scheme']}://{_v0}{_hostport(parsed['host'], parsed['port'])}"

def mask_proxy(url: str) -> str:
    try:
        _v0 = parse_proxy(url)
    except ProxyError:
        return redact_proxy_text(url)
    if _v0['password']:
        _v0 = dict(_v0, password='•••')
        return proxy_url(_v0).replace('%E2%80%A2', '•')
    return proxy_url(_v0)

def proxy_server_arg(url: str) -> str:
    _v0 = parse_proxy(url)
    if _v0['scheme'] == 'socks5h':
        _v0 = dict(_v0, scheme='socks5')
    elif _v0['scheme'] == 'socks4a':
        _v0 = dict(_v0, scheme='socks4')
    return proxy_url(_v0, with_auth=False)

def _normalize_requests_proxy_url(url: str) -> str:
    _v1 = str(url or '').strip()
    if not _v1:
        return ''
    _v0 = parse_proxy(_v1)
    if _v0['scheme'] == 'socks5':
        _v0 = dict(_v0, scheme='socks5h')
    elif _v0['scheme'] == 'socks4':
        _v0 = dict(_v0, scheme='socks4a')
    return proxy_url(_v0)

def requests_proxies(proxy: str | dict | None) -> dict | None:
    if proxy is None:
        return None
    if isinstance(proxy, dict):
        if not proxy:
            return {}
        return {_v0: _normalize_requests_proxy_url(_v3) if isinstance(_v3, str) and _v3.strip() else _v3 for _v0, _v3 in proxy.items()}
    _v2 = str(proxy or '').strip()
    if not _v2:
        return None
    _v1 = _normalize_requests_proxy_url(_v2)
    return {'http': _v1, 'https': _v1}

def resolve_requests_proxies(config_get=None, account_key: str='', proxies: dict | None=None):
    if proxies is not None:
        return requests_proxies(proxies)
    if config_get is not None:
        return ProxyResolver(config_get).requests_proxies(account_key)
    return None

class ProxyResolver:

    def __init__(self, config_get):
        self._get = config_get

    @property
    def mode(self) -> str:
        return str(self._get('proxy.mode', 'none') or 'none').lower()

    @property
    def allow_fallback(self) -> bool:
        return bool(self._get('proxy.allow_fallback', False))

    def for_account(self, account_key: str='', profile_proxy: str='') -> str | None:
        if profile_proxy:
            return proxy_url(parse_proxy(profile_proxy))
        _v1 = self.mode
        if _v1 == 'none':
            return None
        if _v1 == 'global':
            _v3 = str(self._get('proxy.url', '') or '')
            if not _v3:
                raise ProxyError('全局代理模式但未配置 proxy.url')
            return proxy_url(parse_proxy(_v3))
        if _v1 == 'ports':
            _v2 = self._get('proxy.ports', []) or []
            if not _v2:
                raise ProxyError('按端口代理模式但未配置 proxy.ports')
            _v0 = hashlib.sha256(account_key.encode()).hexdigest()
            _v3 = str(_v2[int(_v0[:8], 16) % len(_v2)])
            return proxy_url(parse_proxy(_v3))
        raise ProxyError(f'未知代理模式：{_v1}')

    def playwright_proxy(self, account_key: str='', profile_proxy: str='') -> dict | None:
        _v3 = self.for_account(account_key, profile_proxy)
        if not _v3:
            return None
        _v0 = parse_proxy(_v3)
        if _v0['scheme'] == 'socks5h':
            _v2 = 'socks5'
        elif _v0['scheme'] == 'socks4a':
            _v2 = 'socks4'
        else:
            _v2 = _v0['scheme']
        _v1 = {'server': f"{_v2}://{_hostport(_v0['host'], _v0['port'])}"}
        if _v0['username']:
            _v1['username'] = _v0['username']
            _v1['password'] = _v0['password']
        return _v1

    def requests_proxies(self, account_key: str='') -> dict | None:
        _v0 = self.for_account(account_key)
        return requests_proxies(_v0) if _v0 else None

    def ytdlp_args(self, account_key: str='') -> list[str]:
        _v0 = self.for_account(account_key)
        return ['--proxy', _v0] if _v0 else []

    def check_or_raise(self, account_key: str='', tester=None) -> str | None:
        _v1 = self.for_account(account_key)
        if not _v1:
            return None
        _v0, _v2 = (tester or test_proxy)(_v1)
        if not _v0:
            if self.allow_fallback:
                return None
            raise ProxyError(f'代理不可用（{mask_proxy(_v1)}）：{_v2}。已阻止直连以防 IP 泄漏（proxy.allow_fallback 可改）')
        return _v1

def test_proxy(url: str, timeout: float=8.0) -> tuple[bool, str]:
    import requests
    try:
        _v1 = requests.get('https://www.google.com/generate_204', proxies=requests_proxies(url), timeout=timeout)
        return (_v1.status_code < 500, f'HTTP {_v1.status_code}')
    except Exception as _v0:
        return (False, str(_v0)[:160])
