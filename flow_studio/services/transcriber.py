#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import errno
import hashlib
import json
import logging
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from flow_studio.common.atomic_file import atomic_write_json, path_lock, read_json_dict
from flow_studio.common.pinned_deps import CUDA_TORCH_CMD, TORCH_SPECS, TORCH_VERSION, WHISPERX_INSTALL_SPECS, WHISPERX_SPEC, WHISPERX_VERSION, dependency_conflicts, pip_install_args, version_matches
from flow_studio.common.subprocess_env import UTF8_TEXT_KWARGS, utf8_env
_log = logging.getLogger('flow_studio.transcriber')
TRANSCRIBE_LOCK = threading.RLock()
PIP_INSTALL_LOCK = threading.Lock()
_SHUTDOWN_GEN = [0]
_SHUTTING_DOWN = False
_SHUTDOWN_GEN_LOCK = threading.Lock()
_ENTRY_GEN = threading.local()

def _shutdown_generation() -> int:
    with _SHUTDOWN_GEN_LOCK:
        return _SHUTDOWN_GEN[0]

def _is_shutting_down() -> bool:
    with _SHUTDOWN_GEN_LOCK:
        return _SHUTTING_DOWN

def _shutdown_since_entry() -> bool:
    _v0 = getattr(_ENTRY_GEN, 'gen', None)
    return _v0 is not None and _v0 != _shutdown_generation()

def begin_transcribe_shutdown() -> None:
    global _SHUTTING_DOWN
    with _SHUTDOWN_GEN_LOCK:
        _SHUTDOWN_GEN[0] += 1
        _SHUTTING_DOWN = True
    shutdown_worker()

def reset_transcribe_shutdown() -> None:
    global _SHUTTING_DOWN
    with _SHUTDOWN_GEN_LOCK:
        _SHUTTING_DOWN = False
MODELS = ('tiny', 'base', 'small', 'medium', 'large-v3')
MODEL_SIZES = {'tiny': '75MB', 'base': '145MB', 'small': '500MB', 'medium': '1.5GB', 'large-v3': '3GB'}
LANGUAGES = [('自动检测', ''), ('中文', 'zh'), ('英语', 'en'), ('西班牙语', 'es'), ('意大利语', 'it'), ('法语', 'fr'), ('德语', 'de'), ('葡萄牙语', 'pt'), ('日语', 'ja'), ('韩语', 'ko'), ('俄语', 'ru'), ('阿拉伯语', 'ar')]
_LANGUAGE_NAMES = {code: name for name, code in LANGUAGES if code}
_LANGUAGE_NAMES.update({'nl': '荷兰语', 'pl': '波兰语', 'tr': '土耳其语', 'vi': '越南语', 'th': '泰语', 'id': '印尼语', 'hi': '印地语', 'uk': '乌克兰语', 'sv': '瑞典语', 'no': '挪威语', 'da': '丹麦语', 'fi': '芬兰语', 'cs': '捷克语', 'el': '希腊语', 'he': '希伯来语', 'fa': '波斯语', 'ur': '乌尔都语', 'bn': '孟加拉语', 'ta': '泰米尔语', 'te': '泰卢固语', 'ml': '马拉雅拉姆语'})

def language_label(detected: str='', specified: str='', probability=None) -> str:
    _v0 = (detected or specified or '').strip().lower()
    if not _v0:
        return '[检测语言：未知]'
    _v3 = _LANGUAGE_NAMES.get(_v0, _v0)
    _v2 = f'[检测语言：{_v3} ({_v0})'
    try:
        _v4 = float(probability)
    except (TypeError, ValueError) as _v1:
        _log.debug('语言置信度不可解析 %r：%s', probability, _v1)
        _v4 = None
    if _v4 is not None and 0 < _v4 <= 1:
        _v2 += f'，置信度 {_v4:.0%}'
    _v5 = (specified or '').strip().lower()
    if _v5:
        _v6 = _LANGUAGE_NAMES.get(_v5, _v5)
        _v2 += f'；指定：{_v6} ({_v5})'
        _v2 += '，一致' if _v5 == _v0 else '，与检测不一致'
    return _v2 + ']'

def _label_outputs(outputs: dict, specified: str) -> tuple[str, str]:
    import json as _json
    _v3, _v10, _v2 = ('', None, None)
    _v6 = outputs.get('json')
    if _v6 is not None and _v6.is_file():
        try:
            _v2 = _json.loads(_v6.read_text(encoding='utf-8', errors='replace'))
            if isinstance(_v2, dict):
                _v3 = str(_v2.get('language') or '')
                _v10 = _v2.get('language_probability')
        except (OSError, ValueError) as _v4:
            _log.debug('转写 json 读取失败 %s：%s', _v6, _v4)
            _v2 = None
    _v8 = language_label(_v3, specified, _v10)
    _v1 = (_v3 or specified or '').strip().lower()
    _v14 = outputs.get('txt')
    if _v14 is not None and _v14.is_file():
        _v0 = _v14.read_text(encoding='utf-8', errors='replace')
        if not _v0.startswith('[检测语言：'):
            _v14.write_text(_v8 + '\n\n' + _v0, encoding='utf-8')
    _v13 = outputs.get('srt')
    if _v13 is not None and _v13.is_file():
        _v0 = _v13.read_text(encoding='utf-8', errors='replace')
        _v5, _v12, _v11 = _v0.partition('\n\n')
        if _v12 and _v5.startswith('0\n00:00:00,000 --> 00:00:00,100\n[检测语言：'):
            _v13.write_text(_v11, encoding='utf-8')
    if _v2 is not None and isinstance(_v2, dict):
        _v9 = {'detected_language': _v1, 'detected_language_label': _v8}
        if _v10 is not None:
            _v9['detected_language_probability'] = _v10
        if specified:
            _v9['specified_language'] = specified.lower()
        _v9.update({_v7: _v15 for _v7, _v15 in _v2.items() if _v7 not in _v9})
        _v6.write_text(_json.dumps(_v9, ensure_ascii=False, indent=2), encoding='utf-8')
    return (_v1, _v8)

def _discard_prefetched(prefetched: dict | None) -> None:
    if prefetched and prefetched.get('wav') is not None:
        prefetched['wav'].unlink(missing_ok=True)

def model_cache_paths(model: str, home: Path | None=None) -> list[Path]:
    _v4 = f'models--Systran--faster-whisper-{model}'
    if home is not None:
        return [home / '.cache' / 'whisper' / f'{model}.pt', home / '.cache' / 'huggingface' / 'hub' / _v4]
    home = Path.home()
    _v3 = [home / '.cache' / 'whisper' / f'{model}.pt']
    for _v0 in ('HUGGINGFACE_HUB_CACHE', 'HF_HUB_CACHE'):
        _v6 = os.environ.get(_v0, '').strip()
        if _v6:
            _v3.append(Path(_v6).expanduser() / _v4)
    _v1 = os.environ.get('HF_HOME', '').strip()
    if _v1:
        _v3.append(Path(_v1).expanduser() / 'hub' / _v4)
    _v3.append(home / '.cache' / 'huggingface' / 'hub' / _v4)
    _v5: list[Path] = []
    for _v2 in _v3:
        if _v2 not in _v5:
            _v5.append(_v2)
    return _v5

def model_status(model: str, home: Path | None=None) -> dict:
    if model not in MODELS:
        raise ValueError(f'模型不合法：{model}')
    _v4 = 0
    _v0 = []
    for _v2 in model_cache_paths(model, home):
        if _v2.is_file():
            _v4 += _v2.stat().st_size
            _v0.append(_v2)
        elif _v2.is_dir():
            _v3 = sum((f.stat().st_size for f in _v2.rglob('*') if f.is_file()))
            if _v3:
                _v4 += _v3
                _v0.append(_v2)
    return {'model': model, 'size_label': MODEL_SIZES[model], 'downloaded': bool(_v0), 'bytes': _v4, 'paths': [str(_v1) for _v1 in _v0]}

def all_model_status(home: Path | None=None) -> list[dict]:
    return [model_status(_v0, home) for _v0 in MODELS]

def build_model_download_cmd(model: str, python: str | None=None) -> list[str]:
    if model not in MODELS:
        raise ValueError(f'模型不合法：{model}')
    _v0 = f"import whisperx; whisperx.load_model({model!r}, 'cpu', compute_type='int8'); print('MODEL_READY')"
    return [python or sys.executable, '-c', _v0]

