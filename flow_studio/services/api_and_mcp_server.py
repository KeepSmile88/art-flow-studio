#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import hmac
import threading
from typing import Callable
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from flow_studio.common.app_meta import API_TITLE, APP_SLUG, APP_VERSION
ALLOWED_HOSTS = ('127.0.0.1', 'localhost', '::1')
_WILDCARD_BIND_HOSTS = ('0.0.0.0', '::', '0:0:0:0:0:0:0:0', '*')

def _effective_allowed_hosts(configured_host: str='', base=ALLOWED_HOSTS) -> tuple[str, ...]:
    import ipaddress
    _v4 = list(base or ALLOWED_HOSTS)
    _v5 = str(configured_host or '').strip().lower()
    if _v5.startswith('[') and _v5.endswith(']'):
        _v5 = _v5[1:-1].strip()
    _v5 = _v5.rstrip('.')
    if not _v5 or _v5 in _WILDCARD_BIND_HOSTS:
        return tuple(_v4)
    _v0 = [_v5]
    try:
        _v2 = ipaddress.ip_address(_v5)
        if _v2.is_unspecified:
            return tuple(_v4)
        _v1 = str(_v2).lower()
        if _v1 not in _v0:
            _v0.append(_v1)
    except ValueError:
        pass
    for _v3 in _v0:
        if _v3 not in _v4:
            _v4.append(_v3)
    return tuple(_v4)

def _host_allowed(host_header: str, allowed=ALLOWED_HOSTS, configured_host: str='') -> bool:
    import ipaddress
    import re
    _v2 = (host_header or '').strip().lower()
    if not _v2 or '@' in _v2 or '/' in _v2 or (' ' in _v2):
        return False
    if _v2.startswith('['):
        _v4 = re.fullmatch('\\[([^\\]]+)\\](?::(\\d{1,5}))?', _v2)
        if not _v4:
            return False
        _v3, _v5 = (_v4.group(1), _v4.group(2))
    elif _v2.count(':') == 1:
        _v3, _, _v5 = _v2.rpartition(':')
        if not _v5.isdigit() or len(_v5) > 5:
            return False
    elif _v2.count(':') > 1:
        _v3, _v5 = (_v2, None)
    else:
        _v3, _v5 = (_v2, None)
    if _v5 is not None and (not 1 <= int(_v5) <= 65535):
        return False
    _v1 = _effective_allowed_hosts(configured_host, allowed) if configured_host else tuple(allowed)
    _v0 = _v3.rstrip('.')
    if _v0 in _v1:
        return True
    try:
        return str(ipaddress.ip_address(_v0)).lower() in _v1
    except ValueError:
        return False
_EXTENSION_SCHEMES = ('chrome-extension', 'moz-extension', 'safari-web-extension')

def _is_extension_origin(origin: str) -> bool:
    text = (origin or '').strip().lower()
    return any((text.startswith(f'{scheme}://') for scheme in _EXTENSION_SCHEMES))

def _origin_allowed(origin: str, allowed_extension_ids=()) -> bool:
    _v3 = (origin or '').strip().lower()
    if not _v3:
        return True
    from urllib.parse import urlparse
    _v2 = urlparse(_v3)
    if _v2.scheme in _EXTENSION_SCHEMES:
        _v1 = allowed_extension_ids() if callable(allowed_extension_ids) else allowed_extension_ids
        return _v2.netloc in {str(_v0).strip().lower() for _v0 in _v1 or ()}
    if _v2.scheme not in ('http', 'https'):
        return False
    if _v2.username or _v2.password or _v2.query or _v2.fragment or (_v2.path not in ('', '/')):
        return False
    return _host_allowed(_v2.netloc)

