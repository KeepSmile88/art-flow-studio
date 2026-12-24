#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import logging
import threading
import qtawesome as qta
from PySide6.QtCore import QEvent, QObject, Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import QComboBox, QFrame, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMenu, QProgressBar, QSlider, QSplitter, QVBoxLayout, QWidget

def safe_emit(signal, *args) -> bool:
    try:
        signal.emit(*args)
        return True
    except RuntimeError as _v0:
        logging.getLogger('flow_studio.ui_widgets').debug('safe_emit 接收者已销毁，丢弃：%s', _v0)
        return False

class BackgroundCall(QThread):
    result_ready = Signal(object, object)

    def __init__(self, fn):
        super().__init__()
        self._fn = fn

    def run(self) -> None:
        try:
            _v2, _v1 = (self._fn(), None)
        except Exception as _v0:
            _v2, _v1 = (None, _v0)
        safe_emit(self.result_ready, _v2, _v1)
_live_background_calls: set[BackgroundCall] = set()
_background_lock = threading.Lock()
_background_shutdown = False
from flow_studio.services.transcriber import TRANSCRIBE_LOCK

def run_in_background(fn, on_done) -> BackgroundCall:
    with _background_lock:
        if _background_shutdown:
            raise RuntimeError('应用正在退出，拒绝新的后台调用')
        call = BackgroundCall(fn)
        _live_background_calls.add(call)
    call.result_ready.connect(on_done, Qt.ConnectionType.QueuedConnection)

    def _release():
        with _background_lock:
            _live_background_calls.discard(call)
        call.deleteLater()
    call.finished.connect(_release)
    call.start()
    return call

def reset_background_calls() -> None:
    global _background_shutdown
    with _background_lock:
        _background_shutdown = False

def shutdown_background_calls(timeout_ms: int=3000) -> int:
    global _background_shutdown
    with _background_lock:
        _background_shutdown = True
        _v1 = list(_live_background_calls)
    _v2 = 0
    for _v0 in _v1:
        if _v0.isRunning() and (not _v0.wait(timeout_ms)):
            _v2 += 1
            _log.warning('后台调用退出等待超时，保留持有不销毁')
    return _v2

def qt_object_alive(obj) -> bool:
    if obj is None:
        return False
    try:
        from shiboken6 import isValid
        return bool(isValid(obj))
    except Exception:
        _log.debug('可预期异常回退默认值（qt_object_alive）', exc_info=True)
        return True

class PasswordLineEdit(QLineEdit):

    def __init__(self, text: str='', parent=None):
        super().__init__(text, parent)
        self.setEchoMode(QLineEdit.EchoMode.Password)
        self.setClearButtonEnabled(True)
        self._visible = False
        self._eye_action = self.addAction(qta.icon('fa5s.eye'), QLineEdit.ActionPosition.TrailingPosition)
        self._eye_action.setToolTip('显示/隐藏输入内容（默认隐藏防窥屏）')
        self._eye_action.triggered.connect(self.toggle_visible)

    def toggle_visible(self) -> None:
        self._visible = not self._visible
        self.setEchoMode(QLineEdit.EchoMode.Normal if self._visible else QLineEdit.EchoMode.Password)
        self._eye_action.setIcon(qta.icon('fa5s.eye-slash' if self._visible else 'fa5s.eye'))

    @property
    def password_visible(self) -> bool:
        return self._visible

def generate_token(nbytes: int=24) -> str:
    import secrets
    return secrets.token_urlsafe(nbytes)

def token_field_row(edit, parent, on_saved, label: str='令牌'):
    from PySide6.QtWidgets import QHBoxLayout, QMessageBox, QToolButton, QWidget
    _v1 = QWidget(parent)
    _v2 = QHBoxLayout(_v1)
    _v2.setContentsMargins(0, 0, 0, 0)
    _v2.setSpacing(6)
    _v2.addWidget(edit, stretch=1)
    _v0 = QToolButton(_v1)
    _v0.setIcon(qta.icon('fa5s.dice'))
    _v0.setToolTip(f'随机生成{label}（强随机，生成后自动保存）')
    _v0.setAccessibleName(f'随机生成{label}')

    def _generate():
        if edit.text().strip():
            _v0 = QMessageBox.question(parent, f'覆盖{label}', f'已有{label}，生成新令牌将覆盖旧令牌。\n插件/MCP/API 客户端需同步更新为新令牌，否则会被拒绝。继续？')
            if _v0 != QMessageBox.StandardButton.Yes:
                return
        _v1 = generate_token()
        edit.setText(_v1)
        on_saved(_v1)
        copy_sensitive_text(_v1)
        QMessageBox.information(parent, f'{label}已生成', f'新{label}已自动保存并复制到剪贴板，请同步更新插件/MCP/API 客户端。')
    _v0.clicked.connect(_generate)
    _v2.addWidget(_v0)
    _v1.generate_button = _v0
    return _v1

def enable_clear_buttons(root: QWidget) -> int:
    _v0 = 0
    for _v1 in root.findChildren(QLineEdit):
        if not _v1.isClearButtonEnabled():
            _v1.setClearButtonEnabled(True)
        _v0 += 1
    return _v0
