#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
from PySide6.QtCore import QEvent, QObject, QPropertyAnimation, QRect, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QWidget
STRIP = 6
SNAP_DIST = 16

def clamp_to_screen(rect: QRect) -> QRect:
    _v7 = QGuiApplication.screens()
    _v6 = None
    _v2 = 0
    for _v3 in _v7:
        _v5 = rect.intersected(_v3.availableGeometry())
        _v0 = _v5.width() * _v5.height() if not _v5.isEmpty() else 0
        if _v0 > _v2:
            _v2, _v6 = (_v0, _v3)
    if _v6 is None:
        _v6 = QGuiApplication.screenAt(rect.center()) or QGuiApplication.primaryScreen()
    _v1 = _v6.availableGeometry()
    _v8 = min(rect.width(), _v1.width())
    _v4 = min(rect.height(), _v1.height())
    _v9 = max(_v1.left(), min(rect.x(), _v1.right() - _v8 + 1))
    _v10 = max(_v1.top(), min(rect.y(), _v1.bottom() - _v4 + 1))
    return QRect(_v9, _v10, _v8, _v4)

def detect_docked_edge(geo: QRect, avail: QRect, screens=None) -> str | None:
    others = [_v0 for _v0 in screens or [] if _v0 != avail]

    def _seam(side: str) -> bool:
        for _v1 in others:
            _v2 = geo.top() <= _v1.bottom() and geo.bottom() >= _v1.top()
            _v0 = geo.left() <= _v1.right() and geo.right() >= _v1.left()
            if side == 'left' and _v2 and (_v1.right() <= avail.left()):
                return True
            if side == 'right' and _v2 and (_v1.left() >= avail.right()):
                return True
            if side == 'top' and _v0 and (_v1.bottom() <= avail.top()):
                return True
        return False
    if geo.left() <= avail.left() + SNAP_DIST and (not _seam('left')):
        return 'left'
    if geo.right() >= avail.right() - SNAP_DIST and (not _seam('right')):
        return 'right'
    if geo.top() <= avail.top() + SNAP_DIST and (not _seam('top')):
        return 'top'
    return None

def screen_for_rect(rect: QRect):
    _v4, _v1 = (None, 0)
    for _v2 in QGuiApplication.screens():
        _v3 = rect.intersected(_v2.availableGeometry())
        _v0 = _v3.width() * _v3.height() if not _v3.isEmpty() else 0
        if _v0 > _v1:
            _v1, _v4 = (_v0, _v2)
    return _v4 or QGuiApplication.screenAt(rect.center()) or QGuiApplication.primaryScreen()

