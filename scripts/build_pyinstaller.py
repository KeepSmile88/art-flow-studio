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
_FULL_RUNTIME_PACKAGES: tuple[tuple[str, str | None], ...] = (('cryptography', 'cryptography'), ('playwright', 'playwright'), ('PIL', 'pillow'), ('cv2', 'opencv-python'), ('numpy', 'numpy'), ('requests', 'requests'), ('socks', 'PySocks'), ('tomlkit', 'tomlkit'), ('platformdirs', 'platformdirs'), ('fastapi', 'fastapi'), ('uvicorn', 'uvicorn'), ('mcp', 'mcp'), ('googleapiclient', 'google-api-python-client'), ('google.auth', 'google-auth'), ('google.oauth2', None), ('google_auth_oauthlib', 'google-auth-oauthlib'), ('google_auth_httplib2', 'google-auth-httplib2'), ('oauthlib', 'oauthlib'), ('requests_oauthlib', 'requests-oauthlib'), ('httplib2', 'httplib2'), ('certifi', 'certifi'), ('qtawesome', 'QtAwesome'), ('scenedetect', 'scenedetect'), ('onnxruntime', 'onnxruntime'), ('safetensors', 'safetensors'), ('huggingface_hub', 'huggingface-hub'), ('transformers', 'transformers'), ('einops', 'einops'), ('spandrel', 'spandrel'), ('whisperx', 'whisperx'), ('faster_whisper', 'faster-whisper'), ('ctranslate2', 'ctranslate2'), ('torch', 'torch'), ('torchvision', 'torchvision'), ('torchaudio', 'torchaudio'))
_CORE_HIDDEN_IMPORTS: tuple[str, ...] = ('uvicorn.logging', 'uvicorn.loops.auto', 'uvicorn.protocols.http.auto', 'uvicorn.lifespan.on', 'cryptography.hazmat.primitives.ciphers.aead', 'cryptography.hazmat.primitives.kdf.pbkdf2', 'playwright.async_api', 'difflib', 'statistics', 'binascii', 'contextvars', 'struct', 'weakref', 'zlib', 'collections.abc')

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
    plat = (platform_name or sys.platform).lower()
    py = python_exe or sys.executable
    dist_dir = output_dir or PROJECT_ROOT / 'dist'
    work_dir = PROJECT_ROOT / 'build' / 'pyinstaller'
    assets = PROJECT_ROOT / 'assets'
    is_win = plat.startswith('win')
    is_mac = plat == 'darwin'
    data_sep = ';' if is_win else ':'
    name = app_display_name or ('Art Flow Studio' if is_mac else APP_ID)
    cmd: list[str] = [py, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onedir', f'--name={name}', f'--distpath={dist_dir}', f'--workpath={work_dir}', f'--specpath={work_dir}', f'--add-data={assets}{data_sep}assets', f"--add-data={PROJECT_ROOT / 'extension'}{data_sep}extension", '--collect-submodules=flow_studio', *(f'--hidden-import={mod}' for mod in _CORE_HIDDEN_IMPORTS), '--exclude-module=pytest', '--exclude-module=ruff']
    if is_win:
        cmd.extend(['--windowed', '--contents-directory=.', f"--icon={assets / 'icon.ico'}"])
    elif is_mac:
        cmd.extend(['--windowed', f"--icon={assets / 'icon.icns'}", f'--osx-bundle-identifier={MACOS_BUNDLE_ID}'])
    else:
        cmd.append('--contents-directory=.')
    for mod_name, dist_name in _FULL_RUNTIME_PACKAGES:
        if _has_module(mod_name):
            cmd.append(f'--collect-all={mod_name}')
        if dist_name and _has_dist(dist_name):
            cmd.append(f'--copy-metadata={dist_name}')
    constraints_file = PROJECT_ROOT / 'constraints.txt'
    if constraints_file.is_file():
        cmd.append(f'--add-data={constraints_file}{data_sep}.')
    skills_dir = PROJECT_ROOT / 'skills'
    if skills_dir.is_dir():
        cmd.append(f'--add-data={skills_dir}{data_sep}skills')
    pkg_assets_dir = PROJECT_ROOT / 'flow_studio' / 'assets'
    if pkg_assets_dir.is_dir():
        cmd.append(f'--add-data={pkg_assets_dir}{data_sep}flow_studio/assets')
    cmd.append(str(PROJECT_ROOT / 'main.py'))
    return cmd

def main(argv: list[str] | None=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description='AFS 全平台 PyInstaller 打包构建工具')
    parser.add_argument('--platform', choices=('win32', 'darwin', 'linux'), default=None, help='目标平台（默认当前操作系统）')
    parser.add_argument('--dry-run', action='store_true', help='仅打印 PyInstaller 构建命令，不实际执行打包')
    args = parser.parse_args(argv)
    from scripts.build_icons import build_all_platform_icons
    assets = PROJECT_ROOT / 'assets'
    if not (assets / 'icon.ico').is_file() or not (assets / 'icon.icns').is_file():
        build_all_platform_icons(assets / 'icon.png', assets)
    cmd = build_pyinstaller_command(platform_name=args.platform)
    print('PyInstaller 构建命令：')
    print('  ' + ' '.join(cmd))
    if args.dry_run:
        return 0
    return subprocess.call(cmd, cwd=str(PROJECT_ROOT))
if __name__ == '__main__':
    raise SystemExit(main())
