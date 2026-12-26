#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import argparse
import importlib.metadata
import importlib.util
import subprocess
import sys
from pathlib import Path
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from flow_studio.common.app_meta import APP_ID
MACOS_BUNDLE_ID = 'com.flowstudiopro.afs'
_FULL_RUNTIME_PACKAGES: tuple[tuple[str, str | None], ...] = (('cryptography', 'cryptography'), ('playwright', 'playwright'), ('PIL', 'pillow'), ('cv2', 'opencv-python'), ('numpy', 'numpy'), ('requests', 'requests'), ('socks', 'PySocks'), ('tomlkit', 'tomlkit'), ('platformdirs', 'platformdirs'), ('googleapiclient', 'google-api-python-client'), ('google.auth', 'google-auth'), ('google.oauth2', None), ('google_auth_oauthlib', 'google-auth-oauthlib'), ('google_auth_httplib2', 'google-auth-httplib2'), ('oauthlib', 'oauthlib'), ('requests_oauthlib', 'requests-oauthlib'), ('httplib2', 'httplib2'), ('certifi', 'certifi'), ('qtawesome', 'QtAwesome'), ('scenedetect', 'scenedetect'), ('onnxruntime', 'onnxruntime'), ('safetensors', 'safetensors'), ('huggingface_hub', 'huggingface-hub'), ('transformers', 'transformers'), ('tokenizers', 'tokenizers'), ('scipy', 'scipy'), ('sklearn', 'scikit-learn'), ('tqdm', 'tqdm'), ('regex', 'regex'), ('yaml', 'PyYAML'), ('packaging', 'packaging'), ('filelock', 'filelock'), ('fsspec', 'fsspec'), ('jinja2', 'Jinja2'), ('markupsafe', 'MarkupSafe'), ('nltk', 'nltk'), ('av', 'av'), ('joblib', 'joblib'), ('threadpoolctl', 'threadpoolctl'), ('einops', 'einops'), ('spandrel', 'spandrel'), ('whisperx', 'whisperx'), ('faster_whisper', 'faster-whisper'), ('ctranslate2', 'ctranslate2'), ('pyannote.audio', 'pyannote.audio'), ('pyannote.core', 'pyannote.core'), ('pyannote.pipeline', 'pyannote.pipeline'), ('lightning', 'lightning'), ('pytorch_lightning', 'pytorch-lightning'), ('lightning_utilities', 'lightning-utilities'), ('torchmetrics', 'torchmetrics'), ('omegaconf', 'omegaconf'), ('julius', 'julius'), ('asteroid_filterbanks', 'asteroid-filterbanks'), ('torch', 'torch'), ('torchvision', 'torchvision'), ('torchaudio', 'torchaudio'))
_REQUIRED_BUILD_MODULES: tuple[str, ...] = ('cv2', 'PIL', 'numpy', 'cryptography', 'playwright', 'googleapiclient', 'qtawesome', 'scenedetect', 'onnxruntime', 'safetensors', 'huggingface_hub', 'transformers', 'tokenizers', 'scipy', 'einops', 'spandrel', 'whisperx', 'faster_whisper', 'ctranslate2', 'torch', 'torchvision', 'torchaudio')
_CORE_HIDDEN_IMPORTS: tuple[str, ...] = ('uvicorn.logging', 'uvicorn.loops.auto', 'uvicorn.protocols.http.auto', 'uvicorn.lifespan.on', 'cryptography.hazmat.primitives.ciphers.aead', 'cryptography.hazmat.primitives.kdf.pbkdf2', 'playwright.async_api', 'flow_studio.services.transcribe_worker', 'transformers.pipelines', 'transformers.pipelines.base', 'transformers.pipelines.pt_utils', 'transformers.pipelines.automatic_speech_recognition', 'transformers.pipelines.audio_classification', 'spandrel', 'difflib', 'statistics', 'binascii', 'contextvars', 'struct', 'weakref', 'zlib', 'collections.abc')

def _has_module(mod_name: str) -> bool:
    try:
        return importlib.util.find_spec(mod_name) is not None
    except (ImportError, ValueError):
        return False

def _has_dist(dist_name: str) -> bool:
    try:
        importlib.metadata.distribution(dist_name)
        return True
    except importlib.metadata.PackageNotFoundError:
        return False

