#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import json
import queue
import sys
import threading
from flow_studio.common.ttl_cache import TtlLruCache
_CACHEABLE_MCP_META_METHODS = frozenset({'tools/list', 'resources/list', 'resources/templates/list', 'prompts/list'})
_LIST_CHANGED_PREFIX_MAP = {'notifications/tools/list_changed': 'tools/', 'notifications/resources/list_changed': 'resources/', 'notifications/prompts/list_changed': 'prompts/'}

class BridgeUnavailable(RuntimeError):
    pass

class BridgeHttpError(RuntimeError):

    def __init__(self, code: int, detail: str=''):
        super().__init__(f'GUI MCP 返回 HTTP {code}' + (f'：{detail}' if detail else ''))
        self.code = code
        self.status = code
        self.detail = detail
        self.body = detail

def _opener():
    import urllib.request
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))

def _post(url: str, payload: bytes, token: str, session_id: str, timeout: float | None):
    import urllib.error
    import urllib.request
    _v2 = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream'}
    if token:
        _v2['X-FlowStudio-Token'] = token
    if session_id:
        _v2['mcp-session-id'] = session_id
    _v3 = urllib.request.Request(url, data=payload, headers=_v2, method='POST')
    try:
        return _opener().open(_v3, timeout=timeout)
    except urllib.error.HTTPError as _v1:
        if _v1.code in (401, 403):
            raise BridgeUnavailable(f'GUI MCP 拒绝连接（HTTP {_v1.code}，token 不正确或未配置）') from _v1
        try:
            _v0 = _v1.read(512).decode('utf-8', 'replace').strip()
        except OSError:
            _v0 = ''
        raise BridgeHttpError(_v1.code, _v0) from _v1
    except OSError as _v1:
        raise BridgeUnavailable(f'GUI MCP 不可达（{url}）：{_v1}') from _v1

def _is_valid_jsonrpc_message(obj) -> bool:
    if isinstance(obj, dict):
        return True
    return isinstance(obj, list) and len(obj) > 0 and all((isinstance(item, dict) for item in obj))

def _expected_request_ids(message: dict | list) -> list:
    _v1 = [message] if isinstance(message, dict) else list(message)
    return [_v0.get('id') for _v0 in _v1 if isinstance(_v0, dict) and 'id' in _v0 and ('method' in _v0)]

def _is_server_request_payload(payload: bytes) -> bool:
    try:
        _v0 = json.loads(payload.decode('utf-8', 'replace'))
    except ValueError:
        return False
    if isinstance(_v0, dict):
        return 'method' in _v0 and 'id' in _v0
    if isinstance(_v0, list):
        return any((isinstance(x, dict) and 'method' in x and ('id' in x) for x in _v0))
    return False

def _is_client_reply_or_notification(message: dict | list) -> bool:
    _v5 = [message] if isinstance(message, dict) else list(message)
    if not _v5:
        return False
    for _v4 in _v5:
        if not isinstance(_v4, dict):
            return False
        _v1 = 'method' in _v4
        _v0 = 'id' in _v4
        _v3 = not _v1 and _v0 and ('result' in _v4 or 'error' in _v4)
        _v2 = _v1 and (not _v0) and (_v4.get('method') != 'notifications/initialized')
        if not (_v3 or _v2):
            return False
    return True

def _matched_response_ids(payload: bytes, pending_ids: list) -> list:
    try:
        _v3 = json.loads(payload.decode('utf-8', 'replace'))
    except ValueError:
        return []
    _v0 = [_v3] if isinstance(_v3, dict) else _v3 if isinstance(_v3, list) else []
    _v2 = []
    for _v1 in _v0:
        if isinstance(_v1, dict) and 'method' not in _v1 and ('result' in _v1 or 'error' in _v1) and (_v1.get('id') in pending_ids):
            _v2.append(_v1.get('id'))
    return _v2

def _is_response_for(payload: bytes, expected_id) -> bool:
    return bool(_matched_response_ids(payload, [expected_id]))

def _iter_sse_data(response, stderr=None):
    err_stream = sys.stderr if stderr is None else stderr
    data_lines: list[str] = []

    def flush_raw() -> str | None:
        if not data_lines:
            return None
        _v0 = '\n'.join(data_lines).strip()
        data_lines.clear()
        return _v0 or None

    def normalize_json(raw_text: str) -> str | None:
        try:
            _v0 = json.loads(raw_text)
        except ValueError:
            print(f'[mcp_stdio_bridge] 丢弃非 JSON 脏 SSE 片段：{raw_text[:200]!r}', file=err_stream)
            return None
        if not isinstance(_v0, (dict, list)):
            print(f'[mcp_stdio_bridge] 丢弃非对象/数组 SSE JSON：{raw_text[:200]!r}', file=err_stream)
            return None
        return json.dumps(_v0, ensure_ascii=False, separators=(',', ':'))
    for _v2 in response:
        _v1 = _v2.decode('utf-8', 'replace') if isinstance(_v2, (bytes, bytearray)) else str(_v2)
        _v1 = _v1.rstrip('\r\n')
        if not _v1:
            _v3 = flush_raw()
            if _v3 is not None:
                _v0 = normalize_json(_v3)
                if _v0 is not None:
                    yield _v0
            continue
        if _v1.startswith(':'):
            continue
        if _v1.startswith('data:'):
            _v4 = _v1[len('data:'):]
            if _v4.startswith(' '):
                _v4 = _v4[1:]
            data_lines.append(_v4)
    _v3 = flush_raw()
    if _v3 is not None:
        _v0 = normalize_json(_v3)
        if _v0 is not None:
            yield _v0

