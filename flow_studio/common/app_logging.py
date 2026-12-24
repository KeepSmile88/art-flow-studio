#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import faulthandler
import itertools
import logging
import platform
import re
import sys
import threading
import traceback
from collections import deque
from datetime import datetime
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from typing import NamedTuple
from flow_studio.common.app_meta import APP_NAME, APP_VERSION, format_version
_FORMAT = '%(asctime)s [%(levelname)s] %(name)s [%(threadName)s] %(message)s'
_configured = False
_crash_dir: Path | None = None
_recent_provider = None
_crash_notify = None
_faulthandler_file = None
_crash_counter = itertools.count(1)

class LogEntry(NamedTuple):
    seq: int
    levelno: int
    level: str
    text: str

class RingBufferHandler(logging.Handler):

    def __init__(self, capacity: int=5000):
        super().__init__()
        self.capacity = max(100, capacity)
        self._buf: deque[LogEntry] = deque(maxlen=self.capacity)
        self._seq = itertools.count(1)
        self._lock = threading.Lock()
        self._flow_studio_owned = True

    def emit(self, record: logging.LogRecord) -> None:
        try:
            _v0 = self.format(record)
        except Exception:
            self.handleError(record)
            return
        with self._lock:
            self._buf.append(LogEntry(next(self._seq), record.levelno, record.levelname, _v0))

    def snapshot(self, since_seq: int=0) -> list[LogEntry]:
        with self._lock:
            return [_v0 for _v0 in self._buf if _v0.seq > since_seq]

    @property
    def latest_seq(self) -> int:
        with self._lock:
            return self._buf[-1].seq if self._buf else 0

    def __len__(self) -> int:
        with self._lock:
            return len(self._buf)
_ring_buffer: RingBufferHandler | None = None

def get_ring_buffer() -> RingBufferHandler:
    global _ring_buffer
    if _ring_buffer is None:
        _ring_buffer = RingBufferHandler()
        _ring_buffer.setFormatter(logging.Formatter(_FORMAT))
    return _ring_buffer
_LEVEL_RE = re.compile('\\[(DEBUG|INFO|WARN|WARNING|ERROR|CRITICAL)\\]')
_LEVEL_NO = {'DEBUG': logging.DEBUG, 'INFO': logging.INFO, 'WARN': logging.WARNING, 'WARNING': logging.WARNING, 'ERROR': logging.ERROR, 'CRITICAL': logging.CRITICAL}

def parse_level(line: str) -> tuple[int, str]:
    _v0 = _LEVEL_RE.search(line or '')
    if not _v0:
        return (logging.INFO, 'INFO')
    _v1 = _v0.group(1)
    return (_LEVEL_NO[_v1], 'WARNING' if _v1 == 'WARN' else _v1)

def tail_lines(path: str | Path, max_lines: int=2000) -> list[str]:
    path = Path(path)
    try:
        _v5 = path.stat().st_size
    except OSError:
        return []
    if _v5 == 0 or max_lines <= 0:
        return []
    _v0 = 64 * 1024
    _v1 = b''
    try:
        with open(path, 'rb') as _v2:
            while _v5 > 0 and _v1.count(b'\n') <= max_lines:
                _v4 = min(_v0, _v5)
                _v5 -= _v4
                _v2.seek(_v5)
                _v1 = _v2.read(_v4) + _v1
                _v0 *= 2
    except OSError:
        return []
    _v3 = _v1.decode('utf-8', errors='replace').splitlines()
    return _v3[-max_lines:]

def list_crash_files(log_dir: str | Path) -> list[Path]:
    log_dir = Path(log_dir)
    try:
        _v1 = [_v2 for _v2 in log_dir.glob('crash_*.log') if _v2.is_file()]
        _v0 = log_dir / 'faulthandler.log'
        if _v0.is_file() and _v0.stat().st_size > 0:
            _v1.append(_v0)
    except OSError:
        return []
    return sorted(_v1, key=lambda p: p.stat().st_mtime, reverse=True)