def resolve_ffmpeg(configured: str='', bin_dir: str | Path | None=None) -> str:
    from flow_studio.services.video_downloader import ensure_system_binary_symlink, find_binary
    if bin_dir is not None:
        _v0 = find_binary('ffmpeg', configured or '', bin_dir)
        if _v0:
            return _v0
        if configured:
            return find_binary('ffmpeg', '', bin_dir) or ''
        return ''
    if configured and Path(configured).expanduser().is_file():
        return str(Path(configured).expanduser())
    return shutil.which('ffmpeg') or ensure_system_binary_symlink('ffmpeg', None) or ''

def resolve_ffprobe(ffmpeg: str='', bin_dir: str | Path | None=None) -> str:
    from flow_studio.services.video_downloader import ensure_system_binary_symlink
    _v6 = ('ffprobe.exe', 'ffprobe') if sys.platform.startswith('win') else ('ffprobe',)
    _v1 = []
    if ffmpeg and (os.sep in str(ffmpeg) or '/' in str(ffmpeg)):
        _v2 = Path(ffmpeg)
        _v1.append(_v2.parent)
        try:
            _v7 = _v2.resolve().parent
            if _v7 not in _v1:
                _v1.append(_v7)
        except OSError:
            pass
    if bin_dir is not None:
        _v1.append(Path(bin_dir))
    for _v3 in _v1:
        for _v5 in _v6:
            _v0 = _v3 / _v5
            if _v0.is_file():
                return str(_v0)
    _v4 = shutil.which('ffprobe')
    if _v4:
        return _v4
    return ensure_system_binary_symlink('ffprobe', bin_dir) or ''

def _popen_tracked(cmd, popen=None, **kwargs):
    _v0 = (popen or subprocess.Popen)(cmd, **kwargs)
    if popen is None:
        from flow_studio.services.video_downloader import register_external_proc
        register_external_proc(_v0)
    return _v0

def _untrack(proc, popen=None) -> None:
    if popen is None:
        from flow_studio.services.video_downloader import unregister_external_proc
        unregister_external_proc(proc)

def _kill_tree(proc) -> None:
    from flow_studio.services.video_downloader import _kill_proc_tree
    _kill_proc_tree(proc)

def download_model(model: str, on_line=None, popen=None) -> dict:
    with TRANSCRIBE_LOCK:
        return _download_model_locked(model, on_line, popen)

def _download_model_locked(model: str, on_line=None, popen=None) -> dict:
    if not installed_version():
        return {'ok': False, 'not_installed': True, 'error': INSTALL_HINT}
    _v1 = {}
    if sys.platform.startswith('win'):
        _v1['creationflags'] = subprocess.CREATE_NO_WINDOW
    from flow_studio.common.app_meta import is_frozen_binary
    _v6 = worker_python()
    if not _v6:
        if popen is None and is_frozen_binary():
            return {'ok': False, 'not_installed': True, 'error': '当前为独立打包版，未检测到已装 WhisperX 的独立 Python 解释器，无法通过主程序直接下载 WhisperX 模型。'}
        _v6 = sys.executable
    try:
        _v3 = _popen_tracked(build_model_download_cmd(model, python=_v6), popen=popen, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=utf8_env(), **UTF8_TEXT_KWARGS, **_v1)
    except OSError as _v0:
        return {'ok': False, 'error': f'模型下载无法启动：{_v0}'}
    _v5 = []
    try:
        for _v2 in _v3.stdout or []:
            _v2 = _v2.rstrip()
            if _v2:
                _v5.append(_v2)
                if on_line is not None:
                    on_line(_v2)
        _v3.wait()
    finally:
        _untrack(_v3, popen)
    _v4 = model_status(model)
    if _v3.returncode == 0 and _v4['downloaded']:
        return {'ok': True, **_v4}
    return {'ok': False, 'error': '模型下载失败（可重试）：' + ('\n'.join(_v5[-5:]) or f'退出码 {_v3.returncode}')}

def delete_model(model: str, home: Path | None=None) -> dict:
    import shutil as _sh
    _v1 = []
    for _v0 in model_cache_paths(model, home):
        if _v0.is_file():
            _v0.unlink()
            _v1.append(str(_v0))
        elif _v0.is_dir():
            _sh.rmtree(_v0)
            _v1.append(str(_v0))
    return {'ok': True, 'removed': _v1, **model_status(model, home)}
PINNED_VERSION = WHISPERX_VERSION
INSTALL_HINT = 'WhisperX 未安装（可选依赖，不影响下载）。点采集页「一键安装 WhisperX」即可（锁定组合 ' + ' '.join(WHISPERX_INSTALL_SPECS) + '；体积较大：torch+模型，CPU 版约 2GB+，模型 tiny 75MB / base 145MB / small 500MB / medium 1.5GB / large 3GB，首次运行自动下载缓存，之后离线可用）。说话人分离另需 HuggingFace token 并接受 pyannote 模型协议。'

def build_install_cmd(python: str | None=None) -> list[str]:
    return [python or sys.executable, '-m', 'pip', *pip_install_args(WHISPERX_INSTALL_SPECS)]
CUDA_TORCH_INDEX = 'https://download.pytorch.org/whl/cu128'

def installed_torch_is_cuda(version_of=None) -> bool:
    _v0 = version_of is not None
    if version_of is None:

        def version_of(package):
            try:
                from importlib import metadata
                return metadata.version(package)
            except ImportError:
                _log.debug('torch 版本查询失败', exc_info=True)
                return ''
    _v1 = version_of('torch').partition('+')[2].lower()
    if _v1.startswith('cu'):
        return True
    if _v0:
        return False
    return bool(_PROBE_CACHE.get('torch_cuda'))

def _metadata_torch_version() -> str:
    try:
        from importlib import metadata
        return metadata.version('torch')
    except ImportError:
        _log.debug('torch metadata 查询失败', exc_info=True)
        return ''

def build_install_cmds(python: str | None=None, cuda: bool=False) -> list[list[str]]:
    _v0 = python or sys.executable
    if not cuda:
        return [build_install_cmd(python)]
    return [[_v0, '-m', 'pip', *pip_install_args(TORCH_SPECS), '--index-url', CUDA_TORCH_INDEX], [_v0, '-m', 'pip', *pip_install_args([WHISPERX_SPEC])]]

def _metadata_version() -> str:
    try:
        from importlib import metadata
        return metadata.version('whisperx')
    except ImportError:
        _log.debug('可预期异常回退默认值（_metadata_version）', exc_info=True)
        return ''
_STATUS_CACHE: dict = {}

def _version_via_python(python: str) -> str:
    try:
        _v0 = subprocess.run([python, '-c', "from importlib import metadata;print(metadata.version('whisperx'))"], capture_output=True, timeout=20, env=utf8_env(), **UTF8_TEXT_KWARGS)
        return (_v0.stdout or '').strip() if _v0.returncode == 0 else ''
    except Exception:
        _log.debug('异 venv 版本查询失败', exc_info=True)
        return ''

def _is_other_python(python: str) -> bool:
    if not python:
        return False
    try:
        _v1 = os.path.normcase(str(Path(python).resolve()))
        _v0 = os.path.normcase(str(Path(sys.executable).resolve()))
    except OSError:
        _log.debug('解析解释器路径回退原始字符串：%s', python)
        _v1 = os.path.normcase(str(python))
        _v0 = os.path.normcase(str(sys.executable))
    return _v1 != _v0
WHISPERX_CONFLICT_PACKAGES = ('torch', 'torchvision', 'torchaudio', 'whisperx')

def _conflicts_via_python(python: str) -> list[str]:
    from flow_studio.common.pinned_deps import OPENCV_CONFLICT_PACKAGES
    _v1 = [*WHISPERX_CONFLICT_PACKAGES, *OPENCV_CONFLICT_PACKAGES]
    _v0 = f"import json\nfrom importlib import metadata\npkgs = {_v1!r}\nout = {{}}\nfor p in pkgs:\n    try:\n        out[p] = metadata.version(p)\n    except Exception:\n        out[p] = ''\nprint(json.dumps(out))\n"
    try:
        _v2 = subprocess.run([python, '-c', _v0], capture_output=True, timeout=20, env=utf8_env(), **UTF8_TEXT_KWARGS)
        if _v2.returncode != 0:
            return []
        versions = json.loads((_v2.stdout or '').strip() or '{}')
        if not isinstance(versions, dict):
            return []
    except Exception:
        _log.debug('独立解释器依赖冲突探测跳过：%s', python, exc_info=True)
        return []
    return dependency_conflicts(packages=WHISPERX_CONFLICT_PACKAGES, version_of=lambda pkg: str(versions.get(pkg, '') or ''))