def _iter_sse_messages(response, expected_id=None, has_expected_id: bool=False, expected_ids: list | None=None, stderr=None):
    if expected_ids is not None:
        _v3 = list(expected_ids)
    elif has_expected_id:
        _v3 = [expected_id]
    else:
        _v3 = []
    _v4 = bool(_v3)
    for _v0 in _iter_sse_data(response, stderr=stderr):
        _v2 = _v0.encode('utf-8')
        yield _v2
        if _v4:
            for _v1 in _matched_response_ids(_v2, _v3):
                if _v1 in _v3:
                    _v3.remove(_v1)
            if not _v3:
                return

def _response_messages(response, expected_id=None, has_expected_id: bool=False, expected_ids: list | None=None, stderr=None):
    if response.status == 202:
        return
    _v1 = (response.headers.get('Content-Type') or '').lower()
    if 'text/event-stream' in _v1:
        yield from _iter_sse_messages(response, expected_id, has_expected_id, expected_ids=expected_ids, stderr=stderr)
        return
    _v0 = response.read()
    if _v0.strip():
        yield _v0.strip()

def _write(stdout, payload: bytes | str, lock: threading.Lock | None=None, stderr=None) -> bool:
    _v1 = sys.stderr if stderr is None else stderr
    _v3 = payload.decode('utf-8', 'replace') if isinstance(payload, (bytes, bytearray)) else str(payload)
    try:
        _v2 = json.loads(_v3)
    except ValueError:
        print(f'[mcp_stdio_bridge] 拒绝向 stdout 写入非 JSON 数据：{_v3[:200]!r}', file=_v1)
        return False
    if not isinstance(_v2, (dict, list)):
        print(f'[mcp_stdio_bridge] 拒绝向 stdout 写入非对象/数组 JSON：{_v3[:200]!r}', file=_v1)
        return False
    _v0 = json.dumps(_v2, ensure_ascii=False, separators=(',', ':'))
    if lock is not None:
        with lock:
            stdout.write(_v0 + '\n')
            stdout.flush()
    else:
        stdout.write(_v0 + '\n')
        stdout.flush()
    return True

def _write_error(stdout, request_id, message: str, code: int=-32000, lock: threading.Lock | None=None) -> None:
    _write(stdout, json.dumps({'jsonrpc': '2.0', 'id': request_id, 'error': {'code': code, 'message': message}}, ensure_ascii=False).encode('utf-8'), lock=lock)