class EdgeHide(QObject):

    def __init__(self, window: QWidget, enabled: bool=True):
        super().__init__(window)
        self.window = window
        self.enabled = enabled
        self.docked_edge: str | None = None
        self._expanded_geo: QRect | None = None
        self._strip_active = False
        self._anim_target: QRect | None = None
        self._anim_to_strip = False
        self._anim = QPropertyAnimation(window, b'geometry', self)
        self._anim.setDuration(220)
        self._anim.finished.connect(self._on_anim_finished)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._maybe_hide)
        self._suppress_show_expand = 0
        window.installEventFilter(self)
        window._edge_hide = self
        _v0 = QGuiApplication.instance()
        if _v0 is not None:
            _v0.screenAdded.connect(self._on_screen_added)
            _v0.screenRemoved.connect(self._on_screens_changed)
            for _v1 in _v0.screens():
                self._bind_screen(_v1)

    def _bind_screen(self, screen) -> None:
        try:
            screen.availableGeometryChanged.connect(self._on_screens_changed, Qt.ConnectionType.UniqueConnection)
        except (RuntimeError, TypeError):
            pass

    def _on_screen_added(self, screen) -> None:
        self._bind_screen(screen)
        self._on_screens_changed()

    def _on_screens_changed(self, *_args) -> None:
        _v0 = QGuiApplication.screens()
        if self.is_strip():
            probe = self._expanded_geo or self.window.geometry()
            if _v0 and (not any((s.availableGeometry().intersects(probe) for s in _v0))):
                self.expand()
            return
        if self.window.isMaximized() or self.window.isMinimized():
            return
        geo = self.window.geometry()
        if _v0 and (not any((s.availableGeometry().intersects(geo) for s in _v0))):
            self.window.setGeometry(clamp_to_screen(geo))
            self.docked_edge = None
            return
        if self.window.isVisible():
            self.check_snap()

    def set_reduce_motion(self, reduce: bool) -> None:
        self._anim.setDuration(0 if reduce else 220)

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        if not self.enabled:
            self._hide_timer.stop()
            if self.is_strip():
                self.expand()
            self.docked_edge = None

    def is_expanding(self) -> bool:
        return self._anim.state() == QPropertyAnimation.State.Running and (not self._anim_to_strip) and (self._anim_target is not None)

    def is_strip(self) -> bool:
        return self._strip_active

    def _set_strip_active(self, active: bool) -> None:
        self._strip_active = active
        self.window._edge_strip_active = active

    def check_snap(self) -> str | None:
        if not self.enabled or self.is_strip():
            return self.docked_edge
        _v0 = self.window.geometry()
        _v2 = screen_for_rect(_v0)
        self.docked_edge = detect_docked_edge(_v0, _v2.availableGeometry(), screens=[_v1.availableGeometry() for _v1 in QGuiApplication.screens()])
        return self.docked_edge

    def _menu_open(self) -> bool:
        from PySide6.QtWidgets import QApplication
        return QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None

    def _maybe_hide(self) -> None:
        if self.window.isMinimized() or self.window.isMaximized() or (not self.window.isVisible()):
            return
        if not self.enabled or self._menu_open():
            return
        self.check_snap()
        if not self.docked_edge:
            return
        if self.window.underMouse():
            return
        self.hide_to_strip()

    def hide_to_strip(self) -> bool:
        if not self.enabled or not self.docked_edge or self.is_strip():
            return False
        _v5 = self.window.geometry()
        if self._anim.state() == QPropertyAnimation.State.Running and (not self._anim_to_strip) and (self._anim_target is not None):
            _v5 = QRect(self._anim_target)
        self._expanded_geo = QRect(_v5)
        _v8 = screen_for_rect(_v5)
        _v0 = _v8.availableGeometry()
        _v4 = self.window.frameGeometry()
        _v2, _v3 = (_v5.x() - _v4.x(), _v5.y() - _v4.y())
        if self.docked_edge == 'left':
            _v9 = QRect(_v0.left() - _v4.width() + STRIP + _v2, _v5.y(), _v5.width(), _v5.height())
        elif self.docked_edge == 'right':
            _v9 = QRect(_v0.right() - STRIP + 1 + _v2, _v5.y(), _v5.width(), _v5.height())
        else:
            _v9 = QRect(_v5.x(), _v0.top() - _v4.height() + STRIP + _v3, _v5.width(), _v5.height())
        for _v1 in QGuiApplication.screens():
            _v7 = _v1.availableGeometry()
            if _v7 == _v0:
                continue
            _v6 = _v9.intersected(_v7)
            if not _v6.isEmpty() and _v6.width() > STRIP and (_v6.height() > STRIP):
                self.docked_edge = None
                return False
        self._set_strip_active(True)
        self._slide(_v9, to_strip=True)
        return True

    def expand(self) -> bool:
        if self._expanded_geo is None and (not self._strip_active):
            return False
        if self._expanded_geo is not None:
            _v0 = clamp_to_screen(self._expanded_geo)
        else:
            _v0 = clamp_to_screen(self.window.geometry())
        self._expanded_geo = None
        self._set_strip_active(False)
        self._slide(_v0)
        return True

    def _on_anim_finished(self) -> None:
        self._anim_target = None
        self._anim_to_strip = False

    def _slide(self, target: QRect, to_strip: bool=False) -> None:
        self._anim.stop()
        self._anim_target = QRect(target)
        self._anim_to_strip = to_strip
        if self._anim.duration() == 0:
            self.window.setGeometry(target)
            self._on_anim_finished()
            return
        self._anim.setStartValue(self.window.geometry())
        self._anim.setEndValue(target)
        self._anim.start()

    def restore_from_hidden(self) -> bool:
        self._hide_timer.stop()
        if self._suppress_show_expand:
            return False
        if self.is_strip() or self._anim_to_strip:
            return self.expand()
        return False

    def eventFilter(self, obj, event):
        if obj is getattr(self, 'window', None):
            if event.type() == QEvent.Type.Show:
                self.restore_from_hidden()
            if not self.enabled:
                return super().eventFilter(obj, event)
            if event.type() == QEvent.Type.Enter:
                self._hide_timer.stop()
                if self.is_strip() or self._anim_to_strip:
                    self.expand()
            elif event.type() == QEvent.Type.Leave:
                if not self.is_strip():
                    self.check_snap()
                    self._hide_timer.start(600)
            elif event.type() == QEvent.Type.Move:
                if not self.is_strip():
                    self.check_snap()
        return super().eventFilter(obj, event)

def set_always_on_top(window: QWidget, on: bool) -> None:
    _v4 = window.isVisible()
    _v3 = window.isMaximized()
    _v1 = window.geometry()
    _v0 = getattr(window, '_edge_hide', None)
    _v2 = bool(getattr(window, '_edge_strip_active', False))
    window.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, bool(on))
    if _v4:
        if _v3:
            window.showMaximized()
        elif _v2 and _v0 is not None:
            _v0._suppress_show_expand += 1
            try:
                window.show()
            finally:
                _v0._suppress_show_expand -= 1
            if window.geometry() != _v1:
                window.setGeometry(_v1)
        else:
            window.show()
            if window.geometry() != _v1:
                window.setGeometry(_v1)