CLIPBOARD_HISTORY_EXCLUSION_FORMATS: tuple[tuple[str, bytes], ...] = (('ExcludeClipboardContentFromMonitorProcessing', b'\x00\x00\x00\x00'), ('CanIncludeInClipboardHistory', b'\x00\x00\x00\x00'), ('CanUploadToCloudClipboard', b'\x00\x00\x00\x00'), ('org.nspasteboard.ConcealedType', b'1'))
_LAST_SENSITIVE_CLIPBOARD_SECRET: str = ''
_CLIPBOARD_CLEANUP_ARMED: bool = False

def _clear_sensitive_clipboard_on_exit() -> None:
    global _LAST_SENSITIVE_CLIPBOARD_SECRET
    try:
        from PySide6.QtGui import QGuiApplication
        _v0 = QGuiApplication.instance()
        if _v0 is None:
            return
        _v1 = _v0.clipboard()
        if _v1 is None:
            return
        if _v0.platformName() == 'offscreen' or (_LAST_SENSITIVE_CLIPBOARD_SECRET and _v1.text() == _LAST_SENSITIVE_CLIPBOARD_SECRET):
            _v1.clear()
    except Exception:
        pass
    finally:
        _LAST_SENSITIVE_CLIPBOARD_SECRET = ''

def set_clipboard_sensitive_text(secret: str, clipboard=None) -> bool:
    global _CLIPBOARD_CLEANUP_ARMED, _LAST_SENSITIVE_CLIPBOARD_SECRET
    import atexit
    from PySide6.QtCore import QMimeData
    from PySide6.QtGui import QGuiApplication
    if not secret:
        return False
    _v1 = clipboard if clipboard is not None else QGuiApplication.clipboard()
    if _v1 is None:
        return False
    _v4 = QMimeData()
    _v4.setText(str(secret))
    for _v3, _v2 in CLIPBOARD_HISTORY_EXCLUSION_FORMATS:
        _v4.setData(_v3, _v2)
    _v1.setMimeData(_v4)
    _LAST_SENSITIVE_CLIPBOARD_SECRET = str(secret)
    if clipboard is None and (not _CLIPBOARD_CLEANUP_ARMED):
        _CLIPBOARD_CLEANUP_ARMED = True
        atexit.register(_clear_sensitive_clipboard_on_exit)
        _v0 = QGuiApplication.instance()
        if _v0 is not None:
            try:
                _v0.aboutToQuit.connect(_clear_sensitive_clipboard_on_exit)
            except Exception:
                pass
    return True

def copy_sensitive_text(secret: str, on_copied=None, *, masked_label: str='敏感令牌（已排除系统剪贴板历史）') -> bool:
    if not set_clipboard_sensitive_text(secret):
        return False
    if on_copied is not None:
        on_copied(masked_label)
    return True

def copy_text(text: str, on_copied=None) -> bool:
    from PySide6.QtWidgets import QApplication
    if not text:
        return False
    QApplication.clipboard().setText(text)
    if on_copied is not None:
        on_copied(text)
    return True

class CopyLabel(QLabel):

    def __init__(self, text: str='', parent=None, on_copied=None, copy_value=None):
        super().__init__(text, parent)
        self.on_copied = on_copied
        self.copy_value = copy_value
        self.setToolTip('双击复制')
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)

    def setToolTip(self, tip: str) -> None:
        if tip and '双击复制' not in tip:
            tip = tip + '（双击复制）'
        super().setToolTip(tip)

    def value(self) -> str:
        return self.copy_value() if callable(self.copy_value) else self.copy_value or self.text()

    def mouseDoubleClickEvent(self, event) -> None:
        copy_text(self.value(), self.on_copied)
        super().mouseDoubleClickEvent(event)

    def _menu(self, pos) -> None:
        _v1 = QMenu(self)
        _v0 = _v1.addAction('复制')
        _v0.setToolTip('复制到剪贴板')
        _v0.triggered.connect(lambda: copy_text(self.value(), self.on_copied))
        _v1.exec(self.mapToGlobal(pos))

def add_table_copy_menu(table, on_copied=None) -> None:
    if table.property('_copy_menu_installed'):
        return
    table.setProperty('_copy_menu_installed', True)
    table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def show_menu(pos):
        item = table.itemAt(pos)
        if item is None:
            return
        _v2 = QMenu(table)
        _v0 = _v2.addAction('复制单元格')
        _v0.triggered.connect(lambda: copy_text(item.text(), on_copied))
        _v1 = _v2.addAction('复制整行')
        row = item.row()
        _v1.triggered.connect(lambda: copy_text('\t'.join((table.item(row, c).text() if table.item(row, c) else '' for c in range(table.columnCount()))), on_copied))
        _v2.exec(table.viewport().mapToGlobal(pos))
    table.customContextMenuRequested.connect(show_menu)

