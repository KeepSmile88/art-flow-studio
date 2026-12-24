#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import hashlib
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse
_log = logging.getLogger('flow_studio.dependency_installer')
ALLOWED_DOWNLOAD_HOSTS: frozenset[str] = frozenset({'github.com', 'objects.githubusercontent.com', 'release-assets.githubusercontent.com', 'github-releases.githubusercontent.com', 'www.gyan.dev', 'gyan.dev', 'evermeet.cx', 'www.evermeet.cx', 'huggingface.co', 'hf.co', 'cdn-lfs.huggingface.co', 'cdn-lfs-us-1.huggingface.co', 'cdn-lfs.hf.co'})
_SHA256_RE = re.compile('^[0-9a-f]{64}$')

class DependencyIntegrityError(RuntimeError):
    pass

class DependencyCancelledError(RuntimeError):
    pass

@dataclass(frozen=True)
class DependencySpec:
    id: str
    name: str
    category: str
    required: bool
    description: str
    size_hint: str
    can_update: bool
    filename: str
    download_url: str = ''
    checksum_url: str = ''
    checksum_asset_name: str = ''
    archive_type: str = ''
    archive_members: tuple[str, ...] = ()
    model_kind: str = ''

def _is_windows(platform_name: str | None=None) -> bool:
    return (platform_name or sys.platform).lower().startswith('win')

def _normalize_arch(machine: str | None=None) -> str:
    _v0 = (machine or platform.machine() or '').strip().lower()
    if _v0 in ('arm64', 'aarch64'):
        return 'arm64'
    return 'x86_64'

def _exe_name(stem: str, platform_name: str | None=None) -> str:
    return f'{stem}.exe' if _is_windows(platform_name) else stem

def build_dependency_specs(platform_name: str | None=None, machine: str | None=None) -> list[DependencySpec]:
    _v9 = (platform_name or sys.platform).lower()
    _v0 = _normalize_arch(machine)
    _v11 = 'https://github.com/yt-dlp/yt-dlp/releases/latest/download/SHA2-256SUMS'
    if _v9.startswith('win'):
        _v10 = 'yt-dlp_arm64.exe' if _v0 == 'arm64' else 'yt-dlp.exe'
        _v12 = f'https://github.com/yt-dlp/yt-dlp/releases/latest/download/{_v10}'
        _v2 = 'deno-aarch64-pc-windows-msvc.zip' if _v0 == 'arm64' else 'deno-x86_64-pc-windows-msvc.zip'
        _v3 = f'https://github.com/denoland/deno/releases/latest/download/{_v2}'
        _v8 = 'ffmpeg-master-latest-winarm64-gpl.zip' if _v0 == 'arm64' else 'ffmpeg-master-latest-win64-gpl.zip'
        _v7 = f'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/{_v8}'
        _v4 = 'zip'
        _v5 = ('ffmpeg.exe', 'ffprobe.exe')
        _v1 = ('deno.exe',)
    elif _v9 == 'darwin':
        _v10 = 'yt-dlp_macos'
        _v12 = f'https://github.com/yt-dlp/yt-dlp/releases/latest/download/{_v10}'
        _v2 = 'deno-aarch64-apple-darwin.zip' if _v0 == 'arm64' else 'deno-x86_64-apple-darwin.zip'
        _v3 = f'https://github.com/denoland/deno/releases/latest/download/{_v2}'
        _v7 = 'https://evermeet.cx/ffmpeg/getrelease/zip'
        _v4 = 'zip'
        _v5 = ('ffmpeg',)
        _v1 = ('deno',)
    else:
        _v10 = 'yt-dlp_linux_aarch64' if _v0 == 'arm64' else 'yt-dlp_linux'
        _v12 = f'https://github.com/yt-dlp/yt-dlp/releases/latest/download/{_v10}'
        _v2 = 'deno-aarch64-unknown-linux-gnu.zip' if _v0 == 'arm64' else 'deno-x86_64-unknown-linux-gnu.zip'
        _v3 = f'https://github.com/denoland/deno/releases/latest/download/{_v2}'
        _v6 = 'ffmpeg-master-latest-linuxarm64-gpl.tar.xz' if _v0 == 'arm64' else 'ffmpeg-master-latest-linux64-gpl.tar.xz'
        _v7 = f'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/{_v6}'
        _v4 = 'tar'
        _v5 = ('ffmpeg', 'ffprobe')
        _v1 = ('deno',)
    return [DependencySpec(id='yt-dlp', name='yt-dlp 视频采集引擎', category='binary', required=True, description='用于下载 FB Reels / TikTok / YouTube 参考视频与爆款数据', size_hint='~18 MB', can_update=True, filename=_exe_name('yt-dlp', _v9), download_url=_v12, checksum_url=_v11, checksum_asset_name=_v10), DependencySpec(id='deno', name='Deno JS 运行时', category='binary', required=True, description='配合 yt-dlp 解析平台动态签名，避免视频下载失败', size_hint='~45 MB', can_update=True, filename=_exe_name('deno', _v9), download_url=_v3, archive_type='zip', archive_members=_v1), DependencySpec(id='ffmpeg', name='FFmpeg 音视频处理引擎', category='binary', required=True, description='用于视频抽帧、音频提取供 WhisperX 转录及 H.264 转码', size_hint='~130 MB', can_update=True, filename=_exe_name('ffmpeg', _v9), download_url=_v7, archive_type=_v4, archive_members=_v5), DependencySpec(id='yunet', name='YuNet 人脸定位模型', category='model', required=True, description='用于 2K 超分人脸空间门控、质检及抽帧人物主体识别', size_hint='~0.2 MB', can_update=False, filename='face_detection_yunet_2023mar.onnx', model_kind='qa'), DependencySpec(id='sface', name='SFace 人物身份特征模型', category='model', required=True, description='用于整组质检人物一致性比对、连拍去重与智能人脸分拣', size_hint='~13 MB', can_update=False, filename='w600k_mbf.onnx', model_kind='qa'), DependencySpec(id='upscaler_siax', name='2K 写实人像超分模型 (NMKD-Siax)', category='model', required=False, description='默认 2K/4K 锁色写实超分核心权重（首次使用超分必备）', size_hint='~64 MB', can_update=False, filename='4x_NMKD-Siax_200k.safetensors', model_kind='upscale')]