def _check_path_sandbox(payload: dict, roots) -> None:
    from pathlib import Path
    if callable(roots):
        roots = roots()
    resolved_roots = []
    for _v0 in roots or ():
        try:
            resolved_roots.append(Path(_v0).expanduser().resolve())
        except OSError:
            continue

    def check(value, field):
        if not value:
            return
        try:
            path = Path(str(value)).expanduser().resolve()
        except OSError:
            raise ValueError(f'{field} 路径不合法：{value}')
        if not any((path == _v0 or path.is_relative_to(_v0) for _v0 in resolved_roots)):
            raise ValueError(f'{field} 不在允许目录内，拒绝：{value}（允许根：{[str(_v0) for _v0 in resolved_roots]}；请把文件放进输出/下载目录，或在本地界面配置输出目录）')

    def walk(node):
        if isinstance(node, dict):
            for _v1, _v2 in node.items():
                if _v1 == 'output_dir' or _v1 == 'end_image':
                    check(_v2, _v1)
                elif _v1 == 'ref_images':
                    if not isinstance(_v2, list):
                        raise ValueError('ref_images 必须是数组')
                    for _v0 in _v2:
                        check(_v0, 'ref_images')
                else:
                    walk(_v2)
        elif isinstance(node, list):
            for _v0 in node:
                walk(_v0)
    walk(payload)

class BatchRequest(BaseModel):
    platform: str = 'flow'
    batch_name: str = ''
    prompts: list[str] = []
    ref_images: list[str] = []
    end_image: str = ''
    qc_rules: str = ''
    settings: dict = {}
    products: list[dict] = []
    callback_url: str = ''
    download_resolution: str = ''
    naming_scheme: str = ''
    naming_template: str = ''
    output_dir: str = ''
    account_group: str = ''
    assigned_account_id: str = ''
    assignment_fallback: str = ''
    max_retries: int | None = None
    source_url: str = ''

class UpscaleBatchRequest(BaseModel):
    input_paths: list[str] = []
    output_dir: str = ''
    target_width: int = 1536
    target_height: int = 2752
    scale_factor: float = 0.0
    keep_native_scale: bool = False
    lock_original_color: bool = True
    frequency_sigma: float = 32.0
    skin_refinement: bool = True
    skin_refine_strength: float = 0.4
    micro_clarity: bool = True
    micro_clarity_strength: float = 0.55
    fit_mode: str = 'keep_aspect'
    near_target_passthrough: bool = True
    face_enhance: bool = False
    face_enhance_weight: float = 0.35
    auto_select_model: bool = False
    dual_model_fusion: bool = False
    portrait_skin_refine: bool | None = None
    portrait_refine_strength: float | None = None
    backend: str = 'auto'
    model_name: str = ''
    auto_download: bool = True
    device: str = 'auto'
    precision: str = ''
    fp16: bool | None = None
    tile_size: int = 512
    tile_overlap: int = 32
    sharpen_strength: float = 0.35
    output_format: str = 'png'
    overwrite: bool = False
    suffix: str = '_2k'

class ColorGradeBatchRequest(BaseModel):
    input_paths: list[str] = []
    output_dir: str = ''
    params: dict | None = None
    min_rating: int = 0
    exclude_rejected: bool = True
    output_format: str = 'png'
    overwrite: bool = False
    suffix: str = '_graded'