def restore_window_geometry(window, config, prefix: str) -> bool:
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QGuiApplication
    _v1 = config.get(f'ui.{prefix}_geometry', None)
    _v5 = QGuiApplication.primaryScreen()
    if _v5 is None:
        return False
    _v0 = _v5.availableGeometry()
    if isinstance(_v1, (list, tuple)) and len(_v1) == 4:
        _v7, _v8, _v6, _v2 = (int(v) for v in _v1)
        if _v6 <= 8 or _v2 <= 8:
            return False
        _v3 = window.minimumSize()
        _v6 = max(_v6, _v3.width())
        _v2 = max(_v2, _v3.height())
        rect = QRect(_v7, _v8, _v6, _v2)
        _v4 = any((s.availableGeometry().intersects(rect) for s in QGuiApplication.screens()))
        if _v4:
            from flow_studio.ui.edge_hide import clamp_to_screen
            window.setGeometry(clamp_to_screen(rect))
        else:
            _v6 = min(_v6, _v0.width())
            _v2 = min(_v2, _v0.height())
            window.setGeometry(_v0.x() + (_v0.width() - _v6) // 2, _v0.y() + (_v0.height() - _v2) // 2, _v6, _v2)
        if config.get(f'ui.{prefix}_maximized', False):
            window.showMaximized()
        return True
    return False

class WindowStateSaver:

    def __init__(self, window, config, prefix: str):
        from PySide6.QtCore import QEvent, QObject, QTimer
        self.window = window
        self.config = config
        self.prefix = prefix
        self._timer = QTimer(window)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.save_now)
        saver = self

        class _Filter(QObject):

            def eventFilter(self, obj, event):
                if obj is not saver.window:
                    return False
                if event.type() == QEvent.Type.Close:
                    saver.stop(save=True)
                elif event.type() in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.WindowStateChange):
                    saver._timer.start(500)
                return False
        self._filter = _Filter(window)
        window.installEventFilter(self._filter)
        window.destroyed.connect(lambda *_: saver.stop())

    def stop(self, save: bool=False) -> None:
        try:
            self._timer.stop()
        except RuntimeError:
            pass
        if save:
            self.save_now()

    def save_now(self) -> None:
        try:
            _v3 = self.window.isMinimized()
        except RuntimeError:
            return
        if _v3:
            return
        if getattr(self.window, '_edge_strip_active', False):
            return
        _v0 = getattr(self.window, '_edge_hide', None)
        if _v0 is not None and _v0.is_expanding():
            return
        _v2 = self.window.isMaximized()
        self.config.set(f'ui.{self.prefix}_maximized', bool(_v2))
        if not _v2:
            _v1 = self.window.geometry()
            if _v1.width() <= 8 or _v1.height() <= 8:
                return
            self.config.set(f'ui.{self.prefix}_geometry', [_v1.x(), _v1.y(), _v1.width(), _v1.height()])

