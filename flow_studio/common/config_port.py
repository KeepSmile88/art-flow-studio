#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import copy
import json
import re
import zipfile
from pathlib import Path
from flow_studio.common.app_meta import APP_NAME, APP_VERSION, format_version
SENSITIVE_HINTS = ('token', 'password', 'secret', 'credential', 'api_key', 'apikey', 'private_key')
FORMAT_VERSION = 1
PROTECTED_IMPORT_KEYS = frozenset({'output.post_command', 'output.batch_command', 'downloader.yt_dlp_path', 'downloader.ffmpeg_path', 'downloader.deno_path', 'browser.attach_chrome_path', 'api.host', 'api.port', 'mcp.host', 'mcp.port', 'mcp.mode', 'mcp.transport', 'mcp.readonly', 'mcp.enabled', 'general.autostart', 'general.ssrf_allowlist', 'downloader.cookies_from_browser', 'api.token', 'mcp.token', 'general.output_dir', 'downloader.output_dir', 'output.staging_dir', 'output.staging_dirs', 'upscaler.models_dir', 'upscaler.output_dir', 'upscaler.model_path', 'color_studio.models_dir', 'color_studio.luts_dir', 'color_studio.output_dir', 'qa_scorer.models_dir', 'prompt_lab.models_dir', 'api.readonly', 'api.webhook_url', 'qc.qc_http_url', 'qc.qc_cli_executable', 'qc.qc_cli_args', 'prompt_lab.llm_base_url'})

def is_protected_key(dotted: str) -> bool:
    _v0 = str(dotted or '').lower()
    if _v0 in PROTECTED_IMPORT_KEYS:
        return True
    _v1 = _v0.split('.')
    if _v1[0] in ('proxy', 'extension'):
        return True
    return len(_v1) == 3 and _v1[0] == 'platforms' and (_v1[2] == 'output_dir')
ALLOWED_EXTRA_NAMES = frozenset({'prompt_templates.json', 'skill_packs/index.json'})
SENSITIVE_VALUE_KEYS = frozenset({'proxy.url', 'proxy.ports'})
MAX_BUNDLE_ENTRIES = 100
MAX_BUNDLE_FILE_BYTES = 10 * 1024 * 1024
MAX_BUNDLE_TOTAL_BYTES = 20 * 1024 * 1024
_URL_CRED_RE = re.compile('(?://|^)[^/\\s:@]+:[^/\\s@]+@[^/\\s]+(?::\\d+)?(?:/|\\s|$)')
_DRIVE_RE = re.compile('^[A-Za-z]:')

def is_sensitive_key(dotted: str) -> bool:
    lowered = dotted.lower()
    return lowered in SENSITIVE_VALUE_KEYS or any((hint in lowered for hint in SENSITIVE_HINTS))

def _value_has_url_credentials(value) -> bool:
    if isinstance(value, str):
        return bool(_URL_CRED_RE.search(value))
    if isinstance(value, (list, tuple)):
        return any((_value_has_url_credentials(v) for v in value))
    if isinstance(value, dict):
        return any((_value_has_url_credentials(v) for v in value.values()))
    return False

def safe_extra_name(name: str) -> str | None:
    _v3 = str(name or '').replace('\\', '/').strip()
    if not _v3 or '\x00' in _v3 or _v3.startswith('/') or _DRIVE_RE.match(_v3):
        return None
    _v1 = [_v2 for _v2 in _v3.split('/') if _v2 not in ('', '.')]
    if not _v1 or any((_v2 == '..' or _DRIVE_RE.match(_v2) for _v2 in _v1)):
        return None
    _v0 = '/'.join(_v1)
    if _v0.lower() not in ALLOWED_EXTRA_NAMES:
        return None
    return _v0.lower()

def safe_extra_target(config_dir, name: str) -> Path | None:
    _v1 = safe_extra_name(name)
    if _v1 is None:
        return None
    _v0 = Path(config_dir).resolve()
    _v2 = (_v0 / _v1).resolve()
    if _v2 == _v0 or not _v2.is_relative_to(_v0):
        return None
    return _v2

def flatten(data: dict, prefix: str='') -> dict:
    _v1 = {}
    for _v2, _v3 in (data or {}).items():
        _v0 = f'{prefix}.{_v2}' if prefix else str(_v2)
        if isinstance(_v3, dict):
            _v1.update(flatten(_v3, _v0))
        else:
            _v1[_v0] = _v3
    return _v1