def _check_upscale_sandbox(req: UpscaleBatchRequest, roots) -> None:
    from pathlib import Path
    from flow_studio.core import local_upscaler as lu
    if not req.input_paths:
        raise ValueError('input_paths 不能为空')
    if len(req.input_paths) > 500:
        raise ValueError('单批 input_paths 上限 500 张')
    lu.validate_safe_output_suffix(req.suffix)
    if req.model_name:
        _v5 = str(req.model_name).strip()
        if _v5.lower() not in lu.SPECIAL_MODEL_TOKENS:
            lu.validate_safe_model_filename(_v5)
    import os as _os
    _v1 = roots() if callable(roots) else roots
    _v12: list[Path] = []
    _v4: list[str] = []
    real_root_cmps: list[str] = []
    for _v7 in _v1 or ():
        try:
            _v8 = _os.path.expanduser(str(_v7))
            _v3 = _os.path.normcase(_os.path.normpath(_os.path.abspath(_v8)))
            _v10 = _os.path.realpath(_v8)
            _v9 = _os.path.normcase(_os.path.normpath(_v10))
            _v12.append(Path(_v10))
            _v4.append(_v3)
            real_root_cmps.append(_v9)
        except OSError:
            continue
    allowed_pre_cmps = tuple(dict.fromkeys(_v4 + real_root_cmps))

    def _in_any_root(path_cmp: str, roots_cmp: tuple[str, ...] | list[str]) -> bool:
        return any((path_cmp == r_cmp or path_cmp.startswith(r_cmp + _os.sep) for r_cmp in roots_cmp))

    def _must_in_roots(raw_val: str | Path, field: str) -> Path:
        _v3 = str(raw_val or '').strip()
        if not _v3 or '\x00' in _v3 or _v3.startswith('~'):
            raise ValueError(f'{field} 路径为空或含非法字符')
        _v1 = _os.path.normpath(_os.path.abspath(_v3))
        _v2 = _os.path.normcase(_v1)
        if not _in_any_root(_v2, allowed_pre_cmps):
            raise ValueError(f'{field} 越出沙箱允许目录，拒绝访问')
        try:
            _v5 = _os.path.realpath(_v1)
        except OSError as _v0:
            raise ValueError(f'{field} 路径不可解析') from _v0
        _v4 = _os.path.normcase(_os.path.normpath(_v5))
        if not _in_any_root(_v4, real_root_cmps):
            raise ValueError(f'{field} 越出沙箱允许目录，拒绝访问')
        return Path(_v5)

    def _check_output_file(base_dir: Path, stem: str, suffix: str, label: str) -> None:
        _v2 = f'{stem}{suffix}.png'
        if '/' in _v2 or '\\' in _v2 or '..' in _v2 or ('\x00' in _v2):
            raise ValueError(f'输出文件名含非法路径字符（{label}）')
        _v0 = _os.path.normcase(_os.path.normpath(str(base_dir)))
        _v1 = _os.path.normcase(_os.path.normpath(_os.path.join(str(base_dir), _v2)))
        if _os.path.dirname(_v1) != _v0 or not _v1.startswith(_v0 + _os.sep):
            raise ValueError(f'输出路径越出{label}沙箱')
    _v11: list[Path] = []
    for _v2 in req.input_paths:
        _v11.append(_must_in_roots(_v2, 'input_paths'))
    if req.output_dir:
        _v6 = _must_in_roots(req.output_dir, 'output_dir')
        for _v13 in _v11:
            _check_output_file(_v6, _v13.stem, req.suffix, ' output_dir ')
    else:
        for _v13 in _v11:
            _v0 = _must_in_roots(_v13.parent / 'upscaled_2k', 'output_dir')
            _check_output_file(_v0, _v13.stem, req.suffix, '默认输出')

