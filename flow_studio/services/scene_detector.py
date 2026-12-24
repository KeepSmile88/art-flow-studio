#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from flow_studio.common.app_logging import get_logger
from flow_studio.common.pinned_deps import SCENEDETECT_SPEC, SCENEDETECT_VERSION, dependency_conflicts, pip_install_args, version_matches
from flow_studio.common.subprocess_env import UTF8_TEXT_KWARGS, utf8_env
_log = get_logger(__name__)
PINNED_VERSION = SCENEDETECT_VERSION
INSTALL_SPEC = SCENEDETECT_SPEC
INSTALL_HINT = f'PySceneDetect 未安装（可选依赖，不影响抽帧：场景检测自动回退 ffmpeg）。点抽帧窗「一键安装 PySceneDetect」即可（{INSTALL_SPEC}，体积小）。'

def _metadata_version() -> str:
    try:
        from importlib import metadata
        _v0 = metadata.version('scenedetect')
        if _v0:
            return _v0
    except Exception:
        _log.debug('scenedetect metadata 版本查询回退', exc_info=True)
    try:
        import scenedetect as _sd
        return str(getattr(_sd, '__version__', '') or '').strip()
    except Exception:
        _log.debug('scenedetect 模块导入失败', exc_info=True)
        return ''
_STATUS_CACHE: dict = {}

def scenedetect_status(refresh: bool=False) -> dict:
    if _STATUS_CACHE and (not refresh):
        return dict(_STATUS_CACHE)
    _v1 = _metadata_version()
    _v0 = {'installed': bool(_v1), 'version': _v1, 'pinned_version': PINNED_VERSION, 'version_ok': version_matches(_v1, PINNED_VERSION), 'conflicts': dependency_conflicts(packages={'scenedetect'})}
    _STATUS_CACHE.clear()
    _STATUS_CACHE.update(_v0)
    return dict(_v0)

def build_install_cmd(python: str | None=None) -> list[str]:
    return [python or sys.executable, '-m', 'pip', *pip_install_args([INSTALL_SPEC])]
from flow_studio.services.transcriber import PIP_INSTALL_LOCK
_INSTALL_LOCK = PIP_INSTALL_LOCK

def install_scenedetect(on_line=None, popen=None) -> dict:
    with PIP_INSTALL_LOCK:
        return _install_scenedetect_locked(on_line, popen)

def _install_scenedetect_locked(on_line=None, popen=None) -> dict:
    from flow_studio.common.app_meta import is_frozen_binary
    if popen is None and is_frozen_binary():
        return {'ok': False, 'error': '当前为独立打包版（EXE/App），无法在运行时通过内置 pip 动态安装 Python 包；视频抽帧已自动使用内置 ffmpeg 正常工作（无需额外安装）。'}
    _v0 = build_install_cmd()
    _v2 = {}
    if sys.platform.startswith('win'):
        _v2['creationflags'] = subprocess.CREATE_NO_WINDOW
    try:
        _v4 = (popen or subprocess.Popen)(_v0, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=utf8_env(), **UTF8_TEXT_KWARGS, **_v2)
    except OSError as _v1:
        return {'ok': False, 'error': f'安装无法启动：{_v1}'}
    if popen is None:
        from flow_studio.services.video_downloader import register_external_proc
        register_external_proc(_v4)
    _v6: list[str] = []
    try:
        for _v3 in _v4.stdout or []:
            _v3 = _v3.rstrip()
            if _v3:
                _v6.append(_v3)
                if on_line is not None:
                    on_line(_v3)
        _v4.wait()
    finally:
        if popen is None:
            from flow_studio.services.video_downloader import unregister_external_proc
            unregister_external_proc(_v4)
    _v5 = scenedetect_status(refresh=True)
    if _v4.returncode == 0 and _v5['version_ok']:
        return {'ok': True, 'version': _v5['version']}
    if _v4.returncode == 0:
        return {'ok': False, 'error': f"安装后版本 {_v5['version'] or '不可读'} 与锁定版 {PINNED_VERSION} 不符（可重试重装）"}
    return {'ok': False, 'error': '安装失败（可重试）：' + ('\n'.join(_v6[-5:]) or f'退出码 {_v4.returncode}')}