def strip_sensitive(data: dict) -> tuple[dict, list[str]]:
    removed = []

    def walk(node, prefix=''):
        _v3 = {}
        for _v2, _v5 in (node or {}).items():
            _v0 = f'{prefix}.{_v2}' if prefix else str(_v2)
            if _v0.lower() in SENSITIVE_VALUE_KEYS:
                if isinstance(_v5, (list, tuple)):
                    _v1 = [_v4 for _v4 in _v5 if not _value_has_url_credentials(_v4)]
                    if len(_v1) != len(_v5):
                        removed.append(_v0)
                    _v3[_v2] = copy.deepcopy(_v1)
                    continue
                if _value_has_url_credentials(_v5):
                    removed.append(_v0)
                    continue
                _v3[_v2] = copy.deepcopy(_v5)
                continue
            if is_sensitive_key(_v0) or (not isinstance(_v5, dict) and _value_has_url_credentials(_v5)):
                removed.append(_v0)
                continue
            _v3[_v2] = walk(_v5, _v0) if isinstance(_v5, dict) else copy.deepcopy(_v5)
        return _v3
    return (walk(data), removed)

def strip_protected(data: dict) -> tuple[dict, list[str]]:
    removed = []

    def walk(node, prefix=''):
        _v2 = {}
        for _v1, _v3 in (node or {}).items():
            _v0 = f'{prefix}.{_v1}' if prefix else str(_v1)
            if is_protected_key(_v0):
                removed.append(_v0)
                continue
            _v2[_v1] = walk(_v3, _v0) if isinstance(_v3, dict) else copy.deepcopy(_v3)
        return _v2
    return (walk(data), removed)

def sections_of(data: dict) -> list[str]:
    return sorted((data or {}).keys())

def export_bundle(config_data: dict, out_path: str | Path, sections: list[str] | None=None, include_sensitive: bool=False, password: str='', extras: dict[str, bytes] | None=None) -> dict:
    _v2 = copy.deepcopy(config_data or {})
    if sections:
        _v2 = {_v3: _v10 for _v3, _v10 in _v2.items() if _v3 in sections}
    _v2, _v6 = strip_protected(_v2)
    _v8 = []
    if not include_sensitive:
        _v2, _v8 = strip_sensitive(_v2)
    elif not password:
        raise ValueError('含敏感字段导出必须设置加密口令（token/凭据明文进分享包会被任何拿到文件的人读走）')
    _v4 = {'app': APP_NAME, 'app_version': APP_VERSION, 'format_version': FORMAT_VERSION, 'sections': sections_of(_v2), 'includes_sensitive': bool(include_sensitive), 'encrypted': bool(password), 'stripped_sensitive_keys': _v8, 'stripped_protected_keys': _v6}
    _v7 = f"{APP_NAME} 配置预设包 {format_version(APP_VERSION)}\n包含节：{', '.join(_v4['sections'])}\n" + ('含敏感字段且已口令加密，导入需口令。\n' if include_sensitive else '敏感字段（token/凭据）已剔除，可安全分享。\n') + '导入：设置页或输出与接口页「导入配置」，预览差异确认后生效。\n'
    out_path = Path(out_path)
    with zipfile.ZipFile(out_path, 'w', zipfile.ZIP_DEFLATED) as _v0:
        _v0.writestr('manifest.json', json.dumps(_v4, ensure_ascii=False, indent=2))
        _v0.writestr('README.txt', _v7)
        if password:
            from flow_studio.common.vault import encrypt_blob
            _v0.writestr('config.enc', encrypt_blob(password, json.dumps(_v2, ensure_ascii=False).encode()))
        else:
            _v0.writestr('config.json', json.dumps(_v2, ensure_ascii=False, indent=2))
        for _v5, _v1 in (extras or {}).items():
            _v9 = safe_extra_name(_v5)
            if _v9 is None:
                raise ValueError(f'附件路径不合法：{_v5}')
            if len(_v1) > MAX_BUNDLE_FILE_BYTES:
                raise ValueError(f'附件过大：{_v5}')
            _v0.writestr(f'extras/{_v9}', _v1)
    return _v4

def _read_capped(archive, info) -> bytes:
    if info.file_size > MAX_BUNDLE_FILE_BYTES:
        raise ValueError(f'预设包条目过大：{info.filename}（>{MAX_BUNDLE_FILE_BYTES} 字节）')
    _v1, _v3 = ([], 0)
    with archive.open(info) as _v2:
        while True:
            _v0 = _v2.read(64 * 1024)
            if not _v0:
                break
            _v3 += len(_v0)
            if _v3 > MAX_BUNDLE_FILE_BYTES:
                raise ValueError(f'预设包条目过大：{info.filename}')
            _v1.append(_v0)
    return b''.join(_v1)