def validate_download_url(url: str) -> str:
    _v0 = str(url or '').strip()
    _v2 = urlparse(_v0)
    if _v2.scheme.lower() != 'https':
        raise DependencyIntegrityError(f'拒绝非 HTTPS 下载链接：{_v0}')
    _v1 = (_v2.hostname or '').lower()
    if _v1 not in ALLOWED_DOWNLOAD_HOSTS:
        raise DependencyIntegrityError(f'下载域名不在官方白名单内，已拦截：{_v1}')
    return _v0

def compute_file_sha256(path: Path) -> str:
    _v2 = hashlib.sha256()
    with path.open('rb') as _v1:
        while True:
            _v0 = _v1.read(1024 * 1024)
            if not _v0:
                break
            _v2.update(_v0)
    return _v2.hexdigest().lower()

def parse_sha256sums_for_file(text: str, target_filename: str) -> str:
    _v4 = Path(target_filename).name.lower()
    for _v2 in str(text or '').splitlines():
        _v3 = _v2.strip().split()
        if len(_v3) < 2:
            continue
        _v0 = _v3[0].strip().lower()
        _v1 = Path(_v3[-1].lstrip('*')).name.lower()
        if _v1 == _v4 and _SHA256_RE.match(_v0):
            return _v0
    return ''

def verify_executable_header(path: Path, *, platform_name: str | None=None) -> None:
    if not path.is_file() or path.stat().st_size < 16 * 1024:
        raise DependencyIntegrityError(f'文件体积异常过小或缺失，可能下载不完整：{path.name}')
    with path.open('rb') as _v0:
        _v1 = _v0.read(4)
    _v2 = (platform_name or sys.platform).lower()
    if _v2.startswith('win'):
        if _v1[:2] != b'MZ':
            raise DependencyIntegrityError(f'{path.name} 不是有效的 Windows 可执行文件（PE 头校验失败），请重新下载')
    elif _v2 == 'darwin':
        _v3 = (b'\xfe\xed\xfa\xce', b'\xce\xfa\xed\xfe', b'\xfe\xed\xfa\xcf', b'\xcf\xfa\xed\xfe', b'\xca\xfe\xba\xbe', b'\xbe\xba\xfe\xca')
        if _v1[:4] not in _v3 and (not _v1.startswith(b'#!')):
            raise DependencyIntegrityError(f'{path.name} 不是有效的 macOS 可执行文件（Mach-O 头校验失败），请重新下载')
    elif _v1[:4] != b'\x7fELF' and (not _v1.startswith(b'#!')):
        raise DependencyIntegrityError(f'{path.name} 不是有效的 Linux 可执行文件（ELF 头校验失败），请重新下载')