def _register_core_routes(app, submit_batch, status_of, _auth, allowed_file_roots=(), _guard_readonly=None) -> None:

    @app.get('/api/health')
    def health():
        return {'ok': True, 'service': APP_SLUG, 'version': APP_VERSION}

    @app.post('/api/batch_run')
    def batch_run(req: BatchRequest, x_flowstudio_token: str | None=Header(default=None)):
        _auth(x_flowstudio_token)
        if _guard_readonly is not None:
            _guard_readonly()
        if not req.prompts and (not req.products):
            raise HTTPException(status_code=422, detail='prompts 与 products 至少给一个')
        from flow_studio.core import batch_validation
        try:
            _v1 = batch_validation.validate_batch_request(req.model_dump())
            _check_path_sandbox(_v1, allowed_file_roots)
        except ValueError as _v0:
            raise HTTPException(status_code=422, detail=str(_v0)) from _v0
        try:
            _v2 = submit_batch(_v1)
        except ValueError as _v0:
            raise HTTPException(status_code=422, detail=str(_v0)) from _v0
        return {'ok': True, 'task_ids': _v2, 'count': len(_v2)}

    @app.get('/api/task/{task_id}')
    def task_status(task_id: str, x_flowstudio_token: str | None=Header(default=None)):
        _auth(x_flowstudio_token)
        _v0 = status_of(task_id)
        if _v0 is None:
            raise HTTPException(status_code=404, detail='任务不存在')
        return _v0

    @app.get('/api/upscale/status')
    def upscale_env_status(x_flowstudio_token: str | None=Header(default=None)):
        _auth(x_flowstudio_token)
        from flow_studio.core import local_upscaler as lu
        return {'ok': True, **lu.probe_upscaler_env()}

    @app.post('/api/upscale/unload')
    def upscale_unload(x_flowstudio_token: str | None=Header(default=None)):
        _auth(x_flowstudio_token)
        if _guard_readonly is not None:
            _guard_readonly()
        from flow_studio.core import local_upscaler as lu
        return {'ok': True, **lu.unload_model()}

    @app.post('/api/upscale_batch')
    def upscale_batch_api(req: UpscaleBatchRequest, x_flowstudio_token: str | None=Header(default=None)):
        _auth(x_flowstudio_token)
        if _guard_readonly is not None:
            _guard_readonly()
        from flow_studio.core import local_upscaler as lu
        try:
            _check_upscale_sandbox(req, allowed_file_roots)
            _v0 = lu.UpscaleConfig(target_width=req.target_width, target_height=req.target_height, scale_factor=req.scale_factor, keep_native_scale=req.keep_native_scale, lock_original_color=req.lock_original_color, frequency_sigma=req.frequency_sigma, skin_refinement=req.skin_refinement, skin_refine_strength=req.skin_refine_strength, micro_clarity=req.micro_clarity, micro_clarity_strength=req.micro_clarity_strength, fit_mode=req.fit_mode, near_target_passthrough=req.near_target_passthrough, face_enhance=req.face_enhance, face_enhance_weight=req.face_enhance_weight, auto_select_model=req.auto_select_model, dual_model_fusion=req.dual_model_fusion, portrait_skin_refine=req.portrait_skin_refine, portrait_refine_strength=req.portrait_refine_strength, backend=req.backend, model_path=req.model_name, auto_download=req.auto_download, device=req.device, precision=req.precision, fp16=req.fp16, tile_size=req.tile_size, tile_overlap=req.tile_overlap, sharpen_strength=req.sharpen_strength, output_format=req.output_format, overwrite=req.overwrite, suffix=req.suffix).normalized()
        except ValueError as _v1:
            raise HTTPException(status_code=422, detail=str(_v1)) from _v1
        try:
            _v2 = lu.get_upscaler().upscale_batch(req.input_paths, output_dir=req.output_dir or None, config=_v0)
        except (lu.UpscalerDependencyError, lu.UpscalerModelNotFoundError, lu.UpscalerDownloadError) as _v1:
            raise HTTPException(status_code=422, detail=str(_v1)) from _v1
        return {'ok': True, **_v2}

    @app.post('/api/color_grade_batch')
    def color_grade_batch_api(req: ColorGradeBatchRequest, x_flowstudio_token: str | None=Header(default=None)):
        _auth(x_flowstudio_token)
        if _guard_readonly is not None:
            _guard_readonly()
        if not req.input_paths:
            raise HTTPException(status_code=422, detail='input_paths 不能为空')
        if len(req.input_paths) > 500:
            raise HTTPException(status_code=422, detail='单批 input_paths 上限 500 张')
        from flow_studio.core import color_grader as cg
        try:
            _v1 = None
            if isinstance(req.params, dict):
                _v3 = cg.ColorGradeParams.from_dict(req.params)
                if _v3.lut_path:
                    cg.validate_sandbox_path(_v3.lut_path, allowed_file_roots)
                _v1 = {str(_v2): _v3 for _v2 in req.input_paths}
            _v4 = cg.export_graded_batch(req.input_paths, output_dir=req.output_dir or None, params_override=_v1, min_rating=req.min_rating, exclude_rejected=req.exclude_rejected, output_format=req.output_format, overwrite=req.overwrite, suffix=req.suffix, allowed_roots=allowed_file_roots)
        except (ValueError, FileNotFoundError, cg.ColorGraderError) as _v0:
            raise HTTPException(status_code=422, detail=str(_v0)) from _v0
        return {'ok': True, **_v4}

