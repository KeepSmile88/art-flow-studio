#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
from PySide6.QtCore import QEvent, QObject, Qt, QTimer
ZOOM_MIN = 0.6
ZOOM_MAX = 1.8
ZOOM_STEP = 0.1

def clamp_zoom(zoom: float) -> float:
    return max(ZOOM_MIN, min(ZOOM_MAX, round(float(zoom), 3)))

def wheel_steps(angle_delta_y: int) -> int:
    if angle_delta_y == 0:
        return 0
    _v0 = int(angle_delta_y / 120)
    if _v0 == 0:
        _v0 = 1 if angle_delta_y > 0 else -1
    return _v0

def zoom_after(zoom: float, steps: int) -> float:
    return clamp_zoom(zoom + steps * ZOOM_STEP)

class CtrlWheelZoom(QObject):

    def __init__(self, on_zoom, parent=None):
        super().__init__(parent)
        self._on_zoom = on_zoom

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Wheel:
            _v0 = event.modifiers()
            if _v0 & Qt.KeyboardModifier.ControlModifier:
                _v1 = wheel_steps(event.angleDelta().y())
                if _v1:
                    self._on_zoom(_v1)
                event.accept()
                return True
        return False

class ZoomPersister(QObject):

    def __init__(self, config, key: str, parent=None):
        super().__init__(parent)
        self._config = config
        self._key = key
        self._pending: float | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._flush)

    def schedule(self, zoom: float) -> None:
        self._pending = clamp_zoom(zoom)
        self._timer.start(500)

    def _flush(self) -> None:
        if self._pending is not None:
            self._config.set(self._key, self._pending)
            self._pending = None

    def flush_now(self) -> None:
        self._timer.stop()
        self._flush()