def clamp_rect_to_screens(rect, screens):
    x, y, w, h = (int(v) for v in rect)
    _v0 = next(((_v7, _v8, _v6, _v5) for _v7, _v8, _v6, _v5 in screens if _v7 <= x < _v7 + _v6 and _v8 <= y < _v8 + _v5 and (w >= _v6) and (h >= _v5)), None)
    _v1 = 0
    _v4 = _v0
    for _v7, _v8, _v6, _v5 in screens:
        _v3 = min(x + w, _v7 + _v6) - max(x, _v7)
        _v2 = min(y + h, _v8 + _v5) - max(y, _v8)
        if _v4 is None and _v3 > 0 and (_v2 > 0) and (_v3 * _v2 > _v1):
            _v0, _v1 = ((_v7, _v8, _v6, _v5), _v3 * _v2)
    if _v0 is not None:
        _v7, _v8, _v6, _v5 = _v0
        w = min(w, _v6)
        h = min(h, _v5)
        x = max(_v7, min(x, _v7 + _v6 - w))
        y = max(_v8, min(y, _v8 + _v5 - h))
        return (x, y, w, h)
    _v7, _v8, _v6, _v5 = screens[0]
    w = min(w, _v6)
    h = min(h, _v5)
    return (_v7 + (_v6 - w) // 2, _v8 + (_v5 - h) // 2, w, h)

def watch_screen_changes(window) -> None:
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is None:
        return

    class _Guard(QObject):

        def clamp(self, *_args):
            if not qt_object_alive(window):
                return
            if window.isMaximized() or window.isMinimized():
                return
            _v7 = [_v5.availableGeometry() for _v5 in app.screens()]
            _v1 = getattr(window, '_edge_hide', None)
            if _v1 is not None and _v1.is_expanding():
                return
            if getattr(window, '_edge_strip_active', False):
                _v0 = getattr(window, 'edge_hide', None)
                _v2 = getattr(_v0, '_expanded_geo', None) if _v0 is not None else None
                probe = _v2 or window.geometry()
                if _v7 and (not any((a.intersects(probe) for a in _v7))):
                    if _v0 is not None:
                        _v0.expand()
                    else:
                        window._edge_strip_active = False
                return
            _v6 = [(_v5.availableGeometry().x(), _v5.availableGeometry().y(), _v5.availableGeometry().width(), _v5.availableGeometry().height()) for _v5 in app.screens()] or [(0, 0, 1920, 1080)]
            _v3 = window.geometry()
            _v9, _v10, _v8, _v4 = clamp_rect_to_screens((_v3.x(), _v3.y(), _v3.width(), _v3.height()), _v6)
            if (_v9, _v10, _v8, _v4) != (_v3.x(), _v3.y(), _v3.width(), _v3.height()):
                window.setGeometry(_v9, _v10, _v8, _v4)
    guard = _Guard(window)

    def _bind_screen(screen):
        for _v0 in (screen.geometryChanged, screen.availableGeometryChanged):
            try:
                _v0.connect(guard.clamp, Qt.ConnectionType.UniqueConnection)
            except (RuntimeError, TypeError):
                pass

    def _on_screen_added(screen):
        _bind_screen(screen)
        guard.clamp()
    app.screenAdded.connect(_on_screen_added)
    app.screenRemoved.connect(guard.clamp)
    app.primaryScreenChanged.connect(guard.clamp)
    for _v0 in app.screens():
        _bind_screen(_v0)
    window._screen_clamp = guard

class CollapsibleGroupBox(QGroupBox):

    def __init__(self, title: str, config=None, key: str='', parent=None):
        super().__init__(title, parent)
        self._config = config
        self._key = key
        self._saved_min_h = 0
        self._init_ui()

    def _init_ui(self) -> None:
        self.setCheckable(True)
        _v0 = bool(self._config.get(self._key, False)) if self._config and self._key else False
        self.setChecked(not _v0)
        self.toggled.connect(self._apply_expanded)
        self.setToolTip(self.toolTip() or '双击标题栏或点左侧勾选框折叠/展开')
        self._apply_expanded(self.isChecked(), persist=False)

    def header_height(self) -> int:
        return self.fontMetrics().height() + 18

    @property
    def collapsed(self) -> bool:
        return not self.isChecked()

    def set_collapsed(self, collapsed: bool) -> None:
        self.setChecked(not collapsed)

    def _apply_expanded(self, expanded: bool, persist: bool=True) -> None:
        for _v0 in self.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if expanded:
                if isinstance(_v0, AutoHideLabel) and (not _v0.text()):
                    _v0.setVisible(False)
                else:
                    _v0.setVisible(True)
                _v0.setEnabled(True)
            else:
                _v0.setVisible(False)
        if expanded:
            self.setMinimumHeight(self._saved_min_h)
            self.setMaximumHeight(16777215)
        else:
            if self.minimumHeight() > 0:
                self._saved_min_h = self.minimumHeight()
            self.setMinimumHeight(self.header_height())
            self.setMaximumHeight(self.header_height())
        if persist and self._config is not None and self._key:
            self._config.set(self._key, not expanded)

    def sync_children_visibility(self) -> None:
        self._apply_expanded(self.isChecked(), persist=False)

    def childEvent(self, event) -> None:
        super().childEvent(event)
        if event.type() == QEvent.Type.ChildAdded and self.collapsed:
            _v0 = event.child()
            if isinstance(_v0, QWidget):
                _v0.setVisible(False)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.position().y() <= self.header_height():
            self.setChecked(not self.isChecked())
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

class PersistentSplitter(QSplitter):

    def __init__(self, config, key, defaults, orientation=Qt.Orientation.Vertical, parent=None):
        super().__init__(orientation, parent)
        self._config = config
        self._key = key
        self._defaults = [int(_v0) for _v0 in defaults]
        self.setChildrenCollapsible(False)
        self.setHandleWidth(6)
        self.splitterMoved.connect(self._persist)

    def finish(self) -> None:
        _v1 = self._config.get(self._key, None)
        if isinstance(_v1, (list, tuple)) and len(_v1) == self.count() and all((isinstance(_v0, (int, float)) and _v0 > 0 for _v0 in _v1)):
            self.setSizes([int(_v0) for _v0 in _v1])
        else:
            self.setSizes(self._defaults[:self.count()])
        self._install_handle_filters()

    def reset_sizes(self) -> None:
        self.setSizes(self._defaults[:self.count()])
        self._persist()

    @property
    def default_sizes(self) -> list[int]:
        return list(self._defaults)

    def _persist(self, *_args) -> None:
        if self.count():
            self._config.set(self._key, self.sizes())

    def _install_handle_filters(self) -> None:
        for _v1 in range(1, self.count()):
            _v0 = self.handle(_v1)
            if _v0 is not None:
                _v0.removeEventFilter(self)
                _v0.installEventFilter(self)
                _v0.setToolTip('拖动调整各区比例；双击恢复默认比例')

    def showEvent(self, event):
        super().showEvent(event)
        self._install_handle_filters()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.MouseButtonDblClick:
            self.reset_sizes()
            return True
        if event.type() == QEvent.Type.ContextMenu:
            _v0 = QMenu(self)
            _v0.addAction('恢复默认比例', self.reset_sizes)
            _v0.exec(event.globalPos())
            return True
        return super().eventFilter(obj, event)
from PySide6.QtCore import QPoint, QRect, QSize, Signal
from PySide6.QtWidgets import QLayout, QSizePolicy
_log = logging.getLogger('flow_studio.ui_widgets')

class FlowLayout(QLayout):

    def __init__(self, parent=None, margin=0, h_spacing=6, v_spacing=4):
        super().__init__(parent)
        self._items = []
        self._h = h_spacing
        self._v = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        _v2 = QSize()
        for _v0 in self._items:
            _v2 = _v2.expandedTo(_v0.minimumSize())
        _v1 = self.contentsMargins()
        return _v2 + QSize(_v1.left() + _v1.right(), _v1.top() + _v1.bottom())

    def _do_layout(self, rect, test_only):
        _v4 = self.contentsMargins()
        _v8 = rect.x() + _v4.left()
        _v9 = rect.y() + _v4.top()
        _v3 = 0
        _v5 = rect.right() - _v4.right()
        for _v2 in self._items:
            _v7 = _v2.widget()
            if _v7 is not None and _v7.isHidden():
                continue
            _v1 = _v2.sizeHint()
            _v6 = max(_v1.width(), _v2.minimumSize().width())
            _v0 = max(_v1.height(), _v2.minimumSize().height())
            if _v8 + _v6 > _v5 + 1 and _v3 > 0:
                _v8 = rect.x() + _v4.left()
                _v9 += _v3 + self._v
                _v3 = 0
            if not test_only:
                _v2.setGeometry(QRect(QPoint(_v8, _v9), QSize(_v6, _v0)))
            _v8 += _v6 + self._h
            _v3 = max(_v3, _v0)
        return _v9 + _v3 + _v4.bottom() - rect.y()

def _sync_button_min_width(button) -> None:
    from PySide6.QtGui import QFont, QFontMetrics
    from PySide6.QtWidgets import QAbstractButton
    if not qt_object_alive(button) or getattr(button, '_fs_syncing_w', False):
        return
    button._fs_syncing_w = True
    try:
        _v0 = 0
        if isinstance(button, QAbstractButton):
            _v8 = str(button.text() or '')
            if _v8:
                _v2 = QFont(button.font())
                _v4 = button.property('variant') == 'primary'
                if _v4:
                    _v2.setBold(True)
                _v1 = QFontMetrics(_v2)
                _v6 = 56 if _v4 else 32
                _v3 = 0
                if not button.icon().isNull():
                    _v5 = button.iconSize().width()
                    _v3 = (_v5 if _v5 > 0 else 16) + 8
                _v0 = _v1.horizontalAdvance(_v8) + _v6 + _v3
        _v7 = max(button.sizeHint().width(), _v0)
        if button.minimumWidth() != _v7:
            button.setMinimumWidth(_v7)
            button.updateGeometry()
    finally:
        button._fs_syncing_w = False
_pending_width_buttons: list = []
_width_flush_scheduled = False

def _flush_pending_button_widths() -> None:
    global _width_flush_scheduled
    _width_flush_scheduled = False
    _v0 = list(_pending_width_buttons)
    _pending_width_buttons.clear()
    _v3: set[int] = set()
    for _v2 in _v0:
        _v1 = id(_v2)
        if _v1 in _v3:
            continue
        _v3.add(_v1)
        if qt_object_alive(_v2):
            _sync_button_min_width(_v2)

def _schedule_button_width_sync(button) -> None:
    global _width_flush_scheduled
    _pending_width_buttons.append(button)
    if not _width_flush_scheduled:
        _width_flush_scheduled = True
        QTimer.singleShot(0, _flush_pending_button_widths)

class _ButtonWidthSyncFilter(QObject):

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.FontChange):
            _schedule_button_width_sync(obj)
        return False

