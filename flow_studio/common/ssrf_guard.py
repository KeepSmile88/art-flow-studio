#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import ipaddress
import logging
import re
import socket
from urllib.parse import urlparse
_log = logging.getLogger('flow_studio.ssrf_guard')

class SsrfBlockedError(ValueError):
    pass

def _normalize_hostname(host: str) -> str | None:
    import unicodedata
    _v0 = unicodedata.normalize('NFKC', str(host or '')).strip().lower().rstrip('.')
    if not _v0 or ':' in _v0:
        return _v0 or None
    try:
        return _v0.encode('idna').decode('ascii').lower()
    except (UnicodeError, ValueError):
        return None

def parse_allowlist(raw) -> tuple[str, ...]:
    if not raw:
        return ()
    _v1 = raw.split(',') if isinstance(raw, str) else list(raw)
    _v2 = []
    for _v0 in _v1:
        _v3 = str(_v0).strip().lower().strip('[]').rstrip('.')
        if not _v3:
            continue
        if '/' in _v3:
            _v2.append(_v3)
            continue
        _v2.append(_normalize_hostname(_v3) or _v3)
    return tuple(_v2)

def allowlist_from_config(config_get) -> tuple[str, ...]:
    try:
        return parse_allowlist(config_get('general.ssrf_allowlist', []))
    except Exception:
        _log.debug('可预期异常回退默认值（allowlist_from_config）', exc_info=True)
        return ()

def _embedded_ipv4(ip) -> list:
    _v2 = []
    if not isinstance(ip, ipaddress.IPv6Address):
        return _v2
    for _v0 in ('ipv4_mapped', 'sixtofour'):
        _v5 = getattr(ip, _v0, None)
        if _v5 is not None:
            _v2.append(_v5)
    _v4 = getattr(ip, 'teredo', None)
    if _v4:
        _v2.extend(_v4)
    _v3 = int(ip)
    for _v1 in ('64:ff9b::/96', '64:ff9b:1::/48', '::/96', '::ffff:0:0:0/96'):
        if ip in ipaddress.ip_network(_v1):
            _v2.append(ipaddress.IPv4Address(_v3 & 4294967295))
            break
    return _v2
_EXPLICIT_BLOCKED = tuple((ipaddress.ip_network(n) for n in ('fec0::/10',)))
_FAKE_IP_NET = ipaddress.ip_network('198.18.0.0/15')
_CLOUD_METADATA_HOSTS = ('metadata.google.internal', 'metadata.goog', 'instance-data', 'metadata', 'metadata.tencentyun.com', 'metadata.azure.com')

def _is_fake_ip_gateway(ip) -> bool:
    return ip.version == 4 and ip in _FAKE_IP_NET and (int(ip) & 65535 <= 3)

def _local_ipv4_addresses() -> set:
    try:
        _v1, _v0, _v2 = socket.gethostbyname_ex(socket.gethostname())
        return set(_v2)
    except OSError:
        return set()

def _local_ipv6_addresses() -> set:
    _v2 = set()
    try:
        _v1 = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET6)
        for _v0 in _v1:
            _v3 = str(_v0[4][0]).split('%', 1)[0]
            try:
                _v2.add(str(ipaddress.IPv6Address(_v3)))
            except ValueError:
                continue
    except OSError:
        return set()
    return _v2