def build_pyinstaller_command(*, platform_name: str | None=None, python_exe: str | None=None, output_dir: Path | None=None, app_display_name: str | None=None) -> list[str]:
    _v11 = (platform_name or sys.platform).lower()
    _v12 = python_exe or sys.executable
    _v4 = output_dir or PROJECT_ROOT / 'dist'
    _v14 = PROJECT_ROOT / 'build' / 'pyinstaller'
    _v0 = PROJECT_ROOT / 'assets'
    _v7 = _v11.startswith('win')
    _v6 = _v11 == 'darwin'
    _v3 = ';' if _v7 else ':'
    _v9 = app_display_name or ('Art Flow Studio' if _v6 else APP_ID)
    _v1: list[str] = [_v12, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onedir', f'--name={_v9}', f'--distpath={_v4}', f'--workpath={_v14}', f'--specpath={_v14}', f'--add-data={_v0}{_v3}assets', f"--add-data={PROJECT_ROOT / 'extension'}{_v3}extension", '--collect-submodules=flow_studio', '--collect-submodules=transformers.pipelines', *(f'--hidden-import={mod}' for mod in _CORE_HIDDEN_IMPORTS), '--exclude-module=pytest', '--exclude-module=ruff', '--exclude-module=mcp.cli', '--exclude-module=fastapi.cli']
    if _v7:
        _v1.extend(['--windowed', '--contents-directory=.', f"--icon={_v0 / 'icon.ico'}"])
    elif _v6:
        _v1.extend(['--windowed', f"--icon={_v0 / 'icon.icns'}", f'--osx-bundle-identifier={MACOS_BUNDLE_ID}'])
    else:
        _v1.append('--contents-directory=.')
    for _v8, _v5 in _FULL_RUNTIME_PACKAGES:
        if _has_module(_v8):
            _v1.append(f'--collect-all={_v8}')
        if _v5 and _has_dist(_v5):
            _v1.append(f'--copy-metadata={_v5}')
    _v2 = PROJECT_ROOT / 'constraints.txt'
    if _v2.is_file():
        _v1.append(f'--add-data={_v2}{_v3}.')
    _v13 = PROJECT_ROOT / 'skills'
    if _v13.is_dir():
        _v1.append(f'--add-data={_v13}{_v3}skills')
    _v10 = PROJECT_ROOT / 'flow_studio' / 'assets'
    if _v10.is_dir():
        _v1.append(f'--add-data={_v10}{_v3}flow_studio/assets')
    _v1.append(str(PROJECT_ROOT / 'main.py'))
    return _v1

def main(argv: list[str] | None=None) -> int:
    for _v6 in (sys.stdout, sys.stderr):
        if hasattr(_v6, 'reconfigure'):
            _v6.reconfigure(encoding='utf-8', errors='replace')
    _v5 = argparse.ArgumentParser(description='AFS 全平台 PyInstaller 打包构建工具')
    _v5.add_argument('--platform', choices=('win32', 'darwin', 'linux'), default=None, help='目标平台（默认当前操作系统）')
    _v5.add_argument('--dry-run', action='store_true', help='仅打印 PyInstaller 构建命令，不实际执行打包')
    _v0 = _v5.parse_args(argv)
    from scripts.build_icons import build_all_platform_icons
    _v1 = PROJECT_ROOT / 'assets'
    if not (_v1 / 'icon.ico').is_file() or not (_v1 / 'icon.icns').is_file():
        build_all_platform_icons(_v1 / 'icon.png', _v1)
    _v2 = build_pyinstaller_command(platform_name=_v0.platform)
    print('PyInstaller 构建命令：')
    print('  ' + ' '.join(_v2))
    if _v0.dry_run:
        return 0
    _v4 = [_v3 for _v3 in _REQUIRED_BUILD_MODULES if not _has_module(_v3)]
    if _v4:
        print(f'错误：打包环境缺少必装运行模块 {_v4}，已中止构建以防产出残缺包！', file=sys.stderr)
        return 2
    return subprocess.call(_v2, cwd=str(PROJECT_ROOT))
if __name__ == '__main__':
    raise SystemExit(main())