def _conflicts_for_python(python: str='') -> list[str]:
    if _is_other_python(python):
        return _conflicts_via_python(python)
    return dependency_conflicts(packages=WHISPERX_CONFLICT_PACKAGES)

def whisperx_status(refresh: bool=False, which=None, whisperx_python: str='') -> dict:
    _v6 = which is None and (not whisperx_python)
    which = which or shutil.which
    if _v6 and _STATUS_CACHE and (not refresh):
        return dict(_STATUS_CACHE)
    _v1 = which('whisperx') or ''
    if whisperx_python:
        if _is_other_python(whisperx_python):
            _v7 = _version_via_python(whisperx_python)
        else:
            _v7 = _metadata_version()
        _v5 = {'installed': bool(_v7), 'version': _v7, 'python': whisperx_python, 'exe': _v1}
    else:
        _v8 = _metadata_version()
        if _v8:
            _v5 = {'installed': True, 'version': _v8, 'python': sys.executable, 'exe': _v1}
        else:
            _v4 = ''
            if _v1:
                for _v2 in ('python.exe', 'python'):
                    _v0 = Path(_v1).with_name(_v2)
                    if _v0.is_file():
                        _v4 = str(_v0)
                        break
            _v3 = _version_via_python(_v4) if _v4 else ''
            _v5 = {'installed': bool(_v3 or _v1), 'version': _v3, 'python': _v4, 'exe': _v1}
    _v5['pinned_version'] = PINNED_VERSION
    _v5['version_ok'] = version_matches(_v5['version'], PINNED_VERSION)
    _v5['conflicts'] = _conflicts_for_python(_v5['python'])
    if _v6:
        _STATUS_CACHE.clear()
        _STATUS_CACHE.update(_v5)
    return dict(_v5)

def installed_version(refresh: bool=False) -> str:
    return whisperx_status(refresh=refresh)['version']

def check_latest_version(timeout: float=8.0) -> dict:
    import json
    import urllib.request
    try:
        with urllib.request.urlopen('https://pypi.org/pypi/whisperx/json', timeout=timeout) as _v2:
            _v1 = json.load(_v2)['info']['version']
    except Exception as _v0:
        _log.debug('WhisperX 更新检查失败', exc_info=True)
        return {'ok': False, 'error': f'更新检查失败：{_v0}', 'pinned': PINNED_VERSION, 'installed': installed_version()}
    return {'ok': True, 'latest': _v1, 'pinned': PINNED_VERSION, 'installed': installed_version(), 'update_available': _v1 != PINNED_VERSION}

def install_whisperx(on_line=None, popen=None) -> dict:
    with TRANSCRIBE_LOCK:
        return _install_whisperx_locked(on_line, popen)

def _install_whisperx_locked(on_line=None, popen=None) -> dict:
    from flow_studio.common.app_meta import is_frozen_binary
    if popen is None and is_frozen_binary():
        return {'ok': False, 'error': '当前为独立打包版（EXE/App），不支持直接通过主程序自身执行 pip install；如需使用本地 WhisperX 语音转写，请安装独立 Python 3.12 并在设置中指定其路径。'}
    _v1 = installed_torch_is_cuda() or bool(nvidia_smi_gpu().get('name'))
    _v2 = installed_torch_is_cuda(version_of=lambda _pkg: _metadata_torch_version())
    shutdown_worker()
    _STATUS_CACHE.clear()
    _PROBE_CACHE.clear()
    _v4 = {}
    if sys.platform.startswith('win'):
        _v4['creationflags'] = subprocess.CREATE_NO_WINDOW
    _v8: list[str] = []
    _v7 = 0
    with PIP_INSTALL_LOCK:
        for _v0 in build_install_cmds(cuda=_v1):
            try:
                _v6 = _popen_tracked(_v0, popen=popen, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=utf8_env(), **UTF8_TEXT_KWARGS, **_v4)
            except OSError as _v3:
                return {'ok': False, 'error': f'安装无法启动：{_v3}'}
            try:
                for _v5 in _v6.stdout or []:
                    _v5 = _v5.rstrip()
                    if _v5:
                        _v8.append(_v5)
                        if on_line is not None:
                            on_line(_v5)
                _v6.wait()
            finally:
                _untrack(_v6, popen)
            _v7 = _v6.returncode
            if _v7 != 0:
                break
    _v9 = installed_version(refresh=True)
    if _v7 == 0 and version_matches(_v9, PINNED_VERSION):
        if _v2 and (not installed_torch_is_cuda()):
            return {'ok': False, 'error': '重装后 torch 变成了 CPU 版（CUDA 版被覆盖），请重试重装；仍失败手动执行 ' + CUDA_TORCH_CMD}
        _STATUS_CACHE.clear()
        _PROBE_CACHE.clear()
        return {'ok': True, 'version': _v9}
    if _v7 == 0:
        return {'ok': False, 'error': f"安装后版本 {_v9 or '不可读'} 与锁定版 {PINNED_VERSION} 不符（可重试重装）"}
    return {'ok': False, 'error': '安装失败（可重试）：' + ('\n'.join(_v8[-5:]) or f'退出码 {_v7}')}

def whisperx_available(which=shutil.which) -> bool:
    return bool(which('whisperx'))

def detect_device() -> str:
    try:
        import torch
        return 'cuda' if torch.cuda.is_available() else 'cpu'
    except Exception:
        _log.debug('可预期异常回退默认值（detect_device）', exc_info=True)
        return 'cpu'
DEVICE_PREFS = ('auto', 'cuda', 'cpu')
COMPUTE_TYPES = ('auto', 'float16', 'int8_float16', 'int8', 'float32')
VAD_METHODS = ('silero', 'pyannote')
_MODEL_CLASS = {'tiny': 0, 'base': 0, 'small': 1, 'medium': 2, 'large-v3': 3}
_BATCH_TABLE = [(20, [48, 32, 24, 16]), (10, [32, 24, 16, 12]), (8, [24, 16, 12, 8]), (6, [16, 12, 8, 4]), (4, [8, 8, 4, 2]), (0, [4, 4, 2, 1])]

def auto_batch_size(model: str, vram_gb: float) -> int:
    cls = _MODEL_CLASS.get(model, 1)
    for _v1, _v0 in _BATCH_TABLE:
        if vram_gb >= _v1:
            return _v0[cls]
    return 4

def resolve_perf(probe: dict | None, model: str, device_pref: str='auto', compute_pref: str='auto', batch_pref: int=0) -> dict:
    probe = probe or {}
    _v6: list[str] = []
    _v2 = bool(probe.get('cuda_available'))
    _v4 = device_pref if device_pref in DEVICE_PREFS else 'auto'
    if _v4 == 'cpu':
        _v3 = 'cpu'
    elif _v2:
        _v3 = 'cuda'
    else:
        _v3 = 'cpu'
        if _v4 == 'cuda':
            _v6.append('设置选了 CUDA 但 torch 探测不到可用 GPU，已回退 CPU（慢）；若机器有 N 卡，多半装的是 CPU 版 torch，见设置页 WhisperX 组修复指引')
    _v1 = compute_pref if compute_pref in COMPUTE_TYPES else 'auto'
    _v5 = float(probe.get('vram_gb') or 0)
    if _v1 == 'auto':
        if _v3 == 'cuda':
            _v1 = 'float16' if _v5 >= 6 else 'int8_float16'
        else:
            _v1 = 'int8'
    elif _v3 == 'cpu' and _v1 in ('float16', 'int8_float16'):
        _v6.append(f'CPU 不支持 {_v1}，已改 int8')
        _v1 = 'int8'
    _v0 = int(batch_pref or 0)
    if _v0 <= 0:
        _v0 = auto_batch_size(model, _v5) if _v3 == 'cuda' else 8
    return {'device': _v3, 'compute_type': _v1, 'batch_size': max(1, min(_v0, 64)), 'warnings': _v6}