def read_bundle(path: str | Path, password: str=''):
    with zipfile.ZipFile(path) as _v0:
        _v6 = _v0.infolist()
        if len(_v6) > MAX_BUNDLE_ENTRIES:
            raise ValueError(f'预设包条目过多（>{MAX_BUNDLE_ENTRIES}），拒绝导入')
        if sum((i.file_size for i in _v6)) > MAX_BUNDLE_TOTAL_BYTES:
            raise ValueError('预设包解压总量过大，拒绝导入（Zip 炸弹防护）')
        _v2 = {}
        for _v5 in _v6:
            if _v5.filename in _v2:
                raise ValueError(f'预设包含重复条目：{_v5.filename}')
            _v2[_v5.filename] = _v5
        if 'manifest.json' not in _v2:
            raise ValueError('不是配置预设包（缺 manifest.json）')
        _v7 = json.loads(_read_capped(_v0, _v2['manifest.json']))
        if not isinstance(_v7, dict):
            raise ValueError('预设包 manifest 不合法')
        if _v7.get('format_version', 0) > FORMAT_VERSION:
            raise ValueError(f"预设包格式版本 {_v7.get('format_version')} 高于本程序支持的 {FORMAT_VERSION}，请升级程序")
        if 'config.enc' in _v2:
            if not password:
                raise ValueError('预设包已加密，导入需输入口令')
            from flow_studio.common.vault import decrypt_blob
            try:
                _v9 = decrypt_blob(password, _read_capped(_v0, _v2['config.enc']))
            except ValueError:
                raise
            except Exception:
                raise ValueError('口令不正确或包已损坏')
            _v3 = json.loads(_v9.decode())
        elif 'config.json' in _v2:
            _v3 = json.loads(_read_capped(_v0, _v2['config.json']))
        else:
            raise ValueError('预设包缺 config.json/config.enc')
        if not isinstance(_v3, dict):
            raise ValueError('预设包 config 不合法')
        _v4 = {}
        _v11 = 0
        for _v5 in _v6:
            _v8 = _v5.filename
            if not _v8.startswith('extras/') or _v8.endswith('/'):
                continue
            _v10 = safe_extra_name(_v8[len('extras/'):])
            if _v10 is None:
                raise ValueError(f'预设包附件路径不合法：{_v8}')
            _v1 = _read_capped(_v0, _v5)
            _v11 += len(_v1)
            if _v11 > MAX_BUNDLE_TOTAL_BYTES:
                raise ValueError('预设包附件总量过大，拒绝导入')
            _v4[_v10] = _v1
    return (_v7, _v3, _v4)

def _contains_null(value) -> bool:
    if value is None:
        return True
    if isinstance(value, (list, tuple)):
        return any((_contains_null(v) for v in value))
    if isinstance(value, dict):
        return any((_contains_null(v) for v in value.values()))
    return False

def is_dynamic_known_key(key: str) -> bool:
    _v0 = str(key or '').split('.')
    if len(_v0) == 3 and _v0[:2] == ['output', 'naming_schemes']:
        return bool(_v0[2])
    return len(_v0) == 4 and _v0[:3] == ['platforms', 'vidu', 'pricing'] and bool(_v0[3])

def _is_known_key(key: str, known_keys) -> bool:
    return known_keys is None or key in known_keys or is_dynamic_known_key(key)
