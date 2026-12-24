#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
from flow_studio.common import output_naming
from flow_studio.platforms import get_meta, registered_platforms
COMMAND_FIELDS = frozenset({'post_command', 'batch_command', 'command', 'shell_command', 'exec_command', 'run_command', 'on_complete_command'})

def _command_fields_in(mapping: dict) -> list[str]:
    return [_v0 for _v0 in COMMAND_FIELDS if isinstance(mapping, dict) and mapping.get(_v0)]

def strip_command_fields(settings: dict | None) -> dict:
    _v1 = {}
    for _v0, _v2 in dict(settings or {}).items():
        if _v0 in COMMAND_FIELDS:
            continue
        _v1[_v0] = strip_command_fields(_v2) if isinstance(_v2, dict) else _v2
    return _v1

def _reject_command_fields(mapping: dict, where: str) -> None:
    _v0 = _command_fields_in(mapping)
    if _v0:
        raise ValueError(f'{where} 不允许携带命令字段 {sorted(_v0)}：下载后命令只能在本地界面「输出与接口」页配置（output.post_command / output.batch_command），API/MCP 提交不可指定')

def validate_settings(platform: str, settings: dict | None) -> dict:
    settings = dict(settings or {})
    _reject_command_fields(settings, 'settings')
    settings = strip_command_fields(settings)
    try:
        _v4 = get_meta(platform)
    except KeyError:
        raise ValueError(f'未知平台：{platform}（已注册：{[_v3.id for _v3 in registered_platforms()]}）') from None
    if settings.get('download_resolution'):
        settings['download_resolution'] = _v4.validate_download_resolution(settings['download_resolution'])
    if _v4.is_cli:
        _v0 = [_v2 for _v2 in ('executable', 'codex_path', 'generated_images_dir', 'sandbox', 'workdir') if settings.get(_v2)]
        if _v0:
            raise ValueError(f'平台 {platform} 的 settings 不允许携带 {_v0}：Codex 可执行文件等只能在本地界面「系统设置 → Codex」配置')
    _v1 = settings.get('end_image')
    if _v1 and (not _v4.capabilities.supports_end_image):
        raise ValueError(f'平台 {platform} 不支持尾帧图（首尾帧模式仅 Flow/Vidu）')
    settings = _v4.normalize_settings(settings)
    _v6 = settings.get('naming_template')
    if _v6:
        _v5 = output_naming.validate_template(str(_v6))
        if _v5:
            raise ValueError('命名模板不合法：' + '；'.join(_v5))
    return settings

def _validate_assignment(mapping: dict, where: str) -> None:
    _v0 = mapping.get('assigned_account_id')
    if _v0 is not None and (not isinstance(_v0, str)):
        raise ValueError(f'{where} assigned_account_id 必须是字符串')
    _v2 = mapping.get('account_group')
    if _v2 is not None:
        if not isinstance(_v2, str):
            raise ValueError(f'{where} account_group 必须是字符串')
        if len(_v2.strip()) > 64:
            raise ValueError(f'{where} account_group 长度不可超过 64 字符')
    _v3 = mapping.get('max_retries')
    if _v3 is not None:
        if isinstance(_v3, bool) or not isinstance(_v3, int) or (not 0 <= _v3 <= 20):
            raise ValueError(f'{where} max_retries 必须是 0..20 的整数')
    _v1 = str(mapping.get('assignment_fallback') or '')
    if _v1 not in ('', 'wait', 'auto'):
        raise ValueError(f'{where} assignment_fallback 只能是 wait/auto，收到 {_v1!r}')

def _reject_cli_assignment(platform: str, mapping: dict) -> None:
    if not mapping.get('assigned_account_id'):
        return
    try:
        _v0 = get_meta(platform)
    except KeyError:
        return
    if _v0.is_cli:
        raise ValueError(f'平台 {platform} 是 CLI 平台（Codex），无浏览器账号，不可指定 assigned_account_id；并发由 platforms.codex.workers 控制')

def validate_batch_request(req: dict) -> dict:
    req = dict(req or {})
    _reject_command_fields(req, '请求')
    _validate_assignment(req, '请求')
    _v5 = req.get('platform') or 'flow'
    req['platform'] = _v5
    _reject_cli_assignment(_v5, req)
    if not req.get('prompts') and (not req.get('products')):
        raise ValueError('prompts 与 products 至少给一个')
    _v14 = dict(req.get('settings') or {})
    for _v3 in ('download_resolution', 'naming_template'):
        if req.get(_v3) and _v3 not in _v14:
            _v14[_v3] = req[_v3]
    if req.get('end_image'):
        _v14.setdefault('end_image', req['end_image'])
    req['settings'] = validate_settings(_v5, _v14)
    _v2 = str(req['settings'].get('mode') or '').strip() in ('图生词', '对话', '提词') or str(req.get('account_group') or '').strip() == '生词组'
    if not _v2 and req.get('prompts'):
        from flow_studio.core.viral_prompt_parser import sanitize_outgoing_prompt_banners
        _v8 = [str(_v4 or '') for _v4 in req.get('prompts') or []]
        _v0 = sanitize_outgoing_prompt_banners(_v8)
        if not _v0 and (not req.get('products')):
            raise ValueError('提示词仅包含无效章节标题头（如 === GENERATED IMAGE PROMPTS ===），已拦截生图提交')
        req['prompts'] = _v0
    _v7 = []
    for _v6 in req.get('products') or []:
        _v6 = dict(_v6)
        _reject_command_fields(_v6, 'products[]')
        _v13 = []
        for _v9 in _v6.get('segments') or []:
            _v9 = dict(_v9)
            _reject_command_fields(_v9, 'products[].segments[]')
            _validate_assignment(_v9, 'products[].segments[]')
            _v11 = _v9.get('platform') or _v5
            _v12 = dict(_v9.get('settings') or {})
            if _v9.get('end_image'):
                _v12.setdefault('end_image', _v9['end_image'])
            if _v12:
                _v9['settings'] = validate_settings(_v11, _v12)
            elif _v9.get('platform'):
                validate_settings(_v11, {})
            _v10 = str((_v9.get('settings') or {}).get('mode') or '').strip() in ('图生词', '对话', '提词') or str(_v9.get('account_group') or '').strip() == '生词组'
            if not _v10 and _v9.get('prompt'):
                from flow_studio.core.viral_prompt_parser import sanitize_outgoing_prompt_banners
                _v1 = sanitize_outgoing_prompt_banners([str(_v9['prompt'])])
                if not _v1:
                    continue
                _v9['prompt'] = _v1[0]
            _v13.append(_v9)
        if _v13 or 'segments' in _v6:
            _v6['segments'] = _v13
        _v7.append(_v6)
    if _v7 or 'products' in req:
        req['products'] = _v7
    return req

def validate_task_rows(rows: list[dict]) -> list[dict]:
    _v0 = []
    for _v1 in rows or []:
        _v1 = dict(_v1)
        _reject_command_fields(_v1, '任务行')
        _validate_assignment(_v1, '任务行')
        _v2 = dict(_v1.get('settings') or {})
        if _v1.get('end_image'):
            _v2.setdefault('end_image', _v1['end_image'])
        _reject_cli_assignment(_v1.get('platform') or 'flow', _v1)
        _v1['settings'] = validate_settings(_v1.get('platform') or 'flow', _v2)
        _v0.append(_v1)
    return _v0