def nvidia_smi_gpu(which=shutil.which, runner=None) -> dict:
    _v0 = which('nvidia-smi')
    if not _v0:
        return {}
    try:
        _v4 = (runner or subprocess.run)([_v0, '--query-gpu=name,memory.total', '--format=csv,noheader,nounits'], capture_output=True, timeout=10, env=utf8_env(), **UTF8_TEXT_KWARGS)
        _v1 = (_v4.stdout or '').strip().splitlines()[0]
        _v3, _, _v2 = _v1.rpartition(',')
        return {'name': _v3.strip(), 'vram_gb': round(float(_v2) / 1024, 1)}
    except Exception:
        _log.debug('nvidia-smi 探测失败', exc_info=True)
        return {}

def gpu_status_text(probe: dict | None, nvidia: dict | None=None) -> str:
    probe = probe or {}
    if not probe.get('whisperx_version'):
        _v2 = str(probe.get('error') or '').strip()
        _v1 = [str(_v0) for _v0 in probe.get('conflicts') or []]
        if _v2 or _v1:
            _v4 = []
            if _v2:
                _v4.append(f'WhisperX worker 不可用：{_v2}')
            if _v1:
                _v4.append('⚠ ' + '；'.join(_v1))
            _v4.append('点「重装」拉回锁定组合')
            return '；'.join(_v4)
        return 'WhisperX 未安装'
    _v3 = ''
    _v5 = str(probe.get('torch_version') or '')
    if _v5 and (not version_matches(_v5, TORCH_VERSION)):
        _v3 = f'；⚠ torch {_v5} 与锁定版 {TORCH_VERSION} 不符，点「重装」拉回组合'
    _v1 = [_v0 for _v0 in probe.get('conflicts') or [] if 'torch ' not in _v0 or not _v3]
    if _v1:
        _v3 += '；⚠ ' + '；'.join(_v1)
    if probe.get('cuda_available'):
        return f"GPU {probe.get('device_name') or 'CUDA'} {probe.get('vram_gb') or '?'}GB · torch {probe.get('torch_version') or '?'}（CUDA {probe.get('torch_cuda') or '?'}）" + _v3
    if nvidia and nvidia.get('name'):
        return f"检测到 {nvidia['name']} {nvidia.get('vram_gb') or '?'}GB，但 torch 是 CPU 版（{probe.get('torch_version') or '?'}），转录只能跑 CPU 会很慢；修复：在程序 venv 里执行 " + CUDA_TORCH_CMD + ' 后重启程序'
    return f"未检测到可用 GPU，CPU 转录（torch {probe.get('torch_version') or '?'}）；medium 模型 CPU 较慢，可换 small 或装 CUDA 版 torch" + _v3

class WorkerDied(RuntimeError):
    pass
_WRITE_FAIL_GRACE_SEC = 2.0
_KILL_CONFIRM_SEC = 5.0

def _write_fail_kind(e: BaseException) -> str:
    if isinstance(e, BrokenPipeError):
        return 'BrokenPipe（读端已关闭）'
    if isinstance(e, ValueError):
        return 'ValueError（stdin 已关闭）'
    if getattr(e, 'errno', None) == errno.EINVAL:
        return 'EINVAL（句柄失效，进程可能仍活）'
    return f"{type(e).__name__} errno={getattr(e, 'errno', None)}"

class _WorkerClient:

    def __init__(self, python: str, cmd: list[str] | None=None):
        self.python = python
        self._cmd = cmd
        self._proc = None
        self._lock = threading.RLock()
        self._state_lock = threading.Lock()
        self._queue = None
        self._tail: list[str] = []
        self._seq = 0
        self._probe_cache: dict | None = None

    def _start(self) -> None:
        from flow_studio.common.app_meta import app_launch_argv, is_frozen_binary
        _v7 = Path(__file__).resolve().parents[2]
        if self._cmd:
            _v0 = self._cmd
        elif is_frozen_binary() and (not _is_other_python(self.python)):
            _v0 = app_launch_argv('--transcribe-worker', python_exe=self.python, frozen=True)
        else:
            _v0 = [self.python, '-m', 'flow_studio.services.transcribe_worker']
        _v4 = {}
        if sys.platform.startswith('win'):
            _v4['creationflags'] = subprocess.CREATE_NO_WINDOW
        _v2 = utf8_env({'PYTHONPATH': str(_v7)})
        try:
            _v5 = _popen_tracked(_v0, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(_v7), env=_v2, **UTF8_TEXT_KWARGS, **_v4)
        except OSError as _v1:
            raise WorkerDied(f'worker 无法启动：{_v1}') from _v1
        _v6: queue.Queue = queue.Queue()
        with self._state_lock:
            self._proc, self._queue = (_v5, _v6)
        threading.Thread(target=self._reader, args=(_v5, _v6), daemon=True, name='whisperx-worker-out').start()
        threading.Thread(target=self._drain_stderr, args=(_v5,), daemon=True, name='whisperx-worker-err').start()
        try:
            _v3 = _v6.get(timeout=120)
        except queue.Empty as _v1:
            self._retire(_v5, grace=0.5, force_clear=True)
            raise WorkerDied(f'worker 启动超时：{self._tail_text()}') from _v1
        if _v3 is None or _v3.get('type') != 'ready':
            self._retire(_v5, grace=0.5, force_clear=True)
            raise WorkerDied(f'worker 启动失败：{self._tail_text()}')

    def _reader(self, proc=None, q=None) -> None:
        proc = proc if proc is not None else self._proc
        q = q if q is not None else self._queue
        try:
            for _v0 in proc.stdout or []:
                _v0 = _v0.strip()
                if not _v0:
                    continue
                try:
                    _v1 = json.loads(_v0)
                except ValueError:
                    _log.debug('worker 非 JSON 协议行：%s', _v0[:200])
                    self._tail.append(_v0)
                    continue
                if isinstance(_v1, dict):
                    q.put(_v1)
                else:
                    self._tail.append(_v0)
        except Exception:
            _log.debug('worker stdout 读线程结束', exc_info=True)
        finally:
            if q is not None:
                q.put(None)

    def _drain_stderr(self, proc=None) -> None:
        proc = proc if proc is not None else self._proc
        try:
            for _v0 in proc.stderr or []:
                _v0 = _v0.rstrip()
                if _v0:
                    self._tail.append(_v0)
                    del self._tail[:-30]
        except Exception:
            _log.debug('worker stderr 读线程结束', exc_info=True)

    def _tail_text(self) -> str:
        return '\n'.join(self._tail[-5:]) or '无输出'

    @property
    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _confirm_dead(self, proc, grace: float) -> bool:
        if proc.poll() is not None:
            return True
        try:
            proc.wait(timeout=grace)
            return True
        except subprocess.TimeoutExpired:
            _log.debug('worker 宽限 %.1fs 内未退出，强杀 pid=%s', grace, getattr(proc, 'pid', '?'))
        except OSError:
            _log.debug('worker wait 异常', exc_info=True)
            return proc.poll() is not None
        try:
            _kill_tree(proc)
        except Exception:
            _log.debug('worker 强杀失败', exc_info=True)
        try:
            proc.wait(timeout=_KILL_CONFIRM_SEC)
            return True
        except (subprocess.TimeoutExpired, OSError):
            _log.warning('worker 强杀后仍无法确认退出 pid=%s', getattr(proc, 'pid', '?'))
            return proc.poll() is not None

    def _retire(self, proc, grace: float, force_clear: bool=False) -> bool:
        _v0 = self._confirm_dead(proc, grace)
        if _v0 or force_clear:
            with self._state_lock:
                if self._proc is proc:
                    self._proc, self._queue = (None, None)
                    self._probe_cache = None
        if _v0:
            _untrack(proc)
        return _v0

    @staticmethod
    def _write(proc, payload: str) -> None:
        proc.stdin.write(payload)
        proc.stdin.flush()

    def request(self, req: dict, on_progress=None, timeout: float=3600) -> dict:
        with self._lock:
            if not self.alive:
                if _shutdown_since_entry():
                    raise WorkerDied('程序正在停机，不再拉起转录 worker')
                self._start()
                self._probe_cache = None
            _v5, _v6 = (self._proc, self._queue)
            self._seq += 1
            _v8 = self._seq
            _v4 = json.dumps({'id': _v8, **req}, ensure_ascii=False) + '\n'
            try:
                self._write(_v5, _v4)
            except (OSError, ValueError) as _v1:
                _log.warning('worker 写入失败（%s）：%s，退役后重发一次', _write_fail_kind(_v1), _v1)
                if not self._retire(_v5, grace=_WRITE_FAIL_GRACE_SEC):
                    raise WorkerDied('worker 写入失败且无法确认旧进程已退出，为防双执行不重发：' + self._tail_text()) from _v1
                if _shutdown_since_entry():
                    raise WorkerDied('程序正在停机，不再拉起转录 worker') from _v1
                self._start()
                self._probe_cache = None
                _v5, _v6 = (self._proc, self._queue)
                try:
                    self._write(_v5, _v4)
                except (OSError, ValueError) as _v2:
                    _log.warning('worker 重发写入仍失败（%s）：%s', _write_fail_kind(_v2), _v2)
                    self._retire(_v5, grace=_WRITE_FAIL_GRACE_SEC)
                    raise WorkerDied(f'worker 写入失败：{_v2}') from _v2
            _v0 = time.monotonic() + timeout
            while True:
                _v7 = _v0 - time.monotonic()
                if _v7 <= 0:
                    if self._proc is _v5:
                        self.shutdown()
                    else:
                        self._retire(_v5, grace=0)
                    raise WorkerDied('worker 请求超时，已终止该 worker')
                try:
                    _v3 = _v6.get(timeout=min(_v7, 30))
                except queue.Empty:
                    if _v5.poll() is not None:
                        raise WorkerDied('worker 已退出：' + self._tail_text()) from None
                    continue
                if _v3 is None:
                    raise WorkerDied('worker 已退出：' + self._tail_text())
                if _v3.get('type') == 'progress':
                    if on_progress is not None and _v3.get('msg'):
                        on_progress(_v3['msg'])
                    continue
                if _v3.get('id') == _v8:
                    return _v3

    def probe(self, refresh: bool=False) -> dict:
        if self._probe_cache is None or refresh:
            _v0 = self.request({'cmd': 'probe'}, timeout=180)
            if _v0.get('ok') and _v0.get('whisperx_version'):
                self._probe_cache = _v0
            return _v0
        return self._probe_cache

    def shutdown(self) -> None:
        with self._state_lock:
            _v1 = self._proc
            if _v1 is not None:
                self._proc, self._queue = (None, None)
                self._probe_cache = None
        if _v1 is None:
            return
        try:
            if _v1.poll() is None:
                self._write(_v1, '{"cmd":"shutdown"}\n')
                _v1.wait(timeout=5)
        except Exception as _v0:
            _log.debug('worker 优雅停机失败（%s）：%s，强杀', _write_fail_kind(_v0), _v0)
            try:
                _kill_tree(_v1)
                _v1.wait(timeout=_KILL_CONFIRM_SEC)
            except Exception:
                _log.debug('worker 强杀失败', exc_info=True)
        finally:
            _untrack(_v1)