def _ip_blocked(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if any((ip in net for net in _EXPLICIT_BLOCKED if ip.version == net.version)):
        return True
    if not ip.is_global or ip.is_multicast or ip.is_unspecified:
        return True
    return any((not v4.is_global or v4.is_multicast or v4.is_unspecified for v4 in _embedded_ipv4(ip)))

def _parse_aton_part(text: str) -> int | None:
    if not text:
        return None
    try:
        if text.lower().startswith('0x'):
            return int(text, 16)
        if len(text) > 1 and text.startswith('0') and text.isdigit():
            return int(text, 8)
        if text.isdigit():
            return int(text, 10)
    except ValueError:
        return None
    return None

def _parse_nonstandard_ipv4(host: str):
    _v5 = host.rstrip('.')
    _v4 = _v5.split('.')
    if len(_v4) > 4:
        return None
    _v7 = [_parse_aton_part(_v3) for _v3 in _v4]
    if any((v is None for v in _v7)):
        import re
        if all((re.fullmatch('0[xX][0-9a-fA-F]+|\\d+', p) for p in _v4)):
            return False
        return None
    _v1 = [255, 255, 255, 255]
    if len(_v7) == 1:
        _v1 = [4294967295]
    elif len(_v7) == 2:
        _v1 = [255, 16777215]
    elif len(_v7) == 3:
        _v1 = [255, 255, 65535]
    if any((v > limit for v, limit in zip(_v7, _v1))):
        return False
    _v2 = _v7[-1]
    for _v0, _v6 in enumerate(_v7[:-1]):
        _v2 |= _v6 << 24 - 8 * _v0
    return ipaddress.IPv4Address(_v2)
_WILDCARD_DNS_SUFFIXES = ('nip.io', 'sslip.io', 'xip.io', 'traefik.me')
_LOOPBACK_SUFFIXES = ('localtest.me', 'lvh.me', 'vcap.me', 'localho.st')

def _wildcard_encoded_blocked(name: str) -> bool:
    _v9 = next((s for s in _WILDCARD_DNS_SUFFIXES if name == s or name.endswith('.' + s)), None)
    if _v9 is None:
        return False
    _v7 = name[:-len(_v9)].rstrip('.')
    if not _v7:
        return False
    _v3 = _v7.split('.')
    for _v2 in _v3:
        if re.fullmatch('[0-9a-f]{8}', _v2):
            if _ip_blocked(ipaddress.IPv4Address(int(_v2, 16))):
                return True
        if '-' in _v2:
            _v6 = _v2.split('-')
            for _v5 in _v6:
                if re.fullmatch('[0-9a-f]{8}', _v5) and _ip_blocked(ipaddress.IPv4Address(int(_v5, 16))):
                    return True
            if len(_v6) >= 4:
                _v10 = _v6[-4:]
                if all((re.fullmatch('[0-9a-f]{1,2}', _v5) for _v5 in _v10)) and any((c.isalpha() for _v5 in _v10 for c in _v5)):
                    _v4 = 0
                    for _v5 in _v10:
                        _v4 = _v4 << 8 | int(_v5, 16)
                    if _ip_blocked(ipaddress.IPv4Address(_v4)):
                        return True
            _v0 = _v2.replace('--', '::').replace('-', ':')
            try:
                _v1 = ipaddress.ip_address(_v0)
            except ValueError:
                _v1 = None
            if isinstance(_v1, ipaddress.IPv6Address) and _ip_blocked(_v1):
                return True
    for _v8 in range(len(_v3) - 3):
        _v10 = _v3[_v8:_v8 + 4]
        if all((re.fullmatch('[0-9a-f]{1,2}', _v5) for _v5 in _v10)) and any((c.isalpha() for _v5 in _v10 for c in _v5)):
            _v4 = 0
            for _v5 in _v10:
                _v4 = _v4 << 8 | int(_v5, 16)
            if _ip_blocked(ipaddress.IPv4Address(_v4)):
                return True
    return False

def _is_local_hostname(host: str) -> bool:
    name = host.lower().rstrip('.')
    if name == 'localhost' or name.endswith('.localhost') or name.endswith('.local') or (name == 'localdomain') or name.endswith('.localdomain'):
        return True
    if any((name == s or name.endswith('.' + s) for s in _LOOPBACK_SUFFIXES)):
        return True
    if any((name == m or name.endswith('.' + m) for m in _CLOUD_METADATA_HOSTS)):
        return True
    if _wildcard_encoded_blocked(name):
        return True
    _v5 = name.split('.')
    if all((_v4.isdigit() for _v4 in _v5)):
        return False
    for _v7 in range(len(_v5)):
        for _v0 in (4, 3, 2, 1):
            if _v7 + _v0 >= len(_v5):
                continue
            _v8 = _v5[_v7:_v7 + _v0]
            if _v0 < 4:
                _v2 = _parse_aton_part(_v8[0])
                if _v2 is None:
                    continue
                _v3 = _v8[0].lower().startswith('0x')
                if not _v3 and _v2 not in (0, 10, 100, 127, 169, 172, 192, 198) and (not (_v0 == 1 and _v2 >= 1 << 24)):
                    continue
            _v6 = _parse_nonstandard_ipv4('.'.join(_v8))
            if _v6 and _ip_blocked(_v6):
                return True
    for _v4 in _v5:
        _v1 = _v4.split('-')
        for _v7 in range(len(_v1) - 3):
            _v6 = _parse_nonstandard_ipv4('.'.join(_v1[_v7:_v7 + 4]))
            if _v6 and _ip_blocked(_v6):
                return True
    return False

def _allowlisted(host: str, allowlist: tuple[str, ...]) -> bool:
    host = host.lower().rstrip('.')
    _v3 = _parse_nonstandard_ipv4(host)
    _v0 = str(_v3) if _v3 else host
    for _v1 in allowlist:
        if _v1 in (host, _v0):
            return True
        try:
            _v2 = ipaddress.ip_network(_v1, strict=False)
            if ipaddress.ip_address(_v0) in _v2:
                return True
        except ValueError:
            continue
    return False
_PROXY_REMOTE_DNS_HINT = '；若使用非 TUN 显式代理且本机 DNS 受污染，可在配置启用 general.ssrf_proxy_remote_dns = true'

def assert_public_http_url(url: str, allowlist=(), resolve: bool=True, allow_tun_fake_ip: bool=True) -> str:
    if not isinstance(url, str) or not url:
        raise SsrfBlockedError('URL 为空或类型非法')
    if '\\' in url:
        raise SsrfBlockedError(f'拒绝含反斜杠的 URL（防解析器差异绕过）：{url[:80]}')
    if any((ord(ch) <= 32 or ord(ch) == 127 or ch.isspace() for ch in url)):
        raise SsrfBlockedError(f'拒绝含空白或控制字符的 URL：{url[:80]}')
    _v12 = url
    try:
        _v8 = urlparse(_v12)
        _v10 = _v8.port
        _v13 = _v8.username
        _v9 = _v8.password
    except ValueError as _v1:
        raise SsrfBlockedError(f'拒绝畸形 URL：{_v12[:80]}（{_v1}）') from _v1
    if _v8.scheme not in ('http', 'https'):
        raise SsrfBlockedError(f"拒绝非 http(s) 目标：{_v8.scheme or '无协议'}://（file:// 等本地协议禁止）")
    if '@' in (_v8.netloc or '') or _v13 is not None or _v9 is not None:
        raise SsrfBlockedError('拒绝含 userinfo(@) 凭据段的 URL（防解析器差异绕过）')
    if _v10 is not None and (not 1 <= _v10 <= 65535):
        raise SsrfBlockedError(f'拒绝越界端口目标：{_v10}')
    _v2 = _v8.hostname
    if not _v2:
        raise SsrfBlockedError(f'URL 缺主机名：{_v12[:80]}')
    if '%' in _v2:
        raise SsrfBlockedError(f'拒绝百分号编码主机名：{_v2}')
    _v7 = _normalize_hostname(_v2)
    if _v7 is None:
        raise SsrfBlockedError(f'拒绝无法 IDNA 归一的主机名：{_v2}')
    _v2 = _v7
    _v0 = parse_allowlist(allowlist)
    if _allowlisted(_v2, _v0):
        return _v12
    if _is_local_hostname(_v2):
        raise SsrfBlockedError(f'拒绝本机/内网主机名目标：{_v2}（确需访问请加入 config general.ssrf_allowlist）')
    try:
        _v6 = ipaddress.ip_address(_v2)
    except ValueError:
        _v6 = _parse_nonstandard_ipv4(_v2)
        if _v6 is False:
            raise SsrfBlockedError(f'拒绝非法 IP 字面量目标：{_v2}')
    if _v6 is not None:
        if _ip_blocked(_v6):
            raise SsrfBlockedError(f'拒绝内网/回环/保留地址目标：{_v2}（确需访问请加入 config general.ssrf_allowlist）')
        return _v12
    if not resolve:
        return _v12
    try:
        _v4 = socket.getaddrinfo(_v2, _v10 or (443 if _v8.scheme == 'https' else 80), proto=socket.IPPROTO_TCP)
    except OSError as _v1:
        raise SsrfBlockedError(f'目标域名解析失败，已拒绝：{_v2}（{_v1}{_PROXY_REMOTE_DNS_HINT}）') from _v1
    for _v3 in _v4:
        _v11 = _v3[4]
        try:
            _v5 = ipaddress.ip_address(str(_v11[0]).split('%', 1)[0])
        except ValueError:
            continue
        if allow_tun_fake_ip and _v5.version == 4 and (_v5 in _FAKE_IP_NET):
            if _is_fake_ip_gateway(_v5) or str(_v5) in _local_ipv4_addresses():
                raise SsrfBlockedError(f'拒绝解析到本机 TUN/Fake-IP 网关地址的域名：{_v2} → {_v5}（确需访问请加入 config general.ssrf_allowlist）')
            continue
        if _ip_blocked(_v5) and (not _allowlisted(str(_v5), _v0)):
            raise SsrfBlockedError(f'拒绝解析到内网/回环地址的域名：{_v2} → {_v5}（确需访问请加入 config general.ssrf_allowlist{_PROXY_REMOTE_DNS_HINT}）')
    return _v12

def validate_public_url(url: str, allowlist=(), resolve: bool=True, allow_tun_fake_ip: bool=True) -> str:
    return assert_public_http_url(url, allowlist=allowlist, resolve=resolve, allow_tun_fake_ip=allow_tun_fake_ip)