def keep_button_text_visible(button) -> None:
    button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
    if not getattr(button, '_fs_width_guard', None):
        _v0 = _ButtonWidthSyncFilter(button)
        button.installEventFilter(_v0)
        button._fs_width_guard = _v0
    _sync_button_min_width(button)

class WideComboBox(QComboBox):

    def popup_width(self) -> int:
        _v3 = self.fontMetrics()
        _v2 = 0
        for _v1 in range(self.count()):
            _v2 = max(_v2, _v3.horizontalAdvance(self.itemText(_v1)))
        _v5 = max(self.width(), _v2 + 48)
        _v4 = self.screen()
        if _v4 is not None:
            _v0 = _v4.availableGeometry().width()
            _v5 = min(_v5, max(self.width(), _v0 - 16))
        return int(_v5)

    def refresh_item_tooltips(self) -> None:
        for _v0 in range(self.count()):
            self.setItemData(_v0, self.itemText(_v0), Qt.ItemDataRole.ToolTipRole)

    def showPopup(self) -> None:
        self.refresh_item_tooltips()
        _v1 = self.view()
        _v2 = self.popup_width()
        _v1.setMinimumWidth(_v2)
        _v1.setMaximumWidth(_v2)
        _v0 = _v1.parentWidget()
        if _v0 is not None:
            _v0.setMinimumWidth(_v2)
        super().showPopup()

def widen_combo_popup(combo) -> None:
    if isinstance(combo, WideComboBox):
        combo.refresh_item_tooltips()
        return
    _v2 = combo.fontMetrics()
    _v1 = max([_v2.horizontalAdvance(combo.itemText(_v0)) for _v0 in range(combo.count())] or [0])
    _v3 = max(combo.width(), _v1 + 48)
    combo.view().setMinimumWidth(int(_v3))
    for _v0 in range(combo.count()):
        combo.setItemData(_v0, combo.itemText(_v0), Qt.ItemDataRole.ToolTipRole)