_WORKER: _WorkerClient | None = None
_WORKER_LOCK = threading.Lock()
_ATEXIT_REGISTERED = False

def get_worker(python: str) -> _WorkerClient:
    global _WORKER, _ATEXIT_REGISTERED
    with _WORKER_LOCK:
        if _WORKER is None or _WORKER.python != python:
            if _WORKER is not None:
                _WORKER.shutdown()
            _WORKER = _WorkerClient(python)
            if not _ATEXIT_REGISTERED:
                import atexit
                atexit.register(shutdown_worker)
                _ATEXIT_REGISTERED = True
        return _WORKER

def shutdown_worker() -> None:
    global _WORKER
    with _WORKER_LOCK:
        if _WORKER is not None:
            _WORKER.shutdown()
            _WORKER = None

def worker_python(which=shutil.which) -> str:
    _v0 = whisperx_status(which=None if which is shutil.which else which)
    if _v0['installed'] and _v0['python']:
        return _v0['python']
    return ''
_PROBE_CACHE: dict = {}
_PROBE_CACHE_AT = [0.0]
_PROBE_LOCK = threading.Lock()
_PROBE_FAIL_TTL_SEC = 30.0

def _probe_cache_fresh() -> bool:
    if not _PROBE_CACHE:
        return False
    if _PROBE_CACHE.get('ok') and _PROBE_CACHE.get('whisperx_version'):
        return True
    return time.monotonic() - _PROBE_CACHE_AT[0] < _PROBE_FAIL_TTL_SEC

def probe_gpu(refresh: bool=False, whisperx_python: str='') -> dict:
    if not refresh and (not whisperx_python):
        with _PROBE_LOCK:
            if _probe_cache_fresh():
                return dict(_PROBE_CACHE)
    if not TRANSCRIBE_LOCK.acquire(blocking=False):
        return {'ok': False, 'busy': True, 'status_text': 'WhisperX 安装/转录进行中，GPU 探测已跳过，完成后重开本页刷新'}
    try:
        return _probe_gpu_locked(refresh=refresh, whisperx_python=whisperx_python)
    finally:
        TRANSCRIBE_LOCK.release()

def _probe_gpu_locked(refresh: bool=False, whisperx_python: str='') -> dict:
    with _PROBE_LOCK:
        if _probe_cache_fresh() and (not refresh) and (not whisperx_python):
            return dict(_PROBE_CACHE)
        _v1: dict = {}
        _v2 = whisperx_python or worker_python()
        if _v2 and (not _is_shutting_down()):
            try:
                _v1 = dict(get_worker(_v2).probe(refresh=refresh))
            except WorkerDied as _v0:
                _log.debug('GPU 探测 worker 不可用：%s', _v0)
                _v1 = {'ok': False, 'error': str(_v0)}
        _v1['conflicts'] = _conflicts_for_python(_v2)
        _v1['nvidia'] = nvidia_smi_gpu()
        _v1['status_text'] = gpu_status_text(_v1, _v1['nvidia'])
        if not whisperx_python:
            _PROBE_CACHE.clear()
            _PROBE_CACHE.update(_v1)
            _PROBE_CACHE_AT[0] = time.monotonic()
            return dict(_PROBE_CACHE)
        return dict(_v1)

def build_extract_cmd(ffmpeg: str, video: str | Path, wav: str | Path) -> list[str]:
    return [ffmpeg, '-y', '-i', str(Path(video).resolve()), '-vn', '-ac', '1', '-ar', '16000', str(Path(wav).resolve())]

def build_whisperx_cmd(exe: str, wav: str | Path, out_dir: str | Path, model: str='small', language: str='', device: str='cpu', diarize: bool=False, hf_token: str='', batch_size: int=0, compute_type: str='', vad_method: str='', align: bool=True) -> list[str]:
    if model not in MODELS:
        raise ValueError(f"模型不合法：{model}（可选 {'/'.join(MODELS)}）")
    _v0 = [exe, str(Path(wav).resolve()), '--model', model, '--output_dir', str(Path(out_dir).resolve()), '--output_format', 'all', '--device', device, '--compute_type', compute_type or ('float16' if device == 'cuda' else 'int8')]
    if batch_size and batch_size > 0:
        _v0 += ['--batch_size', str(int(batch_size))]
    if vad_method in VAD_METHODS:
        _v0 += ['--vad_method', vad_method]
    if not align:
        _v0.append('--no_align')
    if language:
        _v0 += ['--language', language]
    if diarize:
        _v0.append('--diarize')
    _ = hf_token
    return _v0

def clear_transcribe_history(history_path: str | Path | None, timeout: float | None=None) -> int:
    if timeout is None:
        _v0 = TRANSCRIBE_LOCK.acquire()
    else:
        _v3 = float(timeout)
        if _v3 <= 0:
            _v0 = TRANSCRIBE_LOCK.acquire(blocking=False)
        else:
            _v0 = TRANSCRIBE_LOCK.acquire(timeout=_v3)
    if not _v0:
        raise RuntimeError('当前正在执行转录或环境安装，请完成后再清空历史')
    try:
        if history_path is None:
            return 0
        _v2 = Path(history_path)
        with path_lock(_v2):
            _v1 = len(read_json_dict(_v2))
            atomic_write_json(_v2, {})
            return _v1
    finally:
        TRANSCRIBE_LOCK.release()

def transcript_paths(video: str | Path) -> dict[str, Path]:
    video = Path(video)
    return {_v0: video.with_suffix(f'.{_v0}') for _v0 in ('txt', 'srt', 'json')}