def safe_extract_zip_members(zip_path: Path, wanted_names: tuple[str, ...], dest_dir: Path) -> list[Path]:
    _v17 = {_v11.lower(): _v11 for _v11 in wanted_names}
    _v5: list[Path] = []
    _v2 = dest_dir.resolve()
    _v2.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(zip_path, 'r') as _v18:
            _v0 = _v18.testzip()
            if _v0 is not None:
                raise DependencyIntegrityError(f'压缩包已损坏（CRC 校验失败：{_v0}），请重新下载')
            _v9: dict[str, zipfile.ZipInfo] = {}
            for _v7 in _v18.infolist():
                if _v7.is_dir():
                    continue
                _v13 = _v7.filename.replace('\\', '/')
                if _v13.startswith('/') or '..' in Path(_v13).parts:
                    raise DependencyIntegrityError(f'压缩包包含非法路径：{_v7.filename}')
                _v1 = Path(_v13).name.lower()
                if _v1 in _v17 and _v1 not in _v9:
                    _v9[_v1] = _v7
            _v10 = [_v12 for _v8, _v12 in _v17.items() if _v8 not in _v9]
            if _v10:
                raise DependencyIntegrityError(f"压缩包中未找到预期可执行文件：{', '.join(_v10)}")
            _v15: list[tuple[Path, Path]] = []
            try:
                for _v8, _v12 in _v17.items():
                    _v7 = _v9[_v8]
                    _v16 = _v2 / f'.{_v12}.{os.getpid()}.part'
                    _v6 = (_v2 / _v12).resolve()
                    if not _v6.is_relative_to(_v2):
                        raise DependencyIntegrityError(f'目标路径越界：{_v6}')
                    with _v18.open(_v7, 'r') as _v14, _v16.open('wb') as _v3:
                        shutil.copyfileobj(_v14, _v3, length=1024 * 1024)
                    verify_executable_header(_v16)
                    if not _is_windows():
                        _v16.chmod(493)
                    _v15.append((_v16, _v6))
                for _v16, _v6 in _v15:
                    _v16.replace(_v6)
                    _v5.append(_v6)
            except Exception:
                for _v16, _ in _v15:
                    _v16.unlink(missing_ok=True)
                raise
    except zipfile.BadZipFile as _v4:
        raise DependencyIntegrityError(f'压缩包格式损坏无法解压，请重新下载：{_v4}') from _v4
    return _v5

def safe_extract_tar_members(tar_path: Path, wanted_names: tuple[str, ...], dest_dir: Path, *, platform_name: str | None=None) -> list[Path]:
    _v17 = {_v10.lower(): _v10 for _v10 in wanted_names}
    _v4: list[Path] = []
    _v1 = dest_dir.resolve()
    _v1.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(tar_path, 'r:*') as _v15:
            _v8: dict[str, tarfile.TarInfo] = {}
            for _v6 in _v15.getmembers():
                _v12 = _v6.name.replace('\\', '/')
                if _v12.startswith('/') or '..' in Path(_v12).parts:
                    raise DependencyIntegrityError(f'压缩包包含非法路径：{_v6.name}')
                if not _v6.isfile():
                    continue
                _v0 = Path(_v12).name.lower()
                if _v0 in _v17 and _v0 not in _v8:
                    _v8[_v0] = _v6
            _v9 = [_v11 for _v7, _v11 in _v17.items() if _v7 not in _v8]
            if _v9:
                raise DependencyIntegrityError(f"压缩包中未找到预期可执行文件：{', '.join(_v9)}")
            _v14: list[tuple[Path, Path]] = []
            try:
                for _v7, _v11 in _v17.items():
                    _v6 = _v8[_v7]
                    _v13 = _v15.extractfile(_v6)
                    if _v13 is None:
                        raise DependencyIntegrityError(f'无法读取压缩包成员：{_v6.name}')
                    _v16 = _v1 / f'.{_v11}.{os.getpid()}.part'
                    _v5 = (_v1 / _v11).resolve()
                    if not _v5.is_relative_to(_v1):
                        raise DependencyIntegrityError(f'目标路径越界：{_v5}')
                    with _v13, _v16.open('wb') as _v2:
                        shutil.copyfileobj(_v13, _v2, length=1024 * 1024)
                    verify_executable_header(_v16, platform_name=platform_name)
                    if not _is_windows(platform_name):
                        _v16.chmod(493)
                    _v14.append((_v16, _v5))
                for _v16, _v5 in _v14:
                    _v16.replace(_v5)
                    _v4.append(_v5)
            except Exception:
                for _v16, _ in _v14:
                    _v16.unlink(missing_ok=True)
                raise
    except (tarfile.TarError, EOFError, OSError) as _v3:
        raise DependencyIntegrityError(f'tar 压缩包损坏无法解压，请重新下载：{_v3}') from _v3
    return _v4