class LabeledComboBox(QWidget):
    changed = Signal(object)
    currentIndexChanged = Signal(int)

    def __init__(self, options, parent=None, tooltip='', category=''):
        super().__init__(parent)
        self._init_ui(options, parent, tooltip, category)

    def _init_ui(self, options, parent=None, tooltip='', category=''):
        self.category = category
        self._labels = [str(_v2) for _v2, _v1 in options]
        self._values = [_v6 for _v0, _v6 in options]
        _v3 = QHBoxLayout(self)
        _v3.setContentsMargins(0, 0, 0, 0)
        _v3.setSpacing(0)
        self.combo = WideComboBox()
        for _v2, _v7 in options:
            _v5 = f'{category}：{_v2}' if category else str(_v2)
            self.combo.addItem(_v5, _v7)
        self.combo.setToolTip(tooltip or category)
        _v4 = self.combo.fontMetrics()
        _v8 = _v4.horizontalAdvance(self.combo.itemText(0)) + 36
        self.combo.setFixedWidth(max(92, min(_v8, 220)))
        self.combo.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        _v3.addWidget(self.combo, alignment=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        _v3.addStretch(1)
        self.combo.currentIndexChanged.connect(self._on_changed)

    def _on_changed(self, idx):
        self.changed.emit(self.value())
        self.currentIndexChanged.emit(idx)

    def findData(self, value):
        return self._values.index(value) if value in self._values else -1

    def setCurrentIndex(self, idx):
        if 0 <= idx < self.combo.count():
            self.combo.setCurrentIndex(idx)

    def currentIndex(self):
        return self.combo.currentIndex()

    def count(self):
        return self.combo.count()

    def value(self):
        _v0 = self.combo.currentIndex()
        return self._values[_v0] if 0 <= _v0 < len(self._values) else self._values[0]

    def set_value(self, value) -> None:
        if value in self._values:
            self.combo.setCurrentIndex(self._values.index(value))

    def currentData(self):
        return self.value()

    def currentText(self):
        _v0 = self.combo.currentIndex()
        return self._labels[_v0] if 0 <= _v0 < len(self._labels) else ''

    def display_text(self) -> str:
        return self.combo.currentText()

    def setCurrentText(self, text):
        for _v0, (_v1, _v2) in enumerate(zip(self._labels, self._values)):
            if _v1 == text or _v2 == text:
                self.combo.setCurrentIndex(_v0)
                return
        self.set_value(text)
LabeledComboBox = LabeledComboBox
CENTER = Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter
LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

def apply_column_layout(table, spec, stretch_col=None):
    from PySide6.QtWidgets import QHeaderView
    _v3 = table.horizontalHeader()
    _v3.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    _v3.setStretchLastSection(False)
    _v3.setMinimumSectionSize(24)
    _v7 = {}
    _v1 = {}
    for _v4, (_v5, _v6, _v0) in enumerate(spec):
        table.setColumnWidth(_v4, int(_v6))
        _v7[_v5] = int(_v6)
        _v1[_v4] = _v0
        _v2 = table.horizontalHeaderItem(_v4)
        if _v2 is not None:
            _v2.setTextAlignment(_v0)
    if stretch_col is not None:
        _v3.setSectionResizeMode(stretch_col, QHeaderView.ResizeMode.Stretch)
    table._column_alignments = _v1
    table._column_default_widths = _v7
    return _v7

def align_cell(table, row, col):
    _v1 = table.item(row, col)
    _v0 = getattr(table, '_column_alignments', {}).get(col)
    if _v1 is not None and _v0 is not None:
        _v1.setTextAlignment(_v0)
PAGE_MARGINS = (10, 8, 10, 8)
SECTION_SPACING = 8
CONTROL_SPACING = 6
FORM_LABEL_WIDTH = 110

def page_layout(widget):
    from PySide6.QtWidgets import QVBoxLayout
    _v0 = QVBoxLayout(widget)
    _v0.setContentsMargins(*PAGE_MARGINS)
    _v0.setSpacing(SECTION_SPACING)
    return _v0
SETTINGS_MARGINS = (10, 8, 10, 8)
SETTINGS_COLUMN_SPACING = 12

def settings_label_width(labels=()) -> int:
    from PySide6.QtGui import QFontMetrics
    from PySide6.QtWidgets import QApplication
    metrics = QFontMetrics(QApplication.font())
    _v1 = [_v0 for _v0 in labels if _v0 and len(_v0) <= 16]
    _v2 = max((metrics.horizontalAdvance(_v0) for _v0 in _v1), default=metrics.horizontalAdvance('汉' * 8))
    return _v2 + 8

def form_layout(parent, label_width: int | None=None):
    from PySide6.QtWidgets import QFormLayout
    _v0 = QFormLayout(parent)
    _v0.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    _v0.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    _v0.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
    _v0.setHorizontalSpacing(SETTINGS_COLUMN_SPACING)
    _v0.setVerticalSpacing(CONTROL_SPACING)
    _v0.setContentsMargins(*SETTINGS_MARGINS)
    _v0._label_width = label_width
    return _v0

def align_form_labels(form) -> None:
    _v2 = getattr(form, '_label_width', None)
    if not _v2:
        return
    from PySide6.QtWidgets import QFormLayout
    for _v1 in range(form.rowCount()):
        _v0 = form.itemAt(_v1, QFormLayout.ItemRole.LabelRole)
        if _v0 is not None and _v0.widget() is not None:
            _v0.widget().setFixedWidth(_v2)

def section_row(title: str):
    _v2 = QWidget()
    _v2.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
    _v4 = QHBoxLayout(_v2)
    _v4.setContentsMargins(0, 0, 0, 0)
    _v4.setSpacing(8)
    _v3 = QLabel(title)
    _v3.setFixedWidth(64)
    _v3.setStyleSheet('font-weight:bold; padding-top:5px;')
    _v3.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    _v4.addWidget(_v3)
    _v1 = QWidget()
    _v1.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
    _v0 = FlowLayout(_v1, h_spacing=CONTROL_SPACING, v_spacing=6)
    _v4.addWidget(_v1, stretch=1)
    return (_v2, _v0)

def button_row(buttons, align_left=True):
    _v1 = QHBoxLayout()
    _v1.setContentsMargins(0, 0, 0, 0)
    _v1.setSpacing(CONTROL_SPACING)
    if not align_left:
        _v1.addStretch()
    for _v0 in buttons:
        keep_button_text_visible(_v0)
        _v1.addWidget(_v0)
    if align_left:
        _v1.addStretch()
    return _v1

def style_button(button, variant: str='secondary'):
    button.setProperty('variant', variant)
    if getattr(button, '_fs_width_guard', None) is not None:
        _sync_button_min_width(button)
    return button

def divider():
    from PySide6.QtWidgets import QFrame
    _v0 = QFrame()
    _v0.setObjectName('sectionDivider')
    _v0.setFrameShape(QFrame.Shape.HLine)
    _v0.setFixedHeight(1)
    return _v0

def compact_width(widget, max_width: int):
    widget.setMaximumWidth(max_width)
    return widget

class LabeledSlider(QWidget):
    valueChanged = Signal(int)

    def __init__(self, category: str, minimum: int, maximum: int, value: int, default: int, unit: str='%', width: int=110, parent=None, show_category: bool=True):
        super().__init__(parent)
        self._init_ui(category, minimum, maximum, value, default, unit, width, show_category)

    def _init_ui(self, category, minimum, maximum, value, default, unit, width, show_category=True):
        self._default = default
        self._unit = unit
        _v0 = QHBoxLayout(self)
        _v0.setContentsMargins(0, 0, 0, 0)
        _v0.setSpacing(4)
        if show_category:
            _v0.addWidget(QLabel(category))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(minimum, maximum)
        self.slider.setValue(value)
        self.slider.setFixedWidth(width)
        self.slider.setToolTip(f'{category}（{minimum}–{maximum}{unit}，双击恢复默认 {default}{unit}）')
        _v0.addWidget(self.slider)
        self.value_label = QLabel(f'{value}{unit}')
        self.value_label.setMinimumWidth(38)
        _v0.addWidget(self.value_label)
        self.slider.valueChanged.connect(self._on_changed)

    def _on_changed(self, value: int) -> None:
        self.value_label.setText(f'{value}{self._unit}')
        self.valueChanged.emit(value)

    def value(self) -> int:
        return self.slider.value()

    def setValue(self, value: int) -> None:
        self.slider.setValue(value)

    def mouseDoubleClickEvent(self, event):
        self.slider.setValue(self._default)
        super().mouseDoubleClickEvent(event)

class _ResetFilter(QWidget):

    def __init__(self, spin, default):
        super().__init__(spin)
        self._spin = spin
        self._default = default
        spin.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.MouseButtonDblClick:
            self._spin.setValue(self._default)
            return True
        return super().eventFilter(obj, event)

def enable_spin_reset(spin, default, unit: str=''):
    if unit:
        spin.setSuffix(f' {unit}')
    _v0 = spin.toolTip()
    spin.setToolTip((_v0 + '；' if _v0 else '') + f'双击恢复默认 {default}{unit}')
    spin._reset_filter = _ResetFilter(spin, default)
    return spin

class WrapLabel(QLabel):

    def __init__(self, text='', parent=None):
        super().__init__(text, parent)
        from PySide6.QtWidgets import QSizePolicy
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def _sync_height(self) -> None:
        _v1 = self.width()
        if _v1 > 0:
            self.setMinimumHeight(0)
            _v0 = self.heightForWidth(_v1)
            if _v0 > 0:
                self.setMinimumHeight(_v0)

    def setText(self, text):
        super().setText(text)
        self._sync_height()
        self.updateGeometry()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_height()

class AutoHideLabel(QLabel):

    def setText(self, text):
        super().setText(text)
        self.setVisible(bool(str(text or '').strip()))

def attach_log_copy_button(edit, on_copy=None):
    import qtawesome as qta
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QToolButton
    btn = QToolButton(edit)
    btn.setIcon(qta.icon('fa5s.copy'))
    btn.setToolTip('复制全部日志')
    btn.setAutoRaise(True)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)

    def _copy():
        if on_copy is not None:
            on_copy()
        else:
            copy_text(edit.toPlainText())
    btn.clicked.connect(_copy)

    class _Anchor(QObject):

        def eventFilter(self, obj, event):
            if event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
                btn.adjustSize()
                btn.move(max(0, edit.width() - btn.width() - 18), 4)
                btn.raise_()
            return False
    _v0 = _Anchor(edit)
    edit.installEventFilter(_v0)
    edit._log_copy_btn = btn
    edit._log_copy_anchor = _v0
    edit.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def _menu(pos):
        _v0 = edit.createStandardContextMenu()
        _v0.addSeparator()
        _v0.addAction('复制全部日志', _copy)
        _v0.exec(edit.mapToGlobal(pos))
    edit.customContextMenuRequested.connect(_menu)
    return btn