def setup_logging(log_dir: str | Path, level: str='INFO', retention_days: int=14, console: bool=True) -> logging.Logger:
    global _configured, _crash_dir
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    _crash_dir = log_dir
    _v8 = logging.getLogger('flow_studio')
    _v8.setLevel(getattr(logging, level.upper(), logging.INFO))
    target = str(log_dir / 'flow_studio.log')
    _v9 = [_v5 for _v5 in _v8.handlers if getattr(_v5, '_flow_studio_owned', False)]
    _v3 = any((isinstance(_v5, TimedRotatingFileHandler) and _v5.baseFilename == target for _v5 in _v9))
    _v7 = sys.stderr is not None and hasattr(sys.stderr, 'write')
    _v11 = bool(console and _v7)
    _v1 = any((type(_v5) is logging.StreamHandler for _v5 in _v9)) == _v11
    _v10 = get_ring_buffer()
    if _v10 not in _v8.handlers:
        _v8.addHandler(_v10)
    if _configured and _v3 and _v1:
        return _v8
    for _v6 in _v9:
        if _v6 is _v10:
            continue
        _v8.removeHandler(_v6)
        try:
            _v6.close()
        except Exception:
            pass
    _v4 = logging.Formatter(_FORMAT)
    _v2 = TimedRotatingFileHandler(log_dir / 'flow_studio.log', when='midnight', backupCount=max(1, retention_days), encoding='utf-8')
    _v2.setFormatter(_v4)
    _v2._flow_studio_owned = True
    _v8.addHandler(_v2)
    if _v11:
        _v0 = logging.StreamHandler(sys.stderr)
        _v0.setFormatter(_v4)
        _v0._flow_studio_owned = True
        _v8.addHandler(_v0)
    _v8.propagate = False
    _configured = True
    return _v8

def set_level(level: str) -> None:
    logging.getLogger('flow_studio').setLevel(getattr(logging, level.upper(), logging.INFO))

def get_logger(name: str='flow_studio') -> logging.Logger:
    return logging.getLogger(name)

def write_crash_file(exc_type, exc_value, exc_tb, source: str='main') -> Path | None:
    if _crash_dir is None:
        return None
    try:
        _crash_dir.mkdir(parents=True, exist_ok=True)
        _v3 = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        _v1 = _crash_dir / f'crash_{_v3}_{threading.get_ident()}_{next(_crash_counter)}.log'
        _v0 = [f'{APP_NAME} {format_version(APP_VERSION)} 崩溃报告', f'时间：{datetime.now():%Y-%m-%d %H:%M:%S}', f'来源：{source}（线程 {threading.current_thread().name}）', f'系统：{platform.platform()}', f'Python：{sys.version.split()[0]}', '', '---- 堆栈 ----', ''.join(traceback.format_exception(exc_type, exc_value, exc_tb))]
        if _recent_provider is not None:
            try:
                _v2 = _recent_provider() or []
            except Exception:
                _v2 = []
            if _v2:
                _v0 += ['', '---- 最近运行日志 ----'] + list(_v2)
        _v1.write_text('\n'.join(_v0), encoding='utf-8')
        return _v1
    except Exception:
        return None

def _handle_crash(exc_type, exc_value, exc_tb, source: str) -> None:
    _v1 = get_logger()
    _v1.critical('未捕获异常（%s）：%s', source, exc_value, exc_info=(exc_type, exc_value, exc_tb))
    _v0 = write_crash_file(exc_type, exc_value, exc_tb, source)
    if _v0 is not None and _crash_notify is not None:
        _notify_crash(_v0, f'{exc_type.__name__}: {exc_value}')