@dataclass
class DependencyStatus:
    spec: DependencySpec
    installed: bool
    resolved_path: str
    in_app_dir: bool
    size_mb: float
    version_hint: str = ''

class DependencyInstaller:

    def __init__(self, bin_dir: str | Path, *, qa_models_dir: str | Path | None=None, upscale_models_dir: str | Path | None=None, http_client_factory: Callable | None=None) -> None:
        self.bin_dir = Path(bin_dir).resolve()
        self.qa_models_dir = Path(qa_models_dir).resolve() if qa_models_dir else None
        self.upscale_models_dir = Path(upscale_models_dir).resolve() if upscale_models_dir else None
        self._http_client_factory = http_client_factory
        self._specs = {_v0.id: _v0 for _v0 in build_dependency_specs()}

    def list_specs(self) -> list[DependencySpec]:
        return list(self._specs.values())

    def target_path_for(self, spec: DependencySpec) -> Path:
        if spec.category == 'binary':
            return self.bin_dir / spec.filename
        if spec.model_kind == 'qa':
            from flow_studio.core import image_qa_scorer as iqa
            _v0 = iqa.default_qa_models_dir(self.qa_models_dir)
            return _v0 / spec.filename
        from flow_studio.core import local_upscaler as lu
        _v0 = lu.default_models_dir(self.upscale_models_dir)
        return _v0 / spec.filename

    def inspect_one(self, item_id: str) -> DependencyStatus:
        _v3 = self._specs[item_id]
        _v0 = self.target_path_for(_v3)
        if _v0.is_file() and _v0.stat().st_size > 0:
            _v2 = round(_v0.stat().st_size / (1024 * 1024), 2)
            return DependencyStatus(spec=_v3, installed=True, resolved_path=str(_v0), in_app_dir=True, size_mb=_v2)
        if _v3.category == 'binary':
            _v1 = shutil.which(_v3.filename) or shutil.which(Path(_v3.filename).stem)
            if _v1 and Path(_v1).is_file():
                _v2 = round(Path(_v1).stat().st_size / (1024 * 1024), 2)
                return DependencyStatus(spec=_v3, installed=True, resolved_path=str(Path(_v1).resolve()), in_app_dir=False, size_mb=_v2, version_hint='系统 PATH')
        return DependencyStatus(spec=_v3, installed=False, resolved_path=str(_v0), in_app_dir=False, size_mb=0.0)

    def inspect_all(self) -> list[DependencyStatus]:
        return [self.inspect_one(_v0) for _v0 in self._specs]

    def missing_required(self) -> list[DependencyStatus]:
        return [_v0 for _v0 in self.inspect_all() if _v0.spec.required and (not _v0.installed)]

    def _download_to_temp(self, url: str, dest_part: Path, *, on_progress: Callable[[int, int], None] | None=None, cancel_event: threading.Event | None=None) -> None:
        import httpx
        _v7 = validate_download_url(url)
        _v2 = self._http_client_factory() if callable(self._http_client_factory) else httpx.Client(follow_redirects=True, timeout=60.0)
        with _v2 as _v1:
            with _v1.stream('GET', _v7) as _v6:
                _v5 = str(_v6.url)
                validate_download_url(_v5)
                if _v6.status_code != 200:
                    raise DependencyIntegrityError(f'下载失败（HTTP {_v6.status_code}），请检查网络或代理后重试')
                _v8 = int(_v6.headers.get('content-length') or 0)
                _v3 = 0
                with dest_part.open('wb') as _v4:
                    for _v0 in _v6.iter_bytes(chunk_size=128 * 1024):
                        if cancel_event is not None and cancel_event.is_set():
                            raise DependencyCancelledError('已取消下载')
                        if not _v0:
                            continue
                        _v4.write(_v0)
                        _v3 += len(_v0)
                        if callable(on_progress):
                            on_progress(_v3, _v8)

    def _fetch_text(self, url: str) -> str:
        import httpx
        _v3 = validate_download_url(url)
        _v1 = self._http_client_factory() if callable(self._http_client_factory) else httpx.Client(follow_redirects=True, timeout=30.0)
        with _v1 as _v0:
            _v2 = _v0.get(_v3)
            validate_download_url(str(_v2.url))
            if _v2.status_code != 200:
                raise DependencyIntegrityError(f'获取官方校验清单失败（HTTP {_v2.status_code}），请重试')
            return _v2.text

    def install_or_update(self, item_id: str, *, force_update: bool=False, on_status: Callable[[str], None] | None=None, on_progress: Callable[[int, int], None] | None=None, cancel_event: threading.Event | None=None) -> dict:
        if item_id not in self._specs:
            raise ValueError(f'未知依赖项：{item_id}')
        _v8 = self._specs[item_id]
        if not force_update:
            _v9 = self.inspect_one(item_id)
            if _v9.installed:
                return {'ok': True, 'id': item_id, 'action': 'already_installed', 'path': _v9.resolved_path}

        def _say(msg: str) -> None:
            if callable(on_status):
                on_status(msg)
        if _v8.category == 'model':
            if _v8.model_kind == 'qa':
                from flow_studio.core import image_qa_scorer as iqa
                _say(f'正在下载并校验 {_v8.name}…')
                _v4 = iqa.ensure_qa_model_downloaded(_v8.filename, models_dir=self.qa_models_dir, on_status=on_status, cancel_event=cancel_event)
                return {'ok': True, 'id': item_id, 'action': 'installed', 'path': str(_v4)}
            from flow_studio.core import local_upscaler as lu
            _say(f'正在下载并校验 {_v8.name}…')
            _v4 = lu.ensure_model_downloaded(_v8.filename, models_dir=self.upscale_models_dir, on_status=on_status, on_progress=on_progress, cancel_event=cancel_event, verify_existing_sha256=True)
            return {'ok': True, 'id': item_id, 'action': 'installed', 'path': str(_v4)}
        if not _v8.download_url:
            raise DependencyIntegrityError(f'当前系统平台暂不支持自动下载 {_v8.name}，请通过系统包管理器安装')
        self.bin_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=f'afs_dep_{item_id}_') as _v13:
            _v14 = Path(_v13)
            _v6 = _v14 / f'{_v8.id}.part'
            try:
                _say(f'正在从官方源下载 {_v8.name}…')
                self._download_to_temp(_v8.download_url, _v6, on_progress=on_progress, cancel_event=cancel_event)
                if _v8.checksum_url:
                    _say(f'正在验证 {_v8.name} 官方 SHA-256 签名…')
                    _v12 = self._fetch_text(_v8.checksum_url)
                    _v11 = _v8.checksum_asset_name or _v8.filename
                    _v1 = parse_sha256sums_for_file(_v12, _v11)
                    if not _v1:
                        raise DependencyIntegrityError(f'官方校验清单中未找到 {_v11} 的 SHA-256，已中止安装')
                    _v0 = compute_file_sha256(_v6)
                    if _v0 != _v1:
                        raise DependencyIntegrityError(f'{_v8.name} 完整性校验失败（SHA-256 不匹配，文件可能损坏），已自动清理，请点击重试再次下载')
                if _v8.archive_members:
                    _say(f'正在校验压缩包并安全提取 {_v8.name}…')
                    if _v8.archive_type == 'tar':
                        _v2 = safe_extract_tar_members(_v6, _v8.archive_members, self.bin_dir)
                    else:
                        _v2 = safe_extract_zip_members(_v6, _v8.archive_members, self.bin_dir)
                    _v7 = str(self.bin_dir / _v8.filename)
                    return {'ok': True, 'id': item_id, 'action': 'updated' if force_update else 'installed', 'path': _v7, 'files': [str(_v5) for _v5 in _v2]}
                _say(f'正在校验 {_v8.name} 可执行文件完整性…')
                verify_executable_header(_v6)
                if not _is_windows():
                    _v6.chmod(493)
                _v3 = self.bin_dir / _v8.filename
                _v10 = self.bin_dir / f'.{_v8.filename}.{os.getpid()}.new'
                shutil.copy2(_v6, _v10)
                try:
                    _v10.replace(_v3)
                except Exception:
                    _v10.unlink(missing_ok=True)
                    raise
                return {'ok': True, 'id': item_id, 'action': 'updated' if force_update else 'installed', 'path': str(_v3)}
            except Exception:
                _v6.unlink(missing_ok=True)
                raise

    def run_yt_dlp_self_update(self) -> tuple[bool, str]:
        _v0 = self.bin_dir / _exe_name('yt-dlp')
        if not _v0.is_file():
            return (False, 'bin 目录中尚未安装 yt-dlp，请先点击安装')
        _v1: dict = {'capture_output': True, 'text': True, 'encoding': 'utf-8', 'errors': 'replace', 'timeout': 120}
        if _is_windows():
            _v1['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 134217728)
        _v3 = subprocess.run([str(_v0), '-U'], **_v1)
        _v2 = (_v3.stdout or _v3.stderr or '').strip()
        return (_v3.returncode == 0, _v2 or ('更新完成' if _v3.returncode == 0 else '更新失败'))