def content_threshold(scene_threshold: float) -> float:
    return round(min(max(float(scene_threshold), 0.05), 0.95) * 60, 2)

def adaptive_threshold(scene_threshold: float) -> float:
    _v0 = min(max(float(scene_threshold), 0.05), 0.95)
    return round(1.0 + _v0 * 5.0, 2)

class SceneCancelled(RuntimeError):
    pass

def _release_stream(stream) -> None:
    try:
        _v1 = getattr(stream, 'close', None)
        if callable(_v1):
            _v1()
            return
        _v0 = getattr(stream, 'capture', None)
        _v2 = getattr(_v0, 'release', None)
        if callable(_v2):
            _v2()
        if hasattr(stream, '_cap'):
            stream._cap = None
    except Exception:
        _log.debug('场景检测 stream 释放失败', exc_info=True)

def detect_scene_timestamps(video: str | Path, scene_threshold: float=0.4, start_sec: float=0.0, end_sec: float=0.0, cancel_event=None, on_progress=None) -> list[float]:
    from scenedetect import AdaptiveDetector, FrameTimecode, SceneManager, open_video
    start = max(float(start_sec or 0.0), 0.0)
    _v2 = float(end_sec or 0.0)
    stream = open_video(str(Path(video).resolve()))
    try:
        fps = float(stream.frame_rate or 0) or 30.0
        _v1 = 0.0
        try:
            _v1 = float(stream.duration.get_seconds())
        except Exception:
            _log.debug('视频时长不可读，进度按帧数报', exc_info=True)
        span_end = _v2 or _v1
        manager = SceneManager()
        manager.add_detector(AdaptiveDetector(adaptive_threshold=adaptive_threshold(scene_threshold), min_content_val=content_threshold(scene_threshold)))
        if start:
            stream.seek(FrameTimecode(max(start - 2.0, 0.0), fps))
        done = threading.Event()
        last_pct = [-1]

        def _watchdog() -> None:
            while not done.wait(0.1):
                if cancel_event is not None and cancel_event.is_set():
                    manager.stop()
                    return
                if on_progress is not None and span_end > start:
                    try:
                        _v0 = int(stream.frame_number)
                    except Exception:
                        continue
                    _v1 = int(min(max((_v0 / fps - start) / (span_end - start), 0.0), 1.0) * 100)
                    if _v1 != last_pct[0] and _v1 % 5 == 0:
                        last_pct[0] = _v1
                        on_progress(f'场景检测中 {_v1}%')
        _v6 = threading.Thread(target=_watchdog, daemon=True, name='scene-cancel-watchdog')
        _v6.start()
        try:
            manager.detect_scenes(stream, end_time=FrameTimecode(_v2, fps) if _v2 else None, show_progress=False)
        finally:
            done.set()
            _v6.join(timeout=2)
        if cancel_event is not None and cancel_event.is_set():
            raise SceneCancelled('场景检测已取消')
        _v4 = manager.get_scene_list()
        _v5 = [float(_v3.get_seconds()) for _v3, _v0 in _v4]
        return filter_timestamps(_v5, start_sec, end_sec)
    finally:
        _release_stream(stream)

def filter_timestamps(stamps, start_sec: float=0.0, end_sec: float=0.0) -> list[float]:
    _v2 = max(float(start_sec or 0.0), 0.0)
    _v0 = float(end_sec or 0.0)
    _v1 = [_v2]
    for _v3 in sorted((float(t) for t in stamps)):
        if _v3 <= _v2 + 0.05:
            continue
        if _v0 and _v3 >= _v0:
            continue
        if _v3 - _v1[-1] < 0.05:
            continue
        _v1.append(round(_v3, 3))
    return _v1

def which_scenedetect(which=shutil.which) -> str:
    return which('scenedetect') or ''