def _notify_crash(crash_path, exc_text: str) -> None:
    notify = _crash_notify
    if notify is None:
        return
    if threading.current_thread() is threading.main_thread():
        try:
            notify(crash_path, exc_text)
        except Exception:
            pass
        return
    try:
        from PySide6.QtCore import QCoreApplication, QTimer
        _v0 = QCoreApplication.instance()
        if _v0 is not None:
            QTimer.singleShot(0, _v0, lambda: notify(crash_path, exc_text))
            return
    except Exception:
        pass
    try:
        notify(crash_path, exc_text)
    except Exception:
        pass

def install_crash_handlers(crash_dir: str | Path, recent_provider=None, crash_notify=None) -> None:
    global _crash_dir, _recent_provider, _crash_notify, _faulthandler_file
    _crash_dir = Path(crash_dir)
    _crash_dir.mkdir(parents=True, exist_ok=True)
    _recent_provider = recent_provider
    _crash_notify = crash_notify

    def sys_hook(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        _handle_crash(exc_type, exc_value, exc_tb, '主线程')

    def thread_hook(args):
        if issubclass(args.exc_type, SystemExit):
            return
        _handle_crash(args.exc_type, args.exc_value, args.exc_traceback, f"子线程 {(args.thread.name if args.thread else '?')}")
    sys.excepthook = sys_hook
    threading.excepthook = thread_hook
    try:
        if _faulthandler_file is not None:
            try:
                faulthandler.disable()
                _faulthandler_file.close()
            except Exception:
                pass
            _faulthandler_file = None
        _faulthandler_file = open(_crash_dir / 'faulthandler.log', 'a', encoding='utf-8')
        faulthandler.enable(file=_faulthandler_file, all_threads=True)
    except (OSError, RuntimeError):
        _faulthandler_file = None
_crash_counter = itertools.count(1)

def install_qt_message_handler() -> None:
    try:
        from PySide6.QtCore import QtMsgType, qInstallMessageHandler
    except ImportError:
        return
    level_map = {QtMsgType.QtDebugMsg: logging.DEBUG, QtMsgType.QtInfoMsg: logging.INFO, QtMsgType.QtWarningMsg: logging.WARNING, QtMsgType.QtCriticalMsg: logging.ERROR, QtMsgType.QtFatalMsg: logging.CRITICAL}
    _NOISY_QT_WARNINGS = ('QEventDispatcherWin32Private::registerTimer: Failed to create a precise timer',)

    def handler(msg_type, context, message):
        _v1 = get_logger('flow_studio.qt')
        _v0 = level_map.get(msg_type, logging.WARNING)
        if _v0 == logging.WARNING and any((pat in str(message) for pat in _NOISY_QT_WARNINGS)):
            _v0 = logging.DEBUG
        _v1.log(_v0, 'Qt: %s', message)
        if msg_type == QtMsgType.QtFatalMsg:
            write_crash_file(RuntimeError, RuntimeError(message), None, 'Qt 致命消息')
    qInstallMessageHandler(handler)

def asyncio_exception_handler(loop, context) -> None:
    _v0 = context.get('exception')
    _v2 = context.get('message', 'asyncio 异常')
    _v1 = get_logger('flow_studio.asyncio')
    if _v0 is not None:
        _v1.error('%s：%s', _v2, _v0, exc_info=(type(_v0), _v0, _v0.__traceback__))
        write_crash_file(type(_v0), _v0, _v0.__traceback__, 'asyncio 事件循环')
    else:
        _v1.error('%s（%s）', _v2, context)

def guard_slot(fn, log=None):

    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ValueError as _v0:
            if log is not None:
                log.warn('界面操作校验失败', str(_v0))
            else:
                get_logger().warning('界面操作校验失败：%s', _v0)
            return None
        except Exception:
            _v2, _v3, _v1 = sys.exc_info()
            if log is not None:
                log.error('界面操作异常', str(_v3))
            _handle_crash(_v2, _v3, _v1, 'UI 槽函数')
            return None
    return wrapper