def ensure_table_headers_visible(table) -> None:
    _v3 = table.horizontalHeader().fontMetrics()
    for _v1 in range(table.columnCount()):
        _v2 = table.horizontalHeaderItem(_v1)
        if _v2 is None:
            continue
        _v0 = _v3.horizontalAdvance(_v2.text()) + 18
        if table.columnWidth(_v1) < _v0:
            table.setColumnWidth(_v1, _v0)

def attach_corner_tool_button(edit, icon_name, tooltip, slot):
    import qtawesome as qta
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QToolButton
    btn = QToolButton(edit)
    btn.setIcon(qta.icon(icon_name))
    btn.setToolTip(tooltip)
    btn.setAutoRaise(True)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.clicked.connect(lambda _checked=False, _slot=slot: _slot())

    class _Anchor(QObject):

        def eventFilter(self, obj, event):
            if event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
                btn.adjustSize()
                btn.move(max(0, edit.width() - btn.width() - 18), 4)
                btn.raise_()
            return False
    _v0 = _Anchor(edit)
    edit.installEventFilter(_v0)
    edit._corner_btn = btn
    edit._corner_anchor = _v0
    return btn

class LoadingOverlay(QFrame):

    def __init__(self, parent=None):
        super().__init__(parent)
        self._init_ui()

    def _init_ui(self):
        self._dots = 0
        self._text = ''
        self._dots_timer = QTimer(self)
        self._dots_timer.setInterval(350)
        self._dots_timer.timeout.connect(self._tick_dots)
        self.setStyleSheet('QFrame{background:rgba(40,40,40,0.35);}')
        _v2 = QVBoxLayout(self)
        _v2.addStretch()
        _v1 = QFrame()
        _v1.setStyleSheet('QFrame{background:rgba(255,255,255,0.95);border-radius:12px;}QLabel{color:#333333;background:transparent;}')
        _v0 = QVBoxLayout(_v1)
        _v0.setContentsMargins(28, 20, 28, 20)
        self.label = QLabel('加载中')
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.bar.setMinimumWidth(320)
        _v0.addWidget(self.label)
        _v0.addWidget(self.bar)
        _v3 = QHBoxLayout()
        _v3.addStretch()
        _v3.addWidget(_v1)
        _v3.addStretch()
        _v2.addLayout(_v3)
        _v2.addStretch()
        self.hide()

    @property
    def is_loading(self) -> bool:
        return self.isVisible()

    def cover(self) -> None:
        _v0 = self.parentWidget()
        if _v0 is not None:
            self.setGeometry(_v0.rect())
        if self.isVisible():
            self.raise_()

    def set_loading(self, on: bool, text: str='', done: int | None=None, total: int | None=None) -> None:
        if not on:
            self.hide()
            self._dots_timer.stop()
            return
        _v0 = text or '加载中'
        if _v0 != self._text:
            self._text = _v0
            self._dots = 0
            self.label.setText(self._text)
        elif not self.isVisible():
            self.label.setText(self._text)
        if total:
            if self.bar.minimum() != 0 or self.bar.maximum() != total:
                self.bar.setRange(0, total)
            self.bar.setValue(done or 0)
        elif self.bar.minimum() != 0 or self.bar.maximum() != 0:
            self.bar.setRange(0, 0)
        if not self.isVisible():
            self.cover()
            self.show()
            self.raise_()
        if not self._dots_timer.isActive():
            self._dots_timer.start()

    def _tick_dots(self) -> None:
        self._dots = (self._dots + 1) % 4
        self.label.setText(self._text + '…' * self._dots)