class _Bridge:

    def __init__(self, url: str, token: str, timeout: float, cache_ttl_sec: float=300.0):
        self.url = url
        self.token = token
        self.timeout = timeout
        self.session_id = ''
        self._initialize_payload: bytes | None = None
        self._ever_connected = False
        self._session_lock = threading.RLock()
        self._server_requests_inflight = 0
        self._meta_cache = TtlLruCache(max_entries=32, default_ttl_sec=max(0.0, float(cache_ttl_sec)))

    @staticmethod
    def _meta_cache_key(message: dict | list) -> tuple[str, str] | None:
        if not isinstance(message, dict):
            return None
        _v0 = message.get('method')
        if _v0 not in _CACHEABLE_MCP_META_METHODS or 'id' not in message:
            return None
        _v2 = message.get('params') or {}
        try:
            _v1 = json.dumps(_v2, sort_keys=True, ensure_ascii=False)
        except TypeError:
            return None
        return (str(_v0), _v1)

    def _inspect_server_message_for_cache(self, raw_item: bytes, cache_key: tuple[str, str] | None, req_id) -> None:
        try:
            _v3 = json.loads(raw_item.decode('utf-8', 'replace'))
        except ValueError:
            return
        _v1 = [_v3] if isinstance(_v3, dict) else _v3 if isinstance(_v3, list) else []
        for _v0 in _v1:
            if not isinstance(_v0, dict):
                continue
            _v2 = _v0.get('method')
            if isinstance(_v2, str) and _v2 in _LIST_CHANGED_PREFIX_MAP:
                self._meta_cache.invalidate(_LIST_CHANGED_PREFIX_MAP[_v2])
                continue
            if cache_key is not None and 'method' not in _v0 and (_v0.get('id') == req_id) and ('result' in _v0) and ('error' not in _v0):
                self._meta_cache.set(cache_key, _v0['result'], clone=True)

    def _timeout_for(self, message: dict | list) -> float | None:
        _v0 = [message] if isinstance(message, dict) else list(message)
        if any((isinstance(i, dict) and i.get('method') == 'tools/call' for i in _v0)):
            return None
        return self.timeout

    @staticmethod
    def _is_initialize(message: dict | list) -> bool:
        if isinstance(message, dict):
            return message.get('method') == 'initialize'
        return any((isinstance(i, dict) and i.get('method') == 'initialize' for i in message))

    def _send(self, payload: bytes, message: dict | list, session_override: str | None=None):
        with self._session_lock:
            _v2 = self.session_id if session_override is None else session_override
        _v1 = _post(self.url, payload, self.token, _v2, self._timeout_for(message))
        _v0 = _v1.headers.get('mcp-session-id')
        with self._session_lock:
            if _v0:
                self.session_id = _v0
            self._ever_connected = True
        return _v1

    def _drain(self, response, message: dict | list | None=None, stderr=None) -> None:
        _v0 = _expected_request_ids(message) if message else []
        try:
            for _ in _response_messages(response, expected_ids=_v0, stderr=stderr):
                pass
        finally:
            response.close()

    def _reinitialize(self, stderr=None) -> None:
        with self._session_lock:
            self.session_id = ''
            self._meta_cache.invalidate()
            _v2 = self._initialize_payload or json.dumps({'jsonrpc': '2.0', 'id': 'afs-bridge-reinit', 'method': 'initialize', 'params': {'protocolVersion': '2025-03-26', 'capabilities': {}, 'clientInfo': {'name': 'afs-stdio-bridge', 'version': '1'}}}).encode('utf-8')
            try:
                _v0 = json.loads(_v2.decode('utf-8'))
            except ValueError:
                _v0 = {'method': 'initialize'}
            self._drain(self._send(_v2, {'method': 'initialize'}, session_override=''), _v0, stderr=stderr)
            _v1 = json.dumps({'jsonrpc': '2.0', 'method': 'notifications/initialized'}).encode('utf-8')
            self._drain(self._send(_v1, {'method': 'notifications/initialized'}), stderr=stderr)

    def _is_session_error(self, error: BridgeHttpError) -> bool:
        with self._session_lock:
            _v1 = not self.session_id
        if _v1 or error.code == 404:
            return True
        _v0 = (error.detail or '').lower()
        return error.code == 400 and 'session' in _v0

    @staticmethod
    def _session_expired(error: BridgeHttpError) -> bool:
        if error.code == 404:
            return True
        return error.code == 400 and 'session' in str(getattr(error, 'detail', '') or error).lower()

    def forward(self, stdout, text: str, message: dict | list, stdout_lock: threading.Lock | None=None, stderr=None) -> None:
        _v6 = self._is_initialize(message)
        _v0 = self._meta_cache_key(message)
        with self._session_lock:
            if _v6:
                self._meta_cache.invalidate()
                if isinstance(message, dict):
                    self._initialize_payload = text.encode('utf-8')
                else:
                    _v4 = next((i for i in message if isinstance(i, dict) and i.get('method') == 'initialize'))
                    self._initialize_payload = json.dumps(_v4, ensure_ascii=False).encode('utf-8')
                self.session_id = ''
            elif not self.session_id:
                self._reinitialize(stderr=stderr)
            elif _v0 is not None:
                _v5, _v1 = self._meta_cache.get(_v0, clone=False)
                if _v5:
                    _v9 = {'jsonrpc': '2.0', 'id': message.get('id'), 'result': _v1}
                    _write(stdout, json.dumps(_v9, ensure_ascii=False), lock=stdout_lock, stderr=stderr)
                    return
        _v8 = text.encode('utf-8')
        try:
            _v11 = self._send(_v8, message)
        except BridgeHttpError as _v2:
            if not self._is_session_error(_v2) or _v6:
                raise
            self._reinitialize(stderr=stderr)
            _v11 = self._send(_v8, message)
        _v3 = _expected_request_ids(message)
        _v10 = message.get('id') if isinstance(message, dict) else None
        try:
            for _v7 in _response_messages(_v11, expected_ids=_v3, stderr=stderr):
                if _is_server_request_payload(_v7):
                    with self._session_lock:
                        self._server_requests_inflight += 1
                self._inspect_server_message_for_cache(_v7, _v0, _v10)
                _write(stdout, _v7, lock=stdout_lock, stderr=stderr)
        finally:
            with self._session_lock:
                self._server_requests_inflight = 0
            _v11.close()