def _register_extension_routes(app, extension_bridge, _auth, _guard_readonly=None) -> None:

    @app.post('/api/extension/event')
    def extension_event(payload: dict, x_flowstudio_token: str | None=Header(default=None)):
        _auth(x_flowstudio_token)
        if extension_bridge is None:
            raise HTTPException(status_code=503, detail='配套插件通道未启用')
        try:
            return extension_bridge.ingest(payload)
        except ValueError as _v0:
            raise HTTPException(status_code=422, detail=str(_v0)) from _v0

    @app.get('/api/extension/status')
    def extension_status(instance_id: str='', x_flowstudio_token: str | None=Header(default=None)):
        _auth(x_flowstudio_token)
        if extension_bridge is None:
            return {'enabled': False, 'connected': False}
        _v0 = extension_bridge.status
        try:
            return _v0(mark_seen=True, instance_id=instance_id)
        except TypeError:
            try:
                return _v0(mark_seen=True)
            except TypeError:
                return _v0()

    @app.post('/api/extension/auto_bind')
    def extension_auto_bind(payload: dict, x_flowstudio_token: str | None=Header(default=None)):
        _auth(x_flowstudio_token)
        if extension_bridge is None:
            raise HTTPException(status_code=503, detail='配套插件通道未启用')
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail='payload 必须是对象')
        _v0 = True
        if _guard_readonly is not None:
            try:
                _guard_readonly()
            except HTTPException:
                _v0 = False
        _v1 = getattr(extension_bridge, 'auto_bind_tabs', None)
        if not callable(_v1):
            _v5 = extension_bridge.status
            _v4 = _v5()
            _v4['ok'] = True
            _v4['created_accounts'] = []
            return _v4
        _v3 = payload.get('instance_id') or ''
        if not isinstance(_v3, str):
            _v3 = ''
        try:
            try:
                return _v1(payload.get('tabs'), explicit=bool(payload.get('explicit', False)), allow_create=_v0, instance_id=_v3)
            except TypeError:
                return _v1(payload.get('tabs'), explicit=bool(payload.get('explicit', False)), allow_create=_v0)
        except ValueError as _v2:
            raise HTTPException(status_code=422, detail=str(_v2)) from _v2

    def _bridge_or_503():
        if extension_bridge is None:
            raise HTTPException(status_code=503, detail='配套插件通道未启用')
        return extension_bridge

    @app.post('/api/extension/command')
    def extension_command(payload: dict, x_flowstudio_token: str | None=Header(default=None)):
        _auth(x_flowstudio_token)
        if _guard_readonly is not None:
            _guard_readonly()
        _v1 = _bridge_or_503()
        _v0 = payload.get('account') or ''
        _v5 = payload.get('method') or ''
        _v6 = payload.get('params')
        _v4 = payload.get('idempotency_key') or ''
        _v7 = payload.get('ttl_sec', 120)
        if not isinstance(_v0, str) or not isinstance(_v5, str) or (not isinstance(_v4, str)):
            raise HTTPException(status_code=422, detail='account/method/idempotency_key 必须是字符串')
        if _v6 is not None and (not isinstance(_v6, dict)):
            raise HTTPException(status_code=422, detail='params 必须是对象')
        if isinstance(_v7, bool) or not isinstance(_v7, (int, float)):
            raise HTTPException(status_code=422, detail='ttl_sec 必须是数字')
        try:
            _v2 = _v1.enqueue_command(account=_v0, method=_v5, params=_v6 or {}, idempotency_key=_v4, ttl_sec=float(_v7), external=True)
        except ValueError as _v3:
            raise HTTPException(status_code=422, detail=str(_v3)) from _v3
        return {'ok': True, 'command': _v1.command_summary(_v2)}

    @app.get('/api/extension/commands')
    def extension_commands(account: str='', methods: str='', instance_id: str='', explicit: str='', bind_token: str='', x_flowstudio_token: str | None=Header(default=None)):
        _auth(x_flowstudio_token)
        _v0 = _bridge_or_503()
        _v4 = [_v3.strip() for _v3 in methods.split(',') if _v3.strip()] or None
        _v2 = str(explicit or '').strip().lower() in ('1', 'true', 'yes')
        try:
            _v1 = _v0.poll_commands(account, methods=_v4, instance_id=instance_id, explicit_bind=_v2, bind_token=str(bind_token or '').strip())
        except TypeError:
            try:
                _v1 = _v0.poll_commands(account, methods=_v4, instance_id=instance_id, explicit_bind=_v2)
            except TypeError:
                _v1 = _v0.poll_commands(account, methods=_v4)
        return {'ok': True, 'commands': _v1}

    @app.post('/api/extension/command_result')
    def extension_command_result(payload: dict, x_flowstudio_token: str | None=Header(default=None)):
        _auth(x_flowstudio_token)
        _v0 = _bridge_or_503()
        if not isinstance(payload.get('id') or '', str) or not isinstance(payload.get('error') or '', str) or (not isinstance(payload.get('error_code') or '', str)):
            raise HTTPException(status_code=422, detail='id/error/error_code 必须是字符串')
        try:
            _v1 = _v0.ack_command(payload.get('id') or '', result=payload.get('result'), error=payload.get('error') or '', error_code=payload.get('error_code') or '')
        except ValueError as _v2:
            raise HTTPException(status_code=404, detail=str(_v2)) from _v2
        return {'ok': True, 'command': _v1}

    @app.get('/api/extension/command/{command_id}')
    def extension_command_status(command_id: str, x_flowstudio_token: str | None=Header(default=None)):
        _auth(x_flowstudio_token)
        _v0 = _bridge_or_503()
        _v1 = _v0.external_status(command_id)
        if _v1 is None:
            raise HTTPException(status_code=404, detail='命令不存在')
        return {'ok': True, 'command': _v1}