EXTRA_KNOWN_KEYS = frozenset({'general.ssrf_proxy_remote_dns', 'general.pause_wait_timeout_sec', 'general.plugin_poll_sec', 'ui.main_geometry', 'ui.main_maximized', 'ui.mini_geometry', 'ui.mini_maximized', 'ui.help_geometry', 'ui.help_maximized', 'ui.frame_geometry', 'ui.frame_maximized', 'ui.gallery_geometry', 'ui.gallery_maximized', 'ui.gallery_stats_geometry', 'ui.gallery_stats_maximized', 'ui.transcribe_geometry', 'ui.transcribe_maximized', 'ui.log_viewer_geometry', 'ui.log_viewer_maximized', 'ui.upscaler_geometry', 'ui.upscaler_maximized', 'general.upscaler_always_on_top', 'upscaler.splitter_sizes', 'ui.color_studio_geometry', 'ui.color_studio_maximized', 'general.color_studio_always_on_top', 'color_studio.splitter_sizes', 'color_studio.v_splitter_sizes', 'ui.image_qa_geometry', 'ui.image_qa_maximized', 'general.image_qa_always_on_top', 'image_qa.splitter_sizes', 'image_qa.custom_objects_query', 'ui.prompt_lab_geometry', 'ui.prompt_lab_maximized', 'general.prompt_lab_always_on_top', 'prompt_lab.context_preset', 'prompt_lab.llm_provider', 'prompt_lab.llm_model', 'prompt_lab.llm_timeout_sec', 'upscaler.portrait_skin_refine', 'upscaler.portrait_refine_strength', 'upscaler.fit_mode', 'upscaler.face_enhance', 'upscaler.face_enhance_weight', 'ui.font_family', 'ui.font_size', 'ui.eye_rest_minutes', 'ui.show_advanced_settings', 'ui.hide_welcome_disclaimer', 'ui.disclaimer_accepted', 'ui.skip_dep_wizard_prompt', 'ui.prompt_hidden_columns', 'ui.tip_batch_seen', 'ui.recent_dirs', 'ui.batch_splitter_sizes', 'ui.download_splitter_sizes_v17', 'ui.drive_splitter_sizes', 'ui.pool_column_widths_v14', 'ui.pool_splitter_sizes', 'ui.prompt_column_widths_v14', 'gallery.always_on_top', 'gdrive.share_anyone', 'downloader.output_dir', 'downloader.start_seq', 'downloader.seq_width', 'downloader.auto_transcribe', 'downloader.transcribe_model', 'transcribe.model', 'transcribe.language', 'transcribe.device', 'transcribe.compute_type', 'transcribe.batch_size', 'transcribe.align', 'transcribe.vad_method', 'transcribe.diarize', 'frames.splitter_sizes', 'browser.chrome_user_data_dir', 'general.viral_pipeline_always_on_top', 'scheduler.cli_rate_limit_backoff_sec', 'brain.agy_executable'})

def default_known_keys(current: dict | None=None) -> set[str]:
    import tomlkit
    from flow_studio.common.config_manager import DEFAULT_CONFIG
    _v0 = set(flatten(tomlkit.parse(DEFAULT_CONFIG).unwrap()))
    _v0 |= EXTRA_KNOWN_KEYS
    if current:
        _v0 |= set(flatten(current))
    return _v0

def _is_empty_sensitive(key: str, value) -> bool:
    if not is_sensitive_key(key):
        return False
    return value is None or value == '' or value == [] or (value == {})

def diff_config(current: dict, incoming: dict, known_keys: set[str] | None=None) -> dict:
    _v2, _v4 = (flatten(current), flatten(incoming))
    _v0, _v1, _v9, _v7, _v3 = ([], [], [], [], [])
    _v6 = []
    _v8 = 0
    for _v5, _v10 in sorted(_v4.items()):
        if is_protected_key(_v5):
            _v7.append(_v5)
        elif _contains_null(_v10):
            _v6.append(_v5)
        elif _is_empty_sensitive(_v5, _v10):
            _v3.append(_v5)
        elif not _is_known_key(_v5, known_keys):
            _v9.append(_v5)
        elif _v5 not in _v2:
            _v0.append({'key': _v5, 'value': _v10})
        elif _v2[_v5] != _v10:
            _v1.append({'key': _v5, 'from': _v2[_v5], 'to': _v10})
        else:
            _v8 += 1
    return {'added': _v0, 'changed': _v1, 'unknown': _v9, 'same': _v8, 'protected': _v7, 'null': _v6, 'empty_sensitive': _v3}

def apply_config(config, incoming: dict, known_keys: set[str] | None=None) -> dict:
    _v0, _v4, _v3, _v1 = ([], [], [], [])
    _v5 = []
    for _v2, _v6 in sorted(flatten(incoming).items()):
        if is_protected_key(_v2):
            _v3.append(_v2)
            continue
        if _contains_null(_v6):
            _v5.append(_v2)
            continue
        if _is_empty_sensitive(_v2, _v6):
            _v1.append(_v2)
            continue
        if not _is_known_key(_v2, known_keys):
            _v4.append(_v2)
            continue
        config.set(_v2, _v6)
        _v0.append(_v2)
    return {'applied': _v0, 'skipped_unknown': _v4, 'skipped_protected': _v3, 'skipped_null': _v5, 'skipped_empty_sensitive': _v1}