def _release_created(created: list[Path]) -> None:
    for _v1 in created:
        try:
            _v1.unlink(missing_ok=True)
        except OSError as _v0:
            _log.debug('释放产物占位失败 %s：%s', _v1, _v0)

def _unique_outputs(video: Path) -> dict[str, Path]:
    for _v5 in range(0, 10000):
        _v7 = video.stem if _v5 == 0 else f'{video.stem}({_v5})'
        _v0 = {_v3: video.with_name(f'{_v7}.{_v3}') for _v3 in ('txt', 'srt', 'json')}
        _v1: list[Path] = []
        try:
            for _v6 in _v0.values():
                _v4 = os.open(_v6, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(_v4)
                _v1.append(_v6)
        except FileExistsError:
            _log.debug('产物名 %s 已占，换下一序号', _v7)
            _release_created(_v1)
            continue
        except OSError as _v2:
            _log.debug('产物占位失败 %s：%s', _v7, _v2)
            _release_created(_v1)
            raise
        return _v0
    raise RuntimeError(f'转写产物重名耗尽：{video}')

def _release_reserved_outputs(outputs: dict) -> None:
    for _v0 in outputs.values():
        try:
            if _v0.is_file() and _v0.stat().st_size == 0:
                _v0.unlink(missing_ok=True)
        except OSError:
            _log.debug('释放转写占位失败：%s', _v0, exc_info=True)

def _has_pyav(python: str='') -> bool:
    if not _is_other_python(python):
        try:
            import importlib.util
            return importlib.util.find_spec('av') is not None
        except Exception:
            _log.debug('探测本进程 PyAV 模块忽略异常', exc_info=True)
            return False
    try:
        _v0 = subprocess.run([python, '-c', "import av; print('OK')"], capture_output=True, timeout=15, env=utf8_env(), **UTF8_TEXT_KWARGS)
        return _v0.returncode == 0 and 'OK' in (_v0.stdout or '')
    except Exception:
        _log.debug('探测独立解释器 PyAV 模块忽略异常：%s', python, exc_info=True)
        return False

def _extract_wav_via_pyav(video: Path, wav: Path, python: str='') -> dict:
    _v9 = time.perf_counter()
    if not _is_other_python(python):
        try:
            import wave as _wave
            import av
            with av.open(str(video)) as _v1:
                if not _v1.streams.audio:
                    return {'ok': False, 'seconds': round(time.perf_counter() - _v9, 2), 'error': f'抽音频失败：文件中不含音轨（{video.name}）'}
                _v7 = av.AudioResampler(format='s16', layout='mono', rate=16000)
                with _wave.open(str(wav), 'wb') as _v10:
                    _v10.setnchannels(1)
                    _v10.setsampwidth(2)
                    _v10.setframerate(16000)
                    for _v3 in _v1.decode(audio=0):
                        for _v5 in _v7.resample(_v3):
                            _v10.writeframes(bytes(_v5.planes[0]))
                    for _v5 in _v7.resample(None):
                        _v10.writeframes(bytes(_v5.planes[0]))
            return {'ok': True, 'seconds': round(time.perf_counter() - _v9, 2)}
        except Exception as _v2:
            _log.debug('本进程内置 PyAV 抽音频失败 %s：%s', video, _v2, exc_info=True)
            return {'ok': False, 'seconds': round(time.perf_counter() - _v9, 2), 'error': f'内置 PyAV 抽音频失败：{_v2}'}
    _v0 = "import sys, wave, av\nsrc, dst = sys.argv[1], sys.argv[2]\nwith av.open(src) as c:\n    if not c.streams.audio:\n        raise RuntimeError('文件中不含音轨')\n    rs = av.AudioResampler(format='s16', layout='mono', rate=16000)\n    with wave.open(dst, 'wb') as wf:\n        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(16000)\n        for f in c.decode(audio=0):\n            for of in rs.resample(f): wf.writeframes(bytes(of.planes[0]))\n        for of in rs.resample(None): wf.writeframes(bytes(of.planes[0]))\n"
    _v4 = {}
    if sys.platform.startswith('win'):
        _v4['creationflags'] = subprocess.CREATE_NO_WINDOW
    try:
        _v6 = subprocess.run([python, '-c', _v0, str(video.resolve()), str(wav.resolve())], capture_output=True, timeout=600, env=utf8_env(), **UTF8_TEXT_KWARGS, **_v4)
        _v8 = round(time.perf_counter() - _v9, 2)
        if _v6.returncode != 0:
            return {'ok': False, 'seconds': _v8, 'error': f"内置 PyAV 抽音频失败：{(_v6.stderr or '')[-300:]}"}
        return {'ok': True, 'seconds': _v8}
    except Exception as _v2:
        _log.debug('子进程内置 PyAV 抽音频异常 %s：%s', video, _v2, exc_info=True)
        return {'ok': False, 'seconds': round(time.perf_counter() - _v9, 2), 'error': f'内置 PyAV 抽音频异常：{_v2}'}

class Transcriber:

    def __init__(self, ffmpeg: str | None=None, runner=None, which=shutil.which, configured: str='', bin_dir: str | Path | None=None, history_path: str | Path | None=None, device_pref: str='auto', compute_pref: str='auto', batch_pref: int=0, align: bool=True, vad_method: str='silero', use_worker: bool | None=None):
        self._explicit_ffmpeg = ffmpeg is not None
        self.ffmpeg = ffmpeg if ffmpeg is not None else resolve_ffmpeg(configured, bin_dir)
        self._runner = runner or self._run
        self._injected_runner = runner is not None
        self._which = which
        self.history_path = Path(history_path) if history_path else None
        self.device_pref = device_pref if device_pref in DEVICE_PREFS else 'auto'
        self.compute_pref = compute_pref if compute_pref in COMPUTE_TYPES else 'auto'
        self.batch_pref = max(0, int(batch_pref or 0))
        self.align = bool(align)
        self.vad_method = vad_method if vad_method in VAD_METHODS else 'silero'
        self.use_worker = not self._injected_runner if use_worker is None else use_worker

    @staticmethod
    def _run(cmd: list[str], env_extra: dict | None=None) -> subprocess.CompletedProcess:
        _v0 = {}
        if sys.platform.startswith('win'):
            _v0['creationflags'] = subprocess.CREATE_NO_WINDOW
        _v1 = _popen_tracked(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=utf8_env(env_extra), **UTF8_TEXT_KWARGS, **_v0)
        try:
            _v3, _v2 = _v1.communicate(timeout=3600)
        except subprocess.TimeoutExpired:
            _log.warning('子进程超时强杀：%s', cmd[0])
            _kill_tree(_v1)
            _v3, _v2 = _v1.communicate()
            raise subprocess.TimeoutExpired(cmd, 3600, output=_v3, stderr=_v2) from None
        finally:
            _untrack(_v1)
        return subprocess.CompletedProcess(cmd, _v1.returncode, _v3, _v2)

    def _call_runner(self, cmd: list[str], env_extra: dict | None=None):
        return self._runner(cmd, env_extra)

    @staticmethod
    def _fingerprint(video: Path, model: str, language: str, diarize: bool, align: bool=True) -> str:
        _v3 = video.stat()
        _v1 = hashlib.sha256()
        with video.open('rb') as _v0:
            _v1.update(_v0.read(65536))
            if _v3.st_size > 65536:
                _v0.seek(max(0, _v3.st_size - 65536))
                _v1.update(_v0.read(65536))
        _v2 = f'{video.resolve()}|{_v3.st_size}|{_v3.st_mtime_ns}|{_v1.hexdigest()}|{model}|{language}|{diarize}|align={align}'
        return hashlib.sha256(_v2.encode()).hexdigest()

    def _load_history(self) -> dict:
        if self.history_path is None:
            return {}
        return read_json_dict(self.history_path)

    def _save_history(self, history: dict) -> None:
        if self.history_path is None:
            return
        atomic_write_json(self.history_path, history)

    def clear_history(self, timeout: float | None=None) -> int:
        return clear_transcribe_history(self.history_path, timeout=timeout)

    def history_count(self) -> int:
        return len(self._load_history())

    def _has_valid_external_ffmpeg(self) -> bool:
        return bool(self.ffmpeg and (not (os.sep in str(self.ffmpeg) and (not Path(self.ffmpeg).is_file()))))

    def _can_fallback_pyav(self) -> bool:
        if self._explicit_ffmpeg or self._injected_runner:
            return False
        return _has_pyav(worker_python(self._which) or '')

    def _extract(self, video: Path, wav: Path) -> dict:
        if not self._has_valid_external_ffmpeg() and self._can_fallback_pyav():
            return _extract_wav_via_pyav(video, wav, python=worker_python(self._which) or '')
        _v2 = time.perf_counter()
        _v0 = self._runner(build_extract_cmd(self.ffmpeg, video, wav), None)
        _v1 = round(time.perf_counter() - _v2, 2)
        if _v0.returncode != 0:
            return {'ok': False, 'seconds': _v1, 'error': f"抽音频失败：{(_v0.stderr or '')[-300:]}"}
        return {'ok': True, 'seconds': _v1}

    def _perf_for(self, model: str, device: str, on_progress=None) -> tuple[dict, dict]:
        _v3 = probe_gpu()
        _v2 = device if device in DEVICE_PREFS else self.device_pref
        _v1 = resolve_perf(_v3, model, _v2, self.compute_pref, self.batch_pref)
        if on_progress is not None:
            if _v1['device'] == 'cuda':
                on_progress(f"设备 CUDA {_v3.get('device_name') or ''} {_v3.get('vram_gb') or '?'}GB · {_v1['compute_type']} · batch {_v1['batch_size']} · VAD {self.vad_method}" + ('' if self.align else ' · 不对齐（快速）'))
            elif _v3.get('cuda_available'):
                _v0 = _v3.get('device_name') or 'CUDA GPU'
                on_progress(f"设备 CPU · {_v1['compute_type']} · batch {_v1['batch_size']}（已检测到可用 {_v0}，但当前「转写设备」设为 CPU；切为「自动」或「CUDA」可大幅提速）")
            else:
                on_progress(f"设备 CPU · {_v1['compute_type']} · batch {_v1['batch_size']}（无可用 GPU，medium 会慢；见设置页 WhisperX 组指引）")
            for _v4 in _v1['warnings']:
                on_progress('⚠ ' + _v4)
        return (_v1, _v3)

    def _asr_worker(self, wav: Path, model: str, language: str, diarize: bool, hf_token: str, perf: dict, on_progress=None) -> dict:
        _v1 = worker_python(self._which)
        if not _v1:
            raise WorkerDied('找不到装有 whisperx 的解释器')
        _v2 = {'cmd': 'transcribe', 'wav': str(wav.resolve()), 'model': model, 'language': language, 'device': perf['device'], 'compute_type': perf['compute_type'], 'batch_size': perf['batch_size'], 'vad_method': self.vad_method, 'align': self.align, 'diarize': diarize, 'hf_token': hf_token}
        _v3 = get_worker(_v1)
        try:
            return _v3.request(_v2, on_progress=on_progress)
        except WorkerDied as _v0:
            _log.debug('worker 请求失败，重启重试一次：%s', _v0)
            _v3.shutdown()
            if _shutdown_since_entry():
                raise
            return get_worker(_v1).request(_v2, on_progress=on_progress)

    def _asr_cli(self, exe: str, wav: Path, video: Path, model: str, language: str, diarize: bool, hf_token: str, perf: dict) -> dict:
        _v0 = {'HF_TOKEN': hf_token, 'HUGGING_FACE_HUB_TOKEN': hf_token} if hf_token else None
        _v2 = time.perf_counter()
        _v1 = self._call_runner(build_whisperx_cmd(exe, wav, video.parent, model=model, language=language, device=perf['device'], diarize=diarize, batch_size=perf['batch_size'], compute_type=perf['compute_type'], vad_method=self.vad_method, align=self.align), env_extra=_v0)
        if _v1.returncode != 0:
            return {'ok': False, 'error': f"WhisperX 失败：{(_v1.stderr or '')[-300:]}"}
        return {'ok': True, 'timings': {'asr': round(time.perf_counter() - _v2, 2)}}

    def transcribe(self, video: str | Path, model: str='small', language: str='', diarize: bool=False, hf_token: str='', device: str='', on_progress=None, force: bool=False, _prefetched: dict | None=None) -> dict:
        with TRANSCRIBE_LOCK:
            if getattr(_ENTRY_GEN, 'gen', None) is None:
                _ENTRY_GEN.gen = _shutdown_generation()
                try:
                    _v0 = self._transcribe_locked(video, model=model, language=language, diarize=diarize, hf_token=hf_token, device=device, on_progress=on_progress, force=force, _prefetched=_prefetched)
                finally:
                    _ENTRY_GEN.gen = None
            else:
                _v0 = self._transcribe_locked(video, model=model, language=language, diarize=diarize, hf_token=hf_token, device=device, on_progress=on_progress, force=force, _prefetched=_prefetched)
            if not _v0.get('ok'):
                _log.warning('WhisperX 转写未成功 (%s)：%s', video, _v0.get('error', ''))
            return _v0

    def _transcribe_locked(self, video: str | Path, model: str='small', language: str='', diarize: bool=False, hf_token: str='', device: str='', on_progress=None, force: bool=False, _prefetched: dict | None=None) -> dict:
        if _shutdown_since_entry():
            _discard_prefetched(_prefetched)
            return {'ok': False, 'error': '程序正在停机，转写已取消'}
        video = Path(video)
        if not video.is_file() or video.stat().st_size <= 0:
            if _prefetched:
                _discard_prefetched(_prefetched)
            return {'ok': False, 'error': f'视频不存在或为空：{video}'}
        _v10 = ''
        if self.history_path is not None:
            _v10 = self._fingerprint(video, model, language, diarize, self.align)
            if not force:
                try:
                    _v23 = self._load_history().get(_v10)
                except OSError as _v5:
                    _log.warning('转录历史读取失败，跳过判重：%s', _v5)
                    if on_progress is not None:
                        on_progress(f'⚠ 转录历史读取失败（{_v5}），本次不判重')
                    _v23 = None
                if _v23 and Path(_v23.get('txt', '')).is_file():
                    if _prefetched:
                        _discard_prefetched(_prefetched)
                    _v27 = Path(_v23['txt']).read_text(encoding='utf-8', errors='replace')
                    return {'ok': True, 'skipped': True, 'detected_language': _v23.get('detected_language', ''), 'detected_language_label': _v23.get('detected_language_label', ''), 'txt': _v23.get('txt', ''), 'srt': _v23.get('srt', '') if Path(_v23.get('srt', '')).is_file() else '', 'json': _v23.get('json', '') if Path(_v23.get('json', '')).is_file() else '', 'text': '[已转录，跳过重复转录；清空转录历史或强制重转可重转]\n' + _v27}
        _v6 = self._which('whisperx')
        if not _v6 and (not worker_python(self._which)):
            if _prefetched:
                _discard_prefetched(_prefetched)
            return {'ok': False, 'error': INSTALL_HINT, 'not_installed': True}
        if not self._has_valid_external_ffmpeg() and (not self._can_fallback_pyav()):
            if _prefetched:
                _discard_prefetched(_prefetched)
            return {'ok': False, 'error': '找不到 ffmpeg：请把 ffmpeg.exe 放到数据目录 bin/，或在设置里指定 downloader.ffmpeg_path，或加入系统 PATH'}
        if on_progress is not None:
            on_progress(f'模型 {model}' + ('（已下载）' if model_status(model)['downloaded'] else '（未下载，将自动下载，首次较慢）'))
        _v20, _v0 = self._perf_for(model, device, on_progress) if self.use_worker else (resolve_perf({}, model, device or 'cpu', self.compute_pref, self.batch_pref), {})
        if not self.use_worker and device not in ('cuda', 'cpu'):
            _v20 = resolve_perf({'cuda_available': detect_device() == 'cuda'}, model, self.device_pref, self.compute_pref, self.batch_pref)
        if _prefetched and _prefetched.get('wav') is not None:
            _v30 = _prefetched['wav']
            _v8 = _prefetched['extract']
        else:
            try:
                _v9, _v31 = tempfile.mkstemp(prefix=f'.{video.stem}_whisperx-', suffix='.wav', dir=str(video.parent))
            except OSError as _v5:
                return {'ok': False, 'error': f'无法在视频目录创建临时音频（目录只读？）：{_v5}'}
            os.close(_v9)
            _v30 = Path(_v31)
            _v8 = None
        _v16: dict[str, Path] = {}
        _v21: dict[str, Path] = {}
        _v25 = False
        _v26 = time.perf_counter()
        try:
            _v16 = _unique_outputs(video)
            _v21 = {_v7: _v30.with_suffix(f'.{_v7}') for _v7 in _v16}
            if _v8 is None:
                if on_progress is not None:
                    on_progress('抽音频中…')
                _v8 = self._extract(video, _v30)
            if not _v8['ok']:
                return {'ok': False, 'error': _v8['error']}
            if on_progress is not None:
                on_progress('识别中（' + ('词级对齐' if self.align else '不对齐快速模式') + ('+说话人分离' if diarize else '') + '）…')
            _v1 = None
            if self.use_worker:
                try:
                    _v1 = self._asr_worker(_v30, model, language, diarize, hf_token, _v20, on_progress)
                except WorkerDied as _v5:
                    _log.debug('常驻 worker 不可用：%s', _v5)
                    if _shutdown_since_entry():
                        return {'ok': False, 'error': '程序正在停机，转写已取消'}
                    if on_progress is not None:
                        on_progress(f'常驻 worker 不可用（{_v5}），回退 CLI（每文件重载模型，较慢）')
                    _v1 = None
            if _v1 is None:
                if not _v6:
                    return {'ok': False, 'error': INSTALL_HINT, 'not_installed': True}
                _v1 = self._asr_cli(_v6, _v30, video, model, language, diarize, hf_token, _v20)
            if not _v1.get('ok'):
                return {'ok': False, 'error': _v1.get('error', 'WhisperX 失败')}
            for _v12 in ('align_error', 'diarize_error'):
                if _v1.get(_v12) and on_progress is not None:
                    on_progress(f'⚠ {_v1[_v12]}')
            _v32 = _v1.get('outputs')
            if isinstance(_v32, dict):
                for _v7 in list(_v21):
                    _v22 = _v32.get(_v7)
                    if _v22:
                        _v21[_v7] = Path(_v22)
            for _v7, _v24 in _v21.items():
                if _v24.is_file() and _v24 != _v16[_v7]:
                    os.replace(_v24, _v16[_v7])
            _v29 = _v16['txt']
            _v2 = _v29.read_text(encoding='utf-8', errors='replace') if _v29.is_file() else ''
            if not _v2.strip():
                for _v19 in _v16.values():
                    _v19.unlink(missing_ok=True)
                return {'ok': False, 'error': '转写产物校验失败：未识别出文本（.txt 为空），不报成功'}
            _v3, _v13 = _label_outputs(_v16, language)
            _v28 = {'extract': _v8['seconds'], **(_v1.get('timings') or {})}
            _v28['total'] = round(time.perf_counter() - _v26, 2)
            _v4 = float(_v1.get('duration') or 0)
            if on_progress is not None:
                _v18 = [f"抽音频 {_v28['extract']}s"]
                if _v28.get('load_asr'):
                    _v18.append(f"加载模型 {_v28['load_asr']}s")
                elif _v1.get('model_cached'):
                    _v18.append('模型常驻复用')
                if _v28.get('asr') is not None:
                    _v18.append(f"识别 {_v28['asr']}s")
                if _v28.get('align') is not None:
                    _v18.append(f"对齐 {_v28['align']}s")
                if _v28.get('diarize') is not None:
                    _v18.append(f"说话人分离 {_v28['diarize']}s")
                _v14 = '耗时 ' + ' / '.join(_v18) + f" / 总计 {_v28['total']}s"
                if _v4 and _v28['total']:
                    _v14 += f"（音频 {_v4:.0f}s，{_v4 / _v28['total']:.1f}x 实时）"
                on_progress(_v14)
            _release_reserved_outputs(_v16)
            _v15 = {_v7: _v17 for _v7, _v17 in _v16.items() if _v17.is_file() and _v17.stat().st_size > 0}
            if _v10 and self.history_path is not None:
                try:
                    with path_lock(self.history_path):
                        _v11 = self._load_history()
                        _v11[_v10] = {'path': str(video.resolve()), 'model': model, 'language': language, 'diarize': diarize, 'align': self.align, 'detected_language': _v3, 'detected_language_label': _v13, **{_v7: str(_v17) for _v7, _v17 in _v15.items()}}
                        self._save_history(_v11)
                except OSError as _v5:
                    _log.warning('转录历史写入失败（产物保留）：%s', _v5)
                    if on_progress is not None:
                        on_progress(f'⚠ 转录历史写入失败：{_v5}')
            _v25 = True
            return {'ok': True, 'detected_language': _v3, 'detected_language_label': _v13, 'timings': _v28, 'duration': _v4, 'device': _v20['device'], 'compute_type': _v20['compute_type'], 'batch_size': _v1.get('batch_size', _v20['batch_size']), **{_v7: str(_v17) for _v7, _v17 in _v15.items()}, 'text': _v29.read_text(encoding='utf-8', errors='replace')}
        except (OSError, subprocess.TimeoutExpired) as _v5:
            return {'ok': False, 'error': f'转写执行失败：{_v5}'}
        finally:
            if not _v25:
                for _v19 in _v16.values():
                    _v19.unlink(missing_ok=True)
            _v30.unlink(missing_ok=True)
            for _v24 in _v21.values():
                _v24.unlink(missing_ok=True)

    def transcribe_many(self, videos, on_file=None, on_progress=None, **params) -> list[dict]:
        with TRANSCRIBE_LOCK:
            _ENTRY_GEN.gen = _shutdown_generation()
            try:
                return self._transcribe_many_locked(videos, on_file=on_file, on_progress=on_progress, **params)
            finally:
                _ENTRY_GEN.gen = None

    def _transcribe_many_locked(self, videos, on_file=None, on_progress=None, **params) -> list[dict]:
        from concurrent.futures import ThreadPoolExecutor
        _v3 = [Path(_v9) for _v9 in videos]
        _v8: list[dict] = []
        entry_gen = _shutdown_generation()

        def prefetch(video: Path) -> dict | None:
            try:
                if not video.is_file() or video.stat().st_size <= 0 or (not self._has_valid_external_ffmpeg() and (not self._can_fallback_pyav())) or (entry_gen != _shutdown_generation()):
                    return None
                _v1, _v3 = tempfile.mkstemp(prefix=f'.{video.stem}_whisperx-', suffix='.wav', dir=str(video.parent))
            except OSError as _v0:
                return {'wav': None, 'extract': {'ok': False, 'seconds': 0, 'error': f'预取抽音频失败：{_v0}'}}
            os.close(_v1)
            _v2 = Path(_v3)
            try:
                return {'wav': _v2, 'extract': self._extract(video, _v2)}
            except Exception as _v0:
                _log.debug('预取抽音频异常 %s', video, exc_info=True)
                _v2.unlink(missing_ok=True)
                return {'wav': None, 'extract': {'ok': False, 'seconds': 0, 'error': f'预取抽音频失败：{_v0}'}}
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix='whisperx-extract') as _v4:
            _v1 = _v4.submit(prefetch, _v3[0]) if _v3 else None
            for _v2, _v10 in enumerate(_v3):
                if _shutdown_since_entry():
                    if _v1 is not None:
                        try:
                            _discard_prefetched(_v1.result())
                        except Exception:
                            _log.debug('预取结果丢弃失败', exc_info=True)
                    for _v6 in _v3[_v2:]:
                        _v7 = {'ok': False, 'error': '程序正在停机，转写已取消'}
                        _v8.append(_v7)
                        if on_file is not None:
                            on_file(str(_v6), '失败', _v7)
                    break
                try:
                    _v5 = _v1.result() if _v1 else None
                except Exception as _v0:
                    _log.warning('转写预取异常（隔离）：%s', _v0)
                    _v5 = None
                _v1 = _v4.submit(prefetch, _v3[_v2 + 1]) if _v2 + 1 < len(_v3) else None
                if on_file is not None:
                    on_file(str(_v10), '开始', None)
                try:
                    _v7 = self.transcribe(_v10, on_progress=on_progress, _prefetched=_v5, **params)
                except Exception as _v0:
                    _log.debug('批量转写单条异常 %s', _v10, exc_info=True)
                    _v7 = {'ok': False, 'error': str(_v0)}
                _v8.append(_v7)
                if on_file is not None:
                    on_file(str(_v10), '完成' if _v7.get('ok') else '失败', _v7)
        return _v8