def create_app(submit_batch: Callable[[dict], list[str]], status_of: Callable[[str], dict | None], token: str='', extension_bridge=None, allowed_hosts=ALLOWED_HOSTS, allowed_file_roots=(), allowed_extension_ids=(), allow_unauthenticated: bool=False, readonly=False) -> FastAPI:
    _v0 = FastAPI(title=API_TITLE, version=APP_VERSION, docs_url=None, redoc_url=None)

    def _current_token() -> str:
        _v0 = token() if callable(token) else token
        return str(_v0 or '')

    def _token_ok(given: str | None) -> bool:
        _v0 = _current_token()
        return bool(_v0) and hmac.compare_digest(given or '', _v0)

    def _is_readonly() -> bool:
        return bool(readonly() if callable(readonly) else readonly)

    def _guard_readonly() -> None:
        if _is_readonly():
            raise HTTPException(status_code=403, detail='api.readonly 只读模式：写操作被拦截（查询可用；关闭只读请在本地界面操作）')

    @_v0.middleware('http')
    async def _host_guard(request: Request, call_next):
        _v4 = request.headers.get('origin', '')
        _v2 = allowed_extension_ids() if callable(allowed_extension_ids) else allowed_extension_ids
        _v0 = bool(_v2) and _is_extension_origin(_v4) and (not _origin_allowed(_v4, _v2))
        _v1 = _is_extension_origin(_v4) and request.url.path == '/api/health' and (not _token_ok(request.headers.get('x-flowstudio-token')))
        if _v0 or _v1 or (not _is_extension_origin(_v4) and (not _origin_allowed(_v4, _v2))):
            return JSONResponse(status_code=403, content={'detail': 'Origin 跨源请求已拒绝（仅回环源；扩展源须带正确 token）'})
        if not _host_allowed(request.headers.get('host', ''), allowed_hosts):
            return JSONResponse(status_code=403, content={'detail': 'Host 不在白名单（仅 127.0.0.1/localhost，防 DNS rebinding）'})
        if extension_bridge is not None and request.url.path.startswith('/api/extension/') and (not (allow_unauthenticated and (not _current_token()))) and (not _token_ok(request.headers.get('x-flowstudio-token'))):
            _v3 = getattr(extension_bridge, 'note_auth_failure', None)
            if callable(_v3):
                _v3()
        return await call_next(request)

    def _auth(x_flowstudio_token: str | None) -> None:
        if allow_unauthenticated and (not _current_token()):
            return
        if not _token_ok(x_flowstudio_token):
            raise HTTPException(status_code=401, detail='token 不正确或未配置 token（无 token 不再免鉴权）')
    _register_core_routes(_v0, submit_batch, status_of, _auth, allowed_file_roots=allowed_file_roots, _guard_readonly=_guard_readonly)
    _register_extension_routes(_v0, extension_bridge, _auth, _guard_readonly=_guard_readonly)
    return _v0