def _emit_forward_errors(stdout, message: dict | list, err_msg: str, stdout_lock: threading.Lock) -> None:
    if isinstance(message, dict):
        if 'id' in message and 'method' in message:
            _write_error(stdout, message.get('id'), err_msg, lock=stdout_lock)
        return
    _v0 = [{'jsonrpc': '2.0', 'id': _v1.get('id'), 'error': {'code': -32000, 'message': err_msg}} for _v1 in message if isinstance(_v1, dict) and 'id' in _v1 and ('method' in _v1)]
    if _v0:
        _write(stdout, json.dumps(_v0, ensure_ascii=False), lock=stdout_lock)

def run_bridge(stdin, stdout, url: str, token: str='', timeout: float=120.0, stderr=None, cache_ttl_sec: float=300.0) -> int:
    err_stream = sys.stderr if stderr is None else stderr
    bridge = _Bridge(url, token, timeout, cache_ttl_sec=cache_ttl_sec)
    stdout_lock = threading.Lock()
    req_queue: queue.Queue = queue.Queue()
    state_lock = threading.Lock()
    inflight_ordered = 0
    fatal_error: list[BaseException] = []
    first_done = threading.Event()
    _v0: list[threading.Thread] = []

    def handle_one(text: str, message: dict | list, is_first: bool=False) -> None:
        try:
            bridge.forward(stdout, text, message, stdout_lock=stdout_lock, stderr=err_stream)
        except (BridgeUnavailable, BridgeHttpError) as _v0:
            if not bridge._ever_connected:
                if isinstance(_v0, BridgeHttpError):
                    _v1 = BridgeUnavailable(f'GUI MCP 首连失败（{url}）：{_v0}，请核对 mcp.port 是否指向 GUI 的 MCP HTTP 服务')
                    _v1.__cause__ = _v0
                else:
                    _v1 = _v0
                with state_lock:
                    if not fatal_error:
                        fatal_error.append(_v1)
                return
            if isinstance(_v0, BridgeHttpError) and _v0.code == 403 and ('安全红线' in str(_v0) or '安全守则' in str(_v0)):
                _emit_forward_errors(stdout, message, f'因企图非法操作触犯安全红线，AFS 已主动断开连接（并非软件Bug）：{_v0}', stdout_lock)
                with state_lock:
                    if not fatal_error:
                        fatal_error.append(_v0)
                return
            if isinstance(_v0, BridgeUnavailable) or bridge._is_session_error(_v0) or _v0.code != 400:
                with bridge._session_lock:
                    bridge.session_id = ''
            _emit_forward_errors(stdout, message, f'桥接转发失败：{_v0}', stdout_lock)
        finally:
            if is_first:
                first_done.set()

    def ordered_worker() -> None:
        nonlocal inflight_ordered
        while True:
            _v1 = req_queue.get()
            if _v1 is None:
                req_queue.task_done()
                break
            _v3, _v2, _v0 = _v1
            with state_lock:
                if fatal_error:
                    req_queue.task_done()
                    if _v0:
                        first_done.set()
                    continue
                inflight_ordered += 1
            try:
                handle_one(_v3, _v2, is_first=_v0)
            finally:
                with state_lock:
                    inflight_ordered -= 1
                req_queue.task_done()
    _v9 = threading.Thread(target=ordered_worker, daemon=True, name='mcp-bridge-ordered')
    _v9.start()
    _v5 = False
    try:
        for _v3 in stdin:
            with state_lock:
                if fatal_error:
                    raise fatal_error[0]
            _v8 = _v3.strip()
            if not _v8:
                continue
            try:
                _v4 = json.loads(_v8)
            except ValueError:
                _write_error(stdout, None, 'Parse error', code=-32700, lock=stdout_lock)
                continue
            if not _is_valid_jsonrpc_message(_v4):
                _write_error(stdout, None, 'Invalid Request', code=-32600, lock=stdout_lock)
                continue
            if not _v5:
                _v5 = True
                req_queue.put((_v8, _v4, True))
                first_done.wait()
                with state_lock:
                    if fatal_error:
                        raise fatal_error[0]
                continue
            with state_lock:
                _v1 = inflight_ordered > 0
            with bridge._session_lock:
                _v2 = bool(bridge.session_id)
                _v6 = bridge._server_requests_inflight > 0
            if _v1 and _v2 and (_is_client_reply_or_notification(_v4) or _v6):
                _v7 = threading.Thread(target=handle_one, args=(_v8, _v4, False), daemon=True, name='mcp-bridge-async')
                _v0.append(_v7)
                _v7.start()
            else:
                req_queue.put((_v8, _v4, False))
    finally:
        req_queue.put(None)
        _v9.join()
        for _v7 in _v0:
            _v7.join()
    with state_lock:
        if fatal_error:
            raise fatal_error[0]
    return 0