import re as _re
TERM_SPLIT_RE = _re.compile('[、，,;；/|]+')

def split_terms(text: str) -> list[str]:
    _v0: list[str] = []
    _v1: set[str] = set()
    for _v3 in TERM_SPLIT_RE.split(str(text or '')):
        _v2 = _v3.strip()
        if _v2 and _v2.lower() not in _v1:
            _v1.add(_v2.lower())
            _v0.append(_v2)
    return _v0

def toggle_term(text: str, term: str, on: bool, sep: str='、') -> str:
    _v1 = [_v0 for _v0 in split_terms(text) if _v0.lower() != str(term).strip().lower()]
    if on and str(term).strip():
        _v1.append(str(term).strip())
    return sep.join(_v1)

def attach_term_dropdown(edit: QLineEdit, load_terms, *, on_changed=None, sep: str='、', tooltip: str='从词典中选择（可多选，每次展开时实时读取词典）'):
    menu = QMenu(edit)

    def _rebuild() -> None:
        menu.clear()
        try:
            _v5 = [str(_v3).strip() for _v3 in load_terms() or [] if str(_v3).strip()]
        except Exception:
            _log.warning('加载下拉词典失败', exc_info=True)
            _v5 = []
        _v2 = {_v3.lower() for _v3 in split_terms(edit.text())}
        if not _v5:
            _v0 = menu.addAction('（词典为空）')
            _v0.setEnabled(False)
            return
        for _v4 in _v5:
            _v0 = menu.addAction(_v4)
            _v0.setCheckable(True)
            _v0.setChecked(_v4.lower() in _v2)
            _v0.toggled.connect(lambda on, t=_v4: _apply(t, on))
        menu.addSeparator()
        _v1 = menu.addAction('清空已选')
        _v1.triggered.connect(lambda *_: _set_text(''))

    def _set_text(new_text: str) -> None:
        edit.setText(new_text)
        if on_changed is not None:
            on_changed(new_text)

    def _apply(term: str, on: bool) -> None:
        _set_text(toggle_term(edit.text(), term, on, sep=sep))
    menu.aboutToShow.connect(_rebuild)
    try:
        _v1 = qta.icon('fa5s.caret-down')
    except Exception:
        _v1 = None
    _v0 = edit.addAction(_v1, QLineEdit.ActionPosition.TrailingPosition) if _v1 is not None else edit.addAction(QLineEdit.ActionPosition.TrailingPosition)
    _v0.setToolTip(tooltip)
    _v0.triggered.connect(lambda *_: menu.exec(edit.mapToGlobal(edit.rect().bottomLeft())))
    edit._term_dropdown_menu = menu
    edit._term_dropdown_action = _v0
    return menu