class ApiServerError(RuntimeError):
    pass

class ApiServer:

    def __init__(self, app: FastAPI, host: str='127.0.0.1', port: int=8765):
        self.app, self.host, self.port = (app, host, port)
        self._server = None
        self._thread: threading.Thread | None = None
        self._socket = None
        self.error = ''

    @property
    def running(self) -> bool:
        return bool(self._thread is not None and self._thread.is_alive() and (self._server is not None) and getattr(self._server, 'started', False))

    def start(self, timeout: float=10.0) -> None:
        import socket
        import time
        import uvicorn
        if self.running:
            return
        self.error = ''
        _v3 = socket.AF_INET6 if ':' in str(self.host) else socket.AF_INET
        _v4 = socket.socket(_v3, socket.SOCK_STREAM)
        try:
            if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                _v4.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            _v4.bind((self.host, self.port))
            _v4.listen(128)
            _v4.setblocking(False)
        except OSError as _v2:
            _v4.close()
            self.error = f'本地 API 端口 {self.host}:{self.port} 监听失败（可能被占用）：{_v2}'
            raise ApiServerError(self.error) from _v2
        self._socket = _v4
        self.port = _v4.getsockname()[1]
        _v0 = uvicorn.Config(self.app, host=self.host, port=self.port, log_level='warning', log_config=None)
        self._server = uvicorn.Server(_v0)
        self._thread = threading.Thread(target=self._server.run, kwargs={'sockets': [_v4]}, daemon=True, name='api-server')
        self._thread.start()
        _v1 = time.monotonic() + max(0.1, timeout)
        while time.monotonic() < _v1:
            if getattr(self._server, 'started', False):
                return
            if not self._thread.is_alive():
                break
            time.sleep(0.02)
        self.error = f'本地 API 未能真监听 {self.host}:{self.port}（uvicorn 启动失败或超时）'
        self.stop()
        raise ApiServerError(self.error)

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)
            if self._thread.is_alive():
                if self._server is not None:
                    self._server.force_exit = True
                if self._socket is not None:
                    try:
                        self._socket.close()
                    except OSError:
                        pass
                    self._socket = None
                self._thread.join(timeout=1.5)
        self._thread = None
        if self._socket is not None:
            try:
                self._socket.close()
            except OSError:
                pass
            self._socket = None

def send_webhook(url: str, payload: dict, log=None, retries: int=4, backoff_sec: float=1.0, proxies: dict | None=None, ssrf_allowlist=(), ssrf_proxy_remote_dns: bool=False) -> bool:
    import requests
    from flow_studio.common.proxy_util import requests_proxies as normalize_proxies
    from flow_studio.common.retry_util import retry_call
    from flow_studio.common.ssrf_guard import SsrfBlockedError, assert_public_http_url
    effective_proxies = normalize_proxies(proxies)
    _v1 = not (bool(effective_proxies) and bool(ssrf_proxy_remote_dns))
    try:
        assert_public_http_url(url, allowlist=ssrf_allowlist, resolve=_v1)
    except SsrfBlockedError as _v0:
        if log:
            log.warn('Webhook 回调被 SSRF 策略拒绝', str(_v0))
        return False

    def attempt():
        _v0 = requests.post(url, json=payload, timeout=10, proxies=effective_proxies, allow_redirects=False)
        if 300 <= _v0.status_code < 400:
            if log:
                log.warn('Webhook 回调收到重定向，已拒绝跟随', f"HTTP {_v0.status_code}，Location={_v0.headers.get('Location', '')[:200]}（重定向目标未经 SSRF 校验，请把 callback_url 改为最终地址）")
            return False
        if _v0.status_code >= 400:
            raise RuntimeError(f'HTTP {_v0.status_code} webhook')
        return True
    try:
        return retry_call(attempt, max_attempts=retries, base=backoff_sec, on_retry=lambda n, kind, delay, e: log.warn('Webhook 回调重试', f'第{n}次失败（{kind}）：{e}，{delay:.1f}s 后重试') if log else None)
    except Exception as _v0:
        if log:
            log.warn('Webhook 回调最终失败', str(_v0))
        return False
