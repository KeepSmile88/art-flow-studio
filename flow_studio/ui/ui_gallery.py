#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import logging
import shutil
import threading
import time
from collections import deque
from datetime import date
from pathlib import Path
import qtawesome as qta
from PySide6.QtCore import Property, QDate, QFile, QPoint, QPropertyAnimation, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygon, QRegion, QTransform
from PySide6.QtWidgets import QAbstractSlider, QAbstractSpinBox, QCheckBox, QComboBox, QDateEdit, QDialog, QFileDialog, QGraphicsPixmapItem, QGraphicsScene, QGraphicsView, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget
from flow_studio.services import output_gallery as og
from flow_studio.ui.ui_widgets import LabeledComboBox, LabeledSlider, LoadingOverlay, button_row, copy_text, safe_emit, style_button
from flow_studio.ui.ui_zoom import CtrlWheelZoom, clamp_zoom, wheel_steps, zoom_after
_THUMB_BASE = (160, 100)
_log = logging.getLogger('flow_studio.ui_gallery')
_THUMB_DECODE = (288, 180)
_RENDER_SYNC_MAX = 240
_RENDER_BUDGET_SEC = 0.01
_THUMB_WORKERS = 4
_THUMB_INFLIGHT = 24
_ICON_CACHE_MAX = 800

class FloatingNavButton(QPushButton):
    WIDTH, HEIGHT = (46, 96)
    _ALPHA_IDLE, _ALPHA_HOVER, _ALPHA_DISABLED = (95, 185, 32)

    def __init__(self, direction: int, parent=None):
        super().__init__(parent)
        self.direction = -1 if direction < 0 else 1
        self._alpha = float(self._ALPHA_IDLE)
        self._hover = False
        self.setFixedSize(self.WIDTH, self.HEIGHT)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMask(QRegion(QPolygon(self._shape_path().toFillPolygon().toPolygon())))
        self._anim = QPropertyAnimation(self, b'bg_alpha', self)
        self._anim.setDuration(140)

    def _get_alpha(self) -> float:
        return self._alpha

    def _set_alpha(self, value: float) -> None:
        self._alpha = float(value)
        self.update()
    bg_alpha = Property(float, _get_alpha, _set_alpha)

    def _animate_alpha(self, target: float) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._alpha)
        self._anim.setEndValue(float(target))
        self._anim.start()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setMask(QRegion(QPolygon(self._shape_path().toFillPolygon().toPolygon())))

    def enterEvent(self, event):
        self._hover = True
        if self.isEnabled():
            self._animate_alpha(self._ALPHA_HOVER)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        if self.isEnabled():
            self._animate_alpha(self._ALPHA_IDLE)
        super().leaveEvent(event)

    def setEnabled(self, enabled):
        super().setEnabled(enabled)
        self.setCursor(Qt.CursorShape.PointingHandCursor if enabled else Qt.CursorShape.ArrowCursor)
        self._animate_alpha((self._ALPHA_HOVER if self._hover else self._ALPHA_IDLE) if enabled else self._ALPHA_DISABLED)

    def _shape_path(self) -> QPainterPath:
        _v2, _v0 = (float(self.width()), float(self.height()))
        _v1 = QPainterPath()
        if self.direction < 0:
            _v1.moveTo(0, 0)
            _v1.arcTo(QRectF(-_v2, 0, 2 * _v2, _v0), 90, -180)
            _v1.lineTo(0, 0)
        else:
            _v1.moveTo(_v2, 0)
            _v1.arcTo(QRectF(0, 0, 2 * _v2, _v0), 90, 180)
            _v1.lineTo(_v2, 0)
        _v1.closeSubpath()
        return _v1

    def paintEvent(self, event):
        _v6 = QPainter(self)
        _v6.setRenderHint(QPainter.RenderHint.Antialiasing)
        _v0 = int(self._alpha)
        if self.isDown() and self.isEnabled():
            _v0 = min(_v0 + 45, 235)
        _v6.setPen(Qt.PenStyle.NoPen)
        _v6.setBrush(QColor(18, 20, 26, _v0))
        _v6.drawPath(self._shape_path())
        _v10, _v4 = (self.width(), self.height())
        _v3 = _v10 * 0.42 if self.direction < 0 else _v10 * 0.58
        _v8 = min(11, max(_v10 // 4, 4))
        _v5 = min(17, max(_v4 // 2 - 6, 6))
        _v9 = _v3 + self.direction * _v8
        _v1 = _v3 - self.direction * _v8
        _v7 = QPen(QColor(255, 255, 255, 235 if self.isEnabled() else 90), 5)
        _v7.setCapStyle(Qt.PenCapStyle.RoundCap)
        _v7.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        _v6.setPen(_v7)
        _v6.setBrush(Qt.BrushStyle.NoBrush)
        _v2 = QPainterPath()
        _v2.moveTo(_v1, _v4 / 2 - _v5)
        _v2.lineTo(_v9, _v4 / 2)
        _v2.lineTo(_v1, _v4 / 2 + _v5)
        _v6.drawPath(_v2)

class PanZoomView(QGraphicsView):
    zoom_changed = Signal(float)
    nav_prev = Signal()
    nav_next = Signal()
    ZOOM_MIN, ZOOM_MAX = (0.05, 4.0)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self._item: QGraphicsPixmapItem | None = None
        self._logical_size: QSize | None = None
        self._fit_mode = True
        self._mid_pan: tuple[QPoint, int, int] | None = None
        self._mid_zoom: tuple[QPoint, int] | None = None
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setToolTip('左键拖拽平移 · Ctrl+滚轮以光标为中心缩放 · 双击适应窗口/100% · ←/→ 或左右浮动按钮切换')
        self.prev_float_btn = FloatingNavButton(-1, self.viewport())
        self.prev_float_btn.setObjectName('large_prev_float')
        self.prev_float_btn.setToolTip('上一张（←）')
        self.prev_float_btn.clicked.connect(self.nav_prev)
        self.next_float_btn = FloatingNavButton(1, self.viewport())
        self.next_float_btn.setObjectName('large_next_float')
        self.next_float_btn.setToolTip('下一张（→）')
        self.next_float_btn.clicked.connect(self.nav_next)
        self._place_nav_buttons()

    @property
    def zoom(self) -> float:
        return self.transform().m11()

    @property
    def fit_mode(self) -> bool:
        return self._fit_mode

    @property
    def logical_size(self) -> QSize | None:
        return self._logical_size

    def _place_nav_buttons(self) -> None:
        _v2 = self.viewport().rect()
        _v1 = min(FloatingNavButton.HEIGHT, max(_v2.height() - 8, 40))
        for _v0 in (self.prev_float_btn, self.next_float_btn):
            if _v0.height() != _v1:
                _v0.setFixedHeight(_v1)
                _v0.setMask(QRegion(QPolygon(_v0._shape_path().toFillPolygon().toPolygon())))
        _v3 = max((_v2.height() - _v1) // 2, 0)
        self.prev_float_btn.move(0, _v3)
        self.next_float_btn.move(max(_v2.width() - FloatingNavButton.WIDTH, 0), _v3)
        self.prev_float_btn.raise_()
        self.next_float_btn.raise_()

    def set_nav_state(self, can_prev: bool, can_next: bool, prev_tip: str='上一张（←）', next_tip: str='下一张（→）') -> None:
        self.prev_float_btn.setEnabled(can_prev)
        self.prev_float_btn.setToolTip(prev_tip)
        self.next_float_btn.setEnabled(can_next)
        self.next_float_btn.setToolTip(next_tip)
        self._place_nav_buttons()

    def set_pixmap(self, pix: QPixmap, preserve_mode: bool=False) -> None:
        _v1 = self._fit_mode
        _v2 = self.zoom
        _v0 = self._item is not None
        self._scene.clear()
        self._item = self._scene.addPixmap(pix)
        self._item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self._logical_size = pix.size()
        self._scene.setSceneRect(self._item.boundingRect())
        if preserve_mode and _v0 and (not _v1):
            self._apply_fixed_zoom(_v2)
            QTimer.singleShot(0, self, lambda z=_v2: self._apply_fixed_zoom(z) if not self._fit_mode else None)
        else:
            self.fit()
            QTimer.singleShot(0, self, self.fit)
        self._place_nav_buttons()

    def _apply_fixed_zoom(self, zoom: float) -> None:
        if self._item is None:
            return
        self.resetTransform()
        _v0 = min(max(float(zoom), self.ZOOM_MIN), self.ZOOM_MAX)
        self.scale(_v0, _v0)
        self.centerOn(self._item)
        self._fit_mode = False
        self.zoom_changed.emit(self.zoom)

    def replace_pixmap_inplace(self, pix: QPixmap, *, keep_logical_size: bool=True) -> bool:
        if self._item is None or pix.isNull():
            return False
        _v0 = self._logical_size or self._item.pixmap().size()
        if not _v0.isValid() or _v0.width() <= 0 or _v0.height() <= 0:
            return False
        if keep_logical_size:
            if pix.size() == _v0:
                self._item.setTransform(QTransform())
            else:
                _v9 = float(_v0.width()) / float(max(1, pix.width()))
                _v10 = float(_v0.height()) / float(max(1, pix.height()))
                self._item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
                self._item.setTransform(QTransform.fromScale(_v9, _v10))
            self._item.setPixmap(pix)
            return True
        _v12 = self._fit_mode
        _v8 = self.zoom
        _v7 = float(max(1, _v0.width()))
        _v6 = float(max(1, _v0.height()))
        _v11 = self.mapToScene(self.viewport().rect().center())
        _v4 = _v11.x() / _v7
        _v5 = _v11.y() / _v6
        self._item.setTransform(QTransform())
        self._item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self._item.setPixmap(pix)
        self._logical_size = pix.size()
        self._scene.setSceneRect(self._item.boundingRect())
        if _v12:
            self.fit()
        else:
            _v2 = float(max(1, pix.width()))
            _v1 = float(max(1, pix.height()))
            _v3 = min(max(_v8 * (_v7 / _v2), self.ZOOM_MIN), self.ZOOM_MAX)
            self.resetTransform()
            self.scale(_v3, _v3)
            self.centerOn(_v4 * _v2, _v5 * _v1)
            self._fit_mode = False
            self.zoom_changed.emit(self.zoom)
        return True

    def clear_image(self) -> None:
        self._scene.clear()
        self._item = None
        self._logical_size = None

    def fit(self) -> None:
        if self._item is None:
            return
        self._fit_mode = True
        self.fitInView(self._item, Qt.AspectRatioMode.KeepAspectRatio)
        self.zoom_changed.emit(self.zoom)

    def actual_size(self, anchor: QPoint | None=None) -> None:
        self.set_zoom(1.0, anchor)

    def set_zoom(self, zoom: float, anchor: QPoint | None=None) -> None:
        if self._item is None:
            return
        _v0 = min(max(float(zoom), self.ZOOM_MIN), self.ZOOM_MAX)
        if anchor is None:
            anchor = self.viewport().rect().center()
        self.zoom_at(anchor, _v0 / max(self.zoom, 1e-06))

    def zoom_at(self, anchor: QPoint, factor: float) -> None:
        if self._item is None or factor <= 0:
            return
        _v4 = min(max(self.zoom * factor, self.ZOOM_MIN), self.ZOOM_MAX)
        _v2 = _v4 / max(self.zoom, 1e-06)
        if abs(_v2 - 1.0) < 1e-09:
            return
        _v3 = self.mapToScene(anchor)
        self.scale(_v2, _v2)
        _v1 = self.mapFromScene(_v3)
        _v0, _v5 = (self.horizontalScrollBar(), self.verticalScrollBar())
        _v0.setValue(_v0.value() + _v1.x() - anchor.x())
        _v5.setValue(_v5.value() + _v1.y() - anchor.y())
        self._fit_mode = False
        self.zoom_changed.emit(self.zoom)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_nav_buttons()
        if self._fit_mode:
            self.fit()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            _v0 = wheel_steps(event.angleDelta().y())
            if _v0:
                self.zoom_at(event.position().toPoint(), 1.15 ** _v0)
            event.accept()
            return
        super().wheelEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton:
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self._mid_zoom = (event.position().toPoint(), event.position().toPoint().y())
            else:
                self._mid_pan = (event.position().toPoint(), self.horizontalScrollBar().value(), self.verticalScrollBar().value())
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        _v3 = event.position().toPoint()
        if self._mid_pan is not None:
            _v4, _v1, _v5 = self._mid_pan
            self.horizontalScrollBar().setValue(_v1 - (_v3.x() - _v4.x()))
            self.verticalScrollBar().setValue(_v5 - (_v3.y() - _v4.y()))
            event.accept()
            return
        if self._mid_zoom is not None:
            _v0, _v2 = self._mid_zoom
            self.zoom_at(_v0, 1.01 ** (_v2 - _v3.y()))
            self._mid_zoom = (_v0, _v3.y())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton:
            self._mid_pan = self._mid_zoom = None
            self.unsetCursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._item is not None:
            if self._fit_mode:
                self.actual_size(event.position().toPoint())
            else:
                self.fit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        _v0 = event.key()
        if _v0 in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom_at(self.viewport().rect().center(), 1.2)
        elif _v0 == Qt.Key.Key_Minus:
            self.zoom_at(self.viewport().rect().center(), 1 / 1.2)
        elif _v0 == Qt.Key.Key_0:
            self.fit()
        elif _v0 == Qt.Key.Key_1:
            self.actual_size()
        elif _v0 == Qt.Key.Key_Left:
            self.nav_prev.emit()
        elif _v0 == Qt.Key.Key_Right:
            self.nav_next.emit()
        else:
            super().keyPressEvent(event)
            return
        event.accept()

def rename_candidates(directory: str) -> list[str]:
    try:
        return sorted((str(p) for p in Path(directory).iterdir() if p.is_file() and p.suffix.lower() in og.IMAGE_EXTS))
    except OSError as _v0:
        _log.debug('重命名候选列目录失败 %s：%s', directory, _v0)
        return []

def gallery_roots(ctx) -> list[str]:
    if ctx is None:
        return []
    _v0 = ctx.config
    _v4 = [str(_v0.get('general.output_dir', '') or '') or str(ctx.dirs.data_dir / 'output')]
    from flow_studio.platforms import registered_platforms
    for _v3 in [_v2.id for _v2 in registered_platforms()]:
        _v1 = str(_v0.get(f'platforms.{_v3}.output_dir', '') or '')
        if _v1 and _v1 not in _v4:
            _v4.append(_v1)
    return _v4

class _GroupHeaderLabel(QLabel):
    double_clicked = Signal()

    def __init__(self, text: str='', parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip('双击标题收起或展开本组图片')

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

class GalleryWindow(QDialog):
    _scan_done = Signal(object)
    _thumb_done = Signal(object)

    def __init__(self, ctx=None, parent=None, on_upload_drive=None, on_set_reference=None, on_stats=None, on_local_upscale=None, on_color_studio=None, on_image_qa=None):
        super().__init__(parent)
        self.ctx = ctx
        self.on_upload_drive = on_upload_drive
        self.on_set_reference = on_set_reference
        self.on_stats = on_stats
        self.on_local_upscale = on_local_upscale
        self.on_color_studio = on_color_studio
        self.on_image_qa = on_image_qa
        self._init_ui()

    def _init_ui(self):
        _v1 = self.ctx
        self.images: list[og.GalleryImage] = []
        self.filtered: list[og.GalleryImage] = []
        self._roots_override: list[str] | None = None
        self._zoom = clamp_zoom(float(_v1.config.get('gallery.zoom', 1.0)) if _v1 else 1.0)
        self._large_index, self._large_zoom = (0, 1.0)
        self._pinned = bool(_v1.config.get('gallery.always_on_top', None) if _v1 is not None else False)
        if _v1 is not None and _v1.config.get('gallery.always_on_top', None) is None:
            self._pinned = bool(_v1.config.get('general.mini_always_on_top', False))
        self.checked: set[str] = set()
        self._rename_record: list = []
        self._stats_base = ''
        self._icon_cache: dict[str, QIcon] = {}
        self._icon_cache_sig: dict[str, tuple] = {}
        self._thumb_failed: dict[str, tuple] = {}
        self._thumb_queue: deque[str] = deque()
        self._thumb_queued: set[str] = set()
        self._thumb_inflight: set[str] = set()
        self._thumb_pool = None
        self._items_by_path: dict[str, list[QListWidgetItem]] = {}
        self._group_lists: list[tuple[QListWidget, int]] = []
        self._group_headers: list[_GroupHeaderLabel] = []
        self._collapsed_groups: set[str] = set()
        self._scan_gen = 0
        self._scanning = False
        self._scanned = False
        self._render_pending: deque = deque()
        self._render_current = None
        self._render_done_n = 0
        self._render_total_n = 0
        self._updating_checks = False
        self._large_pix_path = ''
        self._large_pix = QPixmap()
        self._render_timer = QTimer(self)
        self._render_timer.setInterval(0)
        self._render_timer.timeout.connect(self._render_tick)
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(150)
        self._resize_timer.timeout.connect(self._relayout_group_heights)
        self._zoom_ratio = 0.0
        self._zoom_restore_timer = QTimer(self)
        self._zoom_restore_timer.setSingleShot(True)
        self._zoom_restore_timer.setInterval(60)
        self._zoom_restore_timer.timeout.connect(self._restore_zoom_scroll)
        self.setWindowTitle('产出图库（全局输出目录）')
        self.setWindowFlags(Qt.WindowType.Window)
        self.resize(980, 760)
        _v2 = QVBoxLayout(self)
        _v2.addWidget(self._toolbar())
        _v2.addLayout(self._filter_row())
        _v3 = QHBoxLayout()
        _v3.setContentsMargins(0, 0, 0, 0)
        self.stats_label = QLabel('尚未扫描')
        self.stats_right_label = QLabel('')
        _v3.addWidget(self.stats_label)
        _v3.addStretch()
        _v3.addWidget(self.stats_right_label)
        _v2.addLayout(_v3)
        self.view_stack = QStackedWidget()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.groups_host = QWidget()
        self.groups_layout = QVBoxLayout(self.groups_host)
        self.groups_layout.setContentsMargins(4, 4, 4, 4)
        self.scroll.setWidget(self.groups_host)
        self.view_stack.addWidget(self.scroll)
        self.view_stack.addWidget(self._large_host())
        _v2.addWidget(self.view_stack, stretch=1)
        self._build_loading_overlay()
        self._wheel = CtrlWheelZoom(self._on_wheel, self)
        self.scroll.viewport().installEventFilter(self._wheel)
        self._scan_done.connect(self._on_scan_done)
        self._thumb_done.connect(self._on_thumb_done)
        if self.ctx is not None:
            from flow_studio.ui.edge_hide import EdgeHide, set_always_on_top
            _v0 = self.ctx.config
            self.edge_hide = EdgeHide(self, enabled=bool(_v0.get('general.mini_edge_hide', True)))
            set_always_on_top(self, self._pinned)

    def set_pinned(self, on: bool) -> None:
        from flow_studio.ui.edge_hide import set_always_on_top
        on = bool(on)
        _v0 = self.geometry()
        _v1 = _v0.isValid() and (not self.isMaximized()) and (not getattr(self, '_edge_strip_active', False))
        _v2 = self.scroll.verticalScrollBar().value() if hasattr(self, 'scroll') else 0
        self._pinned = on
        set_always_on_top(self, on)
        if _v1:
            self.setGeometry(_v0)
        if hasattr(self, 'scroll'):
            self.scroll.verticalScrollBar().setValue(_v2)
        if hasattr(self, 'pin_btn') and self.pin_btn.isChecked() != on:
            self.pin_btn.blockSignals(True)
            self.pin_btn.setChecked(on)
            self.pin_btn.blockSignals(False)
        if self.ctx is not None:
            self.ctx.config.set('gallery.always_on_top', on)

    @property
    def pinned(self) -> bool:
        return bool(getattr(self, '_pinned', False))

    def _build_loading_overlay(self) -> None:
        self.loading_overlay = LoadingOverlay(self.view_stack)
        self.loading_label = self.loading_overlay.label
        self.loading_bar = self.loading_overlay.bar

    def _set_loading(self, on: bool, text: str='', done: int | None=None, total: int | None=None) -> None:
        self.loading_overlay.set_loading(on, text, done, total)

    @property
    def is_loading(self) -> bool:
        return self.loading_overlay.isVisible()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'loading_overlay'):
            self.loading_overlay.cover()
            self._resize_timer.start()
        self._update_root_label()

    def closeEvent(self, event):
        self._render_timer.stop()
        self._set_loading(False)
        self._thumb_queue.clear()
        self._thumb_queued.clear()
        super().closeEvent(event)

    def _toolbar(self):
        self.refresh_btn = style_button(QPushButton('刷新扫描'), 'primary')
        self.refresh_btn.clicked.connect(lambda: self.refresh())
        _v2 = style_button(QPushButton('选择目录…'))
        _v2.clicked.connect(self._pick_root)
        self.grid_btn = style_button(QPushButton('网格缩略图'))
        self.grid_btn.clicked.connect(lambda: self._set_view(0))
        self.large_btn = style_button(QPushButton('单张大图'))
        self.large_btn.clicked.connect(lambda: self._set_view(1))
        self.group_combo = LabeledComboBox([('按文件夹', 'folder'), ('按日期段', 'bucket'), ('按天', 'day')], category='分组')
        self.group_combo.changed.connect(lambda *_: self._render())
        self.group_combo.combo.setFixedWidth(self.group_combo.combo.width() + 14)
        self.zoom_slider = LabeledSlider('缩放', 60, 180, round(self._zoom * 100), 100, unit='%')
        self.zoom_slider.setToolTip('缩略图缩放（双击恢复 100%，也可 Ctrl+滚轮）')
        self.zoom_slider.valueChanged.connect(lambda v: self.set_zoom(v / 100.0, from_slider=True))
        self.export_btn = style_button(QPushButton('导出清单 CSV'))
        self.export_btn.clicked.connect(self._export_csv)
        self.check_all_btn = style_button(QPushButton('全选'))
        self.check_all_btn.clicked.connect(lambda: self._set_checked([im.path for im in self.filtered], True))
        self.clear_check_btn = style_button(QPushButton('清空勾选'))
        self.clear_check_btn.clicked.connect(lambda: self._set_checked(list(self.checked), False))
        self.upload_btn = style_button(QPushButton('上传勾选到 Drive'), 'primary')
        self.upload_btn.clicked.connect(lambda: self.upload_to_drive(self._targets()))
        self.pin_btn = style_button(QPushButton(qta.icon('fa5s.thumbtack'), '置顶'))
        self.pin_btn.setCheckable(True)
        self.pin_btn.setChecked(self._pinned)
        self.pin_btn.setToolTip('产出图库窗口置顶（始终显示在前面，状态持久化；切换不丢位置/内容/勾选/滚动）')
        self.pin_btn.toggled.connect(self.set_pinned)
        self.color_studio_btn = style_button(QPushButton('🎨 调色工作台'))
        self.color_studio_btn.setToolTip('打开专业批量调色工作台：已勾选图片将直接送入灯箱；未勾选时送入当前大图或当前筛选结果')
        self.color_studio_btn.clicked.connect(lambda *_: self._open_color_studio_from_toolbar())
        self.stats_btn = style_button(QPushButton('产出统计'))
        self.stats_btn.clicked.connect(lambda: self.on_stats() if self.on_stats else None)
        self.pick_btn = _v2
        self._root_text = ''
        self.root_label = QLabel('')
        self.root_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.exclude_label = QLabel('')
        _v3 = QHBoxLayout()
        _v3.setContentsMargins(0, 0, 0, 0)
        _v3.setSpacing(6)
        _v3.addWidget(self.root_label, stretch=1)
        _v3.addWidget(self.exclude_label)
        for _v5 in (self.refresh_btn, _v2, self.group_combo, self.zoom_slider, self.pin_btn):
            _v3.addWidget(_v5)
        _v4 = QHBoxLayout()
        _v4.setContentsMargins(0, 0, 0, 0)
        _v4.setSpacing(6)
        _v4.addWidget(self.grid_btn)
        _v4.addWidget(self.large_btn)
        _v4.addStretch()
        for _v5 in (self.color_studio_btn, self.export_btn, self.check_all_btn, self.clear_check_btn, self.upload_btn, self.stats_btn):
            _v4.addWidget(_v5)
        _v1 = QWidget()
        _v0 = QVBoxLayout(_v1)
        _v0.setContentsMargins(0, 0, 0, 0)
        _v0.setSpacing(6)
        _v0.addLayout(_v3)
        _v0.addLayout(_v4)
        return _v1

    def _update_root_label(self) -> None:
        if not hasattr(self, 'root_label'):
            return
        _v0 = self.root_label.width()
        if _v0 > 40 and self._root_text:
            self.root_label.setText(self.root_label.fontMetrics().elidedText(self._root_text, Qt.TextElideMode.ElideMiddle, _v0))
        else:
            self.root_label.setText(self._root_text)

    def _filter_row(self):
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText('搜索文件名/路径/任务…')
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(lambda *_: self._apply_filter())
        self.platform_combo = LabeledComboBox([('全部平台', ''), ('Flow', 'flow'), ('Vidu', 'vidu'), ('GPT', 'gpt'), ('Arena', 'arena'), ('Muse', 'muse'), ('Gemini', 'gemini'), ('AI Studio', 'aistudio'), ('Claude', 'claude'), ('Codex', 'codex'), ('其他/未知', 'other')], category='平台')
        self.platform_combo.changed.connect(lambda *_: self._apply_filter())
        self.platform_combo.combo.setFixedWidth(self.platform_combo.combo.width() + 14)
        self.use_dates = QCheckBox('按日期范围')
        self.use_dates.setToolTip('勾选后仅显示所选起止日期内的图片；修改右侧任意日期将自动启用筛选')
        self.use_dates.toggled.connect(lambda *_: self._apply_filter())
        self.date_from = QDateEdit()
        self.date_from.setCalendarPopup(True)
        self.date_from.setDate(QDate.currentDate().addMonths(-1))
        self.date_to = QDateEdit()
        self.date_to.setCalendarPopup(True)
        self.date_to.setDate(QDate.currentDate())
        for _v0 in (self.date_from, self.date_to):
            _v0.setDisplayFormat('yyyy-MM-dd')
            _v0.dateChanged.connect(lambda *_: self._on_date_range_edited())
        _v1 = QHBoxLayout()
        _v1.setSpacing(6)
        _v1.addWidget(self.use_dates)
        _v1.addWidget(QLabel('从'))
        _v1.addWidget(self.date_from)
        _v1.addWidget(QLabel('到'))
        _v1.addWidget(self.date_to)
        _v1.addWidget(self.search_edit, stretch=1)
        _v1.addWidget(self.platform_combo)
        return _v1

    def _large_host(self):
        _v5 = QWidget()
        _v6 = QVBoxLayout(_v5)
        _v6.setContentsMargins(0, 0, 0, 0)
        self.large_view = PanZoomView()
        self.large_view.zoom_changed.connect(self._on_large_zoom_changed)
        self.large_view.nav_prev.connect(lambda: self._step_large(-1))
        self.large_view.nav_next.connect(lambda: self._step_large(1))
        _v6.addWidget(self.large_view, stretch=1)
        self.large_info = QLabel('')
        self.large_info.setWordWrap(True)
        _v6.addWidget(self.large_info)
        _v9 = style_button(QPushButton('上一张'))
        _v9.clicked.connect(lambda: self._step_large(-1))
        _v7 = style_button(QPushButton('下一张'))
        _v7.clicked.connect(lambda: self._step_large(1))
        self.large_prev_btn, self.large_next_btn = (_v9, _v7)
        _v2 = style_button(QPushButton('适应窗口'))
        _v2.clicked.connect(lambda: self.large_view.fit())
        _v0 = style_button(QPushButton('100%'))
        _v0.clicked.connect(lambda: self.large_view.actual_size())
        _v8 = style_button(QPushButton('打开原图'))
        _v8.clicked.connect(self._open_current)
        _v3 = style_button(QPushButton('打开文件夹'))
        _v3.clicked.connect(self._open_current_folder)
        _v1 = style_button(QPushButton('复制路径'))
        _v1.clicked.connect(lambda: copy_text(self._current_path()))
        self.large_zoom_slider = LabeledSlider('大图缩放', 10, 400, 100, 100, unit='%')
        self.large_zoom_slider.setToolTip('也可 Ctrl+滚轮以光标为中心缩放、左键拖拽平移、双击适应窗口/100%')
        self.large_zoom_slider.valueChanged.connect(lambda v: self._set_large_zoom(v / 100.0, True))
        _v4 = QLabel('←/→ 切换 · 拖拽平移 · Ctrl+滚轮缩放 · 双击适应/100%')
        _v6.addLayout(button_row([_v9, _v7, _v2, _v0, _v8, _v3, _v1, self.large_zoom_slider, _v4]))
        return _v5

    def roots(self) -> list[str]:
        return self._roots_override or gallery_roots(self.ctx)

    def exclude_dirs(self) -> list[str]:
        if self.ctx is None:
            return og.parse_exclude_dirs(None)
        return og.parse_exclude_dirs(self.ctx.config.get('gallery.exclude_dirs', None))

    def refresh(self, sync: bool=False) -> None:
        roots, excludes = (self.roots(), self.exclude_dirs())
        self._root_text = '输出目录：' + ('；'.join(roots) or '（未配置）')
        self.root_label.setToolTip(self._root_text)
        self.exclude_label.setText(f"排除目录：{', '.join(excludes) or '无'}")
        self._update_root_label()
        self._scan_gen += 1
        gen = self._scan_gen
        self._scanning = True
        self.stats_label.setText('扫描中…')
        self._set_loading(True, '正在扫描输出目录')
        if sync:
            self._on_scan_done((gen, og.scan_images(roots, excludes)))
            return
        done = self._scan_done

        def run():
            safe_emit(done, (gen, og.scan_images(roots, excludes)))
        threading.Thread(target=run, daemon=True, name='gallery-scan').start()

    def load_root(self, root: str) -> None:
        self._roots_override = [root]
        self.refresh(sync=True)

    def _pick_root(self) -> None:
        _v0 = QFileDialog.getExistingDirectory(self, '选择要查看的输出目录')
        if _v0:
            self._roots_override = [_v0]
            self.refresh()

    def _on_scan_done(self, payload) -> None:
        _v0, _v1 = payload
        if _v0 != self._scan_gen:
            return
        self._scanning = False
        self._scanned = True
        self.images = list(_v1)
        self._apply_filter()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._scanned and (not self._scanning):
            self._set_loading(True, '正在扫描输出目录')
            QTimer.singleShot(0, self, self.refresh)

    @property
    def _all_items(self):
        return self.images

    def _on_date_range_edited(self) -> None:
        if not self.use_dates.isChecked():
            self.use_dates.setChecked(True)
            return
        self._apply_filter()

    def _apply_filter(self) -> None:
        _v2 = self.use_dates.isChecked()
        self.filtered = og.filter_images(self.images, keyword=self.search_edit.text(), platform=self.platform_combo.value(), date_from=self.date_from.date().toPython() if _v2 else None, date_to=self.date_to.date().toPython() if _v2 else None)
        _v1 = {_v0.path for _v0 in self._all_items}
        if not self.checked <= _v1:
            self.checked &= _v1
        self._large_index = min(max(self._large_index, 0), max(len(self.filtered) - 1, 0))
        self._render()

    def _render(self) -> None:
        _v5 = og.stats(self.images)
        self._stats_base = f"今日 {_v5['today']} 张 · 本月 {_v5['month']} 张 · 总计 {_v5['total']} 张（Flow {_v5['by_platform']['flow']} / Vidu {_v5['by_platform']['vidu']} / GPT {_v5['by_platform']['gpt']} / Arena {_v5['by_platform'].get('arena', 0)} / Muse {_v5['by_platform'].get('muse', 0)} / Gemini {_v5['by_platform'].get('gemini', 0)} / AI Studio {_v5['by_platform'].get('aistudio', 0)} / Claude {_v5['by_platform'].get('claude', 0)} / Codex {_v5['by_platform'].get('codex', 0)} / 未知 {_v5['by_platform']['']}）"
        self._sync_stats()
        self._render_timer.stop()
        self._render_pending.clear()
        self._render_current = None
        while self.groups_layout.count():
            _v2 = self.groups_layout.takeAt(0)
            if _v2.widget():
                _v9 = _v2.widget()
                _v9.hide()
                _v9.deleteLater()
            elif _v2.layout():
                while _v2.layout().count():
                    _v6 = _v2.layout().takeAt(0)
                    if _v6.widget():
                        _v7 = _v6.widget()
                        _v7.hide()
                        _v7.deleteLater()
        self._group_lists = []
        self._group_headers = []
        self._items_by_path = {}
        self._thumb_queue.clear()
        self._thumb_queued.clear()
        if not self.filtered:
            self.groups_layout.addWidget(QLabel('暂无图片：确认输出目录已有产出，或调整搜索/筛选/排除目录设置后刷新扫描。'))
            self.groups_layout.addStretch()
            if not self._scanning:
                self._set_loading(False)
            return
        _v1 = og.group_images(self.filtered, self.group_combo.value())
        _v8 = len(self.filtered)
        if _v8 <= _RENDER_SYNC_MAX:
            for _v3, _v0 in _v1:
                _v4 = self._begin_group(_v3, _v0)
                self._add_items(_v4, _v0)
            self.groups_layout.addStretch()
            self._relayout_group_heights()
            QTimer.singleShot(0, self, self._relayout_group_heights)
            if not self._scanning:
                self._set_loading(False)
            return
        self._render_pending = deque(_v1)
        self._render_done_n, self._render_total_n = (0, _v8)
        self._set_loading(True, '正在生成图片列表', 0, _v8)
        self._render_timer.start()

    def _render_tick(self) -> None:
        _v1 = time.monotonic() + _RENDER_BUDGET_SEC
        while time.monotonic() < _v1:
            if self._render_current is None:
                if not self._render_pending:
                    self._render_timer.stop()
                    self.groups_layout.addStretch()
                    self._relayout_group_heights()
                    QTimer.singleShot(0, self, self._relayout_group_heights)
                    if not self._scanning:
                        self._set_loading(False)
                    return
                _v4, _v2 = self._render_pending.popleft()
                _v5 = self._begin_group(_v4, _v2)
                self._render_current = (_v5, _v2, 0)
            _v5, _v2, _v3 = self._render_current
            _v0 = _v2[_v3:_v3 + 60]
            self._add_items(_v5, _v0)
            _v3 += len(_v0)
            self._render_done_n += len(_v0)
            self._render_current = (_v5, _v2, _v3) if _v3 < len(_v2) else None
        self._set_loading(True, '正在生成图片列表', self._render_done_n, self._render_total_n)

    @staticmethod
    def _format_group_title(label: str, count: int, collapsed: bool) -> str:
        _v0 = '▸' if collapsed else '▾'
        _v1 = ' · 已收起' if collapsed else ''
        return f'{_v0} {label}（{count} 张{_v1}）'

    def _toggle_group_collapsed(self, label: str, count: int, title: QLabel, lst: QListWidget) -> None:
        _v0 = label not in self._collapsed_groups
        if _v0:
            self._collapsed_groups.add(label)
            lst.setVisible(False)
        else:
            self._collapsed_groups.discard(label)
            lst.setVisible(True)
            self._set_list_height(lst, count)
        title.setText(self._format_group_title(label, count, _v0))

    def _begin_group(self, label, group) -> QListWidget:
        _v0 = label in self._collapsed_groups
        _v5 = _GroupHeaderLabel(self._format_group_title(label, len(group), _v0), self.groups_host)
        _v5.setStyleSheet('font-weight:bold;')
        self._group_headers.append(_v5)
        _v1 = style_button(QPushButton('全选本组', self.groups_host))
        _v1.clicked.connect(lambda _c=False, g=group: self._set_checked([im.path for im in g], True))
        _v2 = [_v5, _v1]
        if self.group_combo.value() == 'folder' and group:
            _v4 = style_button(QPushButton('按规则重命名本目录', self.groups_host))
            _v4.clicked.connect(lambda _c=False, g=group: self.rename_dir_dialog(str(Path(g[0].path).parent)))
            _v2.append(_v4)
        self.groups_layout.addLayout(button_row(_v2))
        _v3 = QListWidget(self.groups_host)
        _v3.setViewMode(QListWidget.ViewMode.IconMode)
        _v3.setResizeMode(QListWidget.ResizeMode.Adjust)
        _v3.setMovement(QListWidget.Movement.Static)
        _v3.setWordWrap(True)
        _v3.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        _v3.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._apply_thumb_size(_v3)
        _v3.itemClicked.connect(self._on_thumb_clicked)
        _v3.itemChanged.connect(self._on_item_checked)
        _v3.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        _v3.customContextMenuRequested.connect(lambda pos, w=_v3: self._thumb_menu(w, pos))
        _v5.double_clicked.connect(lambda lbl=label, cnt=len(group), t=_v5, w=_v3: self._toggle_group_collapsed(lbl, cnt, t, w))
        self.groups_layout.addWidget(_v3)
        if _v0:
            _v3.hide()
        self._group_lists.append((_v3, len(group)))
        if not _v0:
            self._set_list_height(_v3, len(group))
        return _v3

    def _add_items(self, lst: QListWidget, group) -> None:
        lst.setUpdatesEnabled(False)
        _v3 = lst.blockSignals(True)
        try:
            for _v1 in group:
                _v2 = QListWidgetItem(_v1.name)
                _v2.setData(Qt.ItemDataRole.UserRole, _v1.path)
                _v2.setToolTip(f"{_v1.rel}\n{_v1.day.isoformat()} · {_v1.platform or '未知平台'}")
                _v2.setFlags(_v2.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                _v2.setCheckState(Qt.CheckState.Checked if _v1.path in self.checked else Qt.CheckState.Unchecked)
                _v0 = self._cached_icon(_v1.path)
                _v2.setIcon(_v0 or self._placeholder_icon())
                if _v0 is None:
                    self._queue_thumb(_v1.path)
                lst.addItem(_v2)
                self._items_by_path.setdefault(_v1.path, []).append(_v2)
        finally:
            lst.blockSignals(_v3)
            lst.setUpdatesEnabled(True)
    _placeholder: QIcon | None = None

    @classmethod
    def _placeholder_icon(cls) -> QIcon:
        if cls._placeholder is None:
            _v0 = QPixmap(*_THUMB_DECODE)
            _v0.fill(QColor(232, 232, 232))
            cls._placeholder = QIcon(_v0)
        return cls._placeholder

    def _group_list(self, group) -> QListWidget:
        _v0 = self._begin_group('', group)
        self._add_items(_v0, group)
        return _v0

    def _base_grid_size(self) -> QSize:
        return QSize(round(_THUMB_BASE[0] * self._zoom) + 18, round(_THUMB_BASE[1] * self._zoom) + 38)

    def _apply_thumb_size(self, lst: QListWidget) -> None:
        lst.setIconSize(QSize(round(_THUMB_BASE[0] * self._zoom), round(_THUMB_BASE[1] * self._zoom)))
        lst.setGridSize(self._base_grid_size())

    def _usable_width(self, lst: QListWidget) -> int:
        _v1 = self.scroll.viewport().width()
        if _v1 < 200:
            _v1 = max(self.width() - 40, 200)
        _v0 = self.groups_layout.contentsMargins()
        return max(1, _v1 - _v0.left() - _v0.right() - 2 * lst.frameWidth() - 2)

    def _set_list_height(self, lst: QListWidget, count: int) -> None:
        _v0 = self._base_grid_size()
        _v4 = self._usable_width(lst)
        _v2 = max(1, _v4 // _v0.width())
        _v1 = max(_v0.width(), _v4 // _v2)
        lst.setGridSize(QSize(_v1, _v0.height()))
        _v3 = (count + _v2 - 1) // _v2
        lst.setFixedHeight(_v3 * _v0.height() + 2 * lst.frameWidth())

    def _relayout_group_heights(self) -> None:
        for _v2, _v0 in self._group_lists:
            try:
                if _v2.isVisible():
                    self._set_list_height(_v2, _v0)
            except RuntimeError as _v1:
                _log.debug('图库控件已销毁，跳过更新：%s', _v1)

    @staticmethod
    def _file_sig(path: str) -> tuple:
        try:
            _v0 = Path(path).stat()
            return (_v0.st_mtime_ns, _v0.st_size)
        except OSError:
            return (0, 0)

    def _cached_icon(self, path: str):
        _v0 = self._icon_cache.get(path)
        if _v0 is None:
            return None
        if self._icon_cache_sig.get(path) != self._file_sig(path):
            self._icon_cache.pop(path, None)
            self._icon_cache_sig.pop(path, None)
            return None
        return _v0

    def _queue_thumb(self, path: str) -> None:
        _v0 = self._thumb_failed.get(path)
        if _v0 is not None and _v0 == self._file_sig(path):
            return
        if path in self._thumb_queued or path in self._thumb_inflight:
            return
        self._thumb_queue.append(path)
        self._thumb_queued.add(path)
        self._pump_thumbs()

    def _pump_thumbs(self) -> None:
        while self._thumb_queue and len(self._thumb_inflight) < _THUMB_WORKERS:
            _v0 = self._thumb_queue.popleft()
            self._thumb_queued.discard(_v0)
            if self._cached_icon(_v0) is not None:
                continue
            self._thumb_inflight.add(_v0)
            done = self._thumb_done

            def run(p=_v0):
                try:
                    _v1 = self._decode_thumb(p)
                except Exception as _v0:
                    _log.debug('缩略图解码失败 %s：%s', p, _v0)
                    _v1 = None
                safe_emit(done, (p, _v1))
            threading.Thread(target=run, daemon=True, name='gallery-thumb').start()

    @staticmethod
    def _decode_thumb(path: str):
        import io
        from PIL import Image, ImageOps
        with open(path, 'rb') as _v1:
            _v6 = _v1.read()
        if not _v6:
            return None
        with Image.open(io.BytesIO(_v6)) as _v4:
            _v3 = ImageOps.exif_transpose(_v4)
            if _v3.width > _THUMB_DECODE[0] or _v3.height > _THUMB_DECODE[1]:
                _v3.thumbnail(_THUMB_DECODE, Image.Resampling.BILINEAR)
            _v7 = _v3.convert('RGBA')
            _v8, _v2 = _v7.size
            if _v8 <= 0 or _v2 <= 0:
                return None
            _v0 = _v7.tobytes('raw', 'RGBA')
            _v5 = QImage(_v0, _v8, _v2, _v8 * 4, QImage.Format.Format_RGBA8888).copy()
            return None if _v5.isNull() else _v5

    def _on_thumb_done(self, payload) -> None:
        _v5, _v3 = payload
        self._thumb_inflight.discard(_v5)
        if _v3 is None:
            self._thumb_failed[_v5] = self._file_sig(_v5)
        else:
            self._thumb_failed.pop(_v5, None)
            _v2 = QIcon(QPixmap.fromImage(_v3))
            self._icon_cache[_v5] = _v2
            self._icon_cache_sig[_v5] = self._file_sig(_v5)
            while len(self._icon_cache) > _ICON_CACHE_MAX:
                _v1 = next(iter(self._icon_cache))
                self._icon_cache.pop(_v1)
                self._icon_cache_sig.pop(_v1, None)
            for _v4 in self._items_by_path.get(_v5, []):
                try:
                    _v4.setIcon(_v2)
                except RuntimeError as _v0:
                    _log.debug('图库条目已销毁，跳过图标更新：%s', _v0)
        self._pump_thumbs()

    def set_zoom(self, zoom: float, from_slider: bool=False):
        _v1 = self.scroll.verticalScrollBar()
        if not self._zoom_restore_timer.isActive():
            self._zoom_ratio = _v1.value() / _v1.maximum() if _v1.maximum() > 0 else 0.0
        self._zoom = clamp_zoom(zoom)
        if not from_slider:
            self.zoom_slider.blockSignals(True)
            self.zoom_slider.setValue(round(self._zoom * 100))
            self.zoom_slider.blockSignals(False)
        if self.ctx is not None:
            self.ctx.config.set('gallery.zoom', self._zoom)
        for _v3, _v0 in self._group_lists:
            try:
                self._apply_thumb_size(_v3)
            except RuntimeError as _v2:
                _log.debug('图库控件已销毁，跳过更新：%s', _v2)
        self._relayout_group_heights()
        self._zoom_restore_timer.start()

    def _restore_zoom_scroll(self) -> None:
        self._relayout_group_heights()
        _v0 = self.scroll.verticalScrollBar()
        if self._zoom_ratio > 0 and _v0.maximum() > 0:
            _v0.setValue(round(self._zoom_ratio * _v0.maximum()))

    def _on_wheel(self, steps: int) -> None:
        self.set_zoom(zoom_after(self._zoom, steps))

    def _set_view(self, index: int) -> None:
        self.view_stack.setCurrentIndex(index)
        if index == 1:
            self._show_large()

    def _current_path(self) -> str:
        if 0 <= self._large_index < len(self.filtered):
            return self.filtered[self._large_index].path
        return ''

    def _on_thumb_clicked(self, item) -> None:
        _v2 = item.data(Qt.ItemDataRole.UserRole)
        for _v0, _v1 in enumerate(self.filtered):
            if _v1.path == _v2:
                self._large_index = _v0
                break
        self._set_view(1)

    def _step_large(self, delta: int) -> bool:
        if not self.filtered:
            return False
        _v0 = self._large_index + delta
        if not 0 <= _v0 < len(self.filtered):
            self._sync_large_nav()
            return False
        self._large_index = _v0
        self._show_large(preserve_zoom=True)
        return True

    def _sync_large_nav(self) -> None:
        _v4 = len(self.filtered)
        _v1 = _v4 > 0 and self._large_index > 0
        _v0 = _v4 > 0 and self._large_index < _v4 - 1
        _v3 = '上一张（←）' if _v1 else '已是第一张' if _v4 else '暂无图片'
        _v2 = '下一张（→）' if _v0 else '已是最后一张' if _v4 else '暂无图片'
        self.large_view.set_nav_state(_v1, _v0, _v3, _v2)
        self.large_prev_btn.setEnabled(_v1)
        self.large_prev_btn.setToolTip(_v3)
        self.large_next_btn.setEnabled(_v0)
        self.large_next_btn.setToolTip(_v2)

    def keyPressEvent(self, event):
        if self.view_stack.currentIndex() == 1 and event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right) and (not isinstance(self.focusWidget(), (QLineEdit, QComboBox, QAbstractSpinBox, QAbstractSlider, QDateEdit))):
            self._step_large(-1 if event.key() == Qt.Key.Key_Left else 1)
            event.accept()
            return
        super().keyPressEvent(event)

    def _on_large_zoom_changed(self, zoom: float) -> None:
        self._large_zoom = zoom
        self.large_zoom_slider.blockSignals(True)
        self.large_zoom_slider.setValue(round(zoom * 100))
        self.large_zoom_slider.blockSignals(False)

    def _set_large_zoom(self, zoom: float, from_slider: bool=False):
        self._large_zoom = min(max(zoom, 0.1), 4.0)
        if self.view_stack.currentIndex() == 1:
            self.large_view.set_zoom(self._large_zoom)
        elif not from_slider:
            self._on_large_zoom_changed(self._large_zoom)

    def _show_large(self, preserve_zoom: bool=False) -> None:
        _v2 = self._current_path()
        if not _v2:
            self.large_view.clear_image()
            self.large_info.setText('暂无图片')
            self._sync_large_nav()
            return
        if _v2 != self._large_pix_path:
            self._large_pix = QPixmap(_v2)
            self._large_pix_path = _v2
        _v3 = self._large_pix
        if not _v3.isNull():
            self.large_view.set_pixmap(_v3, preserve_mode=preserve_zoom)
        else:
            self.large_view.clear_image()
        self._sync_large_nav()
        _v1 = self.filtered[self._large_index]
        _v0 = f'{_v3.width()}×{_v3.height()} · ' if not _v3.isNull() else '图片损坏无法显示 · '
        self.large_info.setText(f"第 {self._large_index + 1}/{len(self.filtered)} 张\u3000{_v1.rel}\u3000{_v0}{_v1.day.isoformat()} · {_v1.platform or '未知平台'} · {_v1.size / 1024:.0f} KB")

    def _open_current(self) -> None:
        self._open_path(self._current_path())

    def _open_current_folder(self) -> None:
        _v0 = self._current_path()
        if _v0:
            self._open_path(str(Path(_v0).parent))

    @staticmethod
    def _open_path(path: str) -> None:
        if not path:
            return
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _sync_stats(self) -> None:
        self.stats_label.setText(self._stats_base)
        self.stats_right_label.setText(f'当前筛选 {len(self.filtered)} 张\u3000已勾选 {len(self.checked)} 张')
        _v0 = getattr(self, 'color_studio_btn', None)
        if _v0 is not None:
            _v1 = len(self.checked)
            _v0.setText(f'🎨 调色工作台 ({_v1})' if _v1 > 0 else '🎨 调色工作台')

    def _on_item_checked(self, item) -> None:
        if self._updating_checks:
            return
        _v1 = item.data(Qt.ItemDataRole.UserRole)
        if not _v1 or _v1 not in {_v0.path for _v0 in self._all_items}:
            return
        if item.checkState() == Qt.CheckState.Checked:
            self.checked.add(_v1)
        else:
            self.checked.discard(_v1)
        self._sync_stats()

    def _set_checked(self, paths, checked: bool) -> None:
        _v3 = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        self._updating_checks = True
        try:
            for _v2 in paths:
                (self.checked.add if checked else self.checked.discard)(_v2)
                for _v1 in self._items_by_path.get(_v2, []):
                    try:
                        _v1.setCheckState(_v3)
                    except RuntimeError as _v0:
                        _log.debug('图库条目已销毁，跳过勾选更新：%s', _v0)
        finally:
            self._updating_checks = False
        self._sync_stats()

    def _targets(self, path: str='') -> list[str]:
        if path:
            _v3 = {_v0.path for _v0 in self.filtered}
            _v2 = sorted(self.checked & _v3)
            return _v2 if _v2 else [path]
        _v1 = {_v0.path for _v0 in self._all_items}
        return sorted(self.checked & _v1)

    def build_context_menu(self, path: str) -> QMenu:
        _v1 = QMenu(self)
        targets = self._targets(path)
        _v2 = len(targets)
        _v1.addAction('查看大图', lambda: self._view_path(path))
        _v1.addAction('打开所在位置', lambda: self._open_path(str(Path(path).parent)))
        _v1.addAction('复制路径', lambda: copy_text(path))
        _v1.addAction('复制图片', lambda: self._copy_image(path))
        _v1.addSeparator()
        _v1.addAction(f'上传到 Drive（{_v2} 张）', lambda: self.upload_to_drive(targets))
        _v1.addAction(f'设为参考图加入任务（{_v2} 张）', lambda: self.set_reference(targets))
        _v1.addAction(f'本地无损 2K 放大（{_v2} 张）…', lambda: self.send_to_local_upscaler(targets))
        _v1.addAction(f'专业批量调色（{_v2} 张）…', lambda: self.send_to_color_studio(targets))
        _v1.addAction(f'全维度图像质检打分（{_v2} 张）…', lambda: self.send_to_image_qa(targets))
        _v1.addSeparator()
        for _v0 in ('废弃', '不合格'):
            _v1.addAction(f'移动到{_v0}目录（{_v2} 张）', lambda _c=False, f=_v0: self.move_to_excluded(targets, f))
        _v1.addAction('重命名…', lambda: self.rename_one(path))
        _v1.addAction('按规则重命名本目录…', lambda: self.rename_dir_dialog(str(Path(path).parent)))
        if self._rename_record:
            _v1.addAction('撤销上次重命名', self.undo_last_rename)
        _v1.addAction(f'删除到回收站（{_v2} 张）', lambda: self.delete_to_trash(targets))
        _v1.addSeparator()
        _v3 = _v1.addAction('窗口置顶')
        _v3.setCheckable(True)
        _v3.setChecked(self.pinned)
        _v3.setToolTip('产出图库窗口置顶（状态持久化）')
        _v3.toggled.connect(self.set_pinned)
        _v1.addAction('导出清单 CSV', self._export_csv)
        return _v1

    def _view_path(self, path: str) -> None:
        for _v0, _v1 in enumerate(self.filtered):
            if _v1.path == path:
                self._large_index = _v0
                break
        self._set_view(1)

    def _copy_image(self, path: str) -> None:
        from PySide6.QtWidgets import QApplication
        _v0 = QPixmap(path)
        if not _v0.isNull():
            QApplication.clipboard().setPixmap(_v0)

    def upload_to_drive(self, paths) -> str:
        if not paths:
            QMessageBox.information(self, '上传到 Drive', '先勾选要上传的图片')
            return ''
        if self.on_upload_drive is None:
            QMessageBox.information(self, '上传到 Drive', '未接 Drive 上传链路（从主窗口工具菜单打开图库）')
            return ''
        _v0 = self.on_upload_drive(list(paths)) or ''
        if _v0:
            self.stats_label.setText(_v0)
        return _v0

    def set_reference(self, paths) -> None:
        if not paths or self.on_set_reference is None:
            QMessageBox.information(self, '设为参考图', '先勾选图片，并从主窗口打开图库')
            return
        self.on_set_reference(list(paths))

    def send_to_local_upscaler(self, paths) -> None:
        _v0 = [str(_v1) for _v1 in paths or [] if _v1 and Path(_v1).is_file()]
        if not _v0:
            QMessageBox.information(self, '本地无损 2K 放大', '请先选中或勾选有效的本地图片')
            return
        if callable(self.on_local_upscale):
            self.on_local_upscale(_v0)
            self.stats_label.setText(f'已送入本地无损 2K 放大队列 {len(_v0)} 张')
            return
        from flow_studio.ui.ui_local_upscaler import LocalUpscalerWindow
        _v2 = getattr(self, '_standalone_upscaler', None)
        if _v2 is None:
            _v2 = LocalUpscalerWindow(self.ctx, parent=None, on_gallery_refresh=self.refresh)
            self._standalone_upscaler = _v2
        _v2.add_files(_v0)
        _v2.show()
        _v2.raise_()
        _v2.activateWindow()

    def _focus_self_and_refresh(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()
        if not self._scanned and (not self._scanning):
            self.refresh()

    def _open_color_studio_from_toolbar(self) -> None:
        if self.checked:
            _v1 = [_v0.path for _v0 in self.filtered if _v0.path in self.checked]
            _v3 = [_v2 for _v2 in self.checked if _v2 not in set(_v1)]
            _v4 = _v1 + _v3
        elif self.view_stack.currentIndex() == 1 and 0 <= self._large_index < len(self.filtered):
            _v4 = [self.filtered[self._large_index].path]
        elif 0 < len(self.filtered) <= 50:
            _v4 = [_v0.path for _v0 in self.filtered]
        else:
            _v4 = []
        if _v4:
            self.send_to_color_studio(_v4)
            return
        if callable(self.on_color_studio):
            self.on_color_studio([])
            return
        from flow_studio.ui.color_studio_dialog import ColorStudioWindow
        _v5 = getattr(self, '_standalone_color_studio', None)
        if _v5 is None:
            _v5 = ColorStudioWindow(self.ctx, parent=None, on_gallery_refresh=self.refresh, on_open_gallery=self._focus_self_and_refresh)
            self._standalone_color_studio = _v5
        _v5.show()
        _v5.raise_()
        _v5.activateWindow()

    def send_to_color_studio(self, paths) -> None:
        _v0 = [str(_v1) for _v1 in paths or [] if _v1 and Path(_v1).is_file()]
        if not _v0:
            QMessageBox.information(self, '专业批量调色', '请先选中或勾选有效的本地图片')
            return
        if callable(self.on_color_studio):
            self.on_color_studio(_v0)
            self.stats_label.setText(f'已送入专业批量调色工作台 {len(_v0)} 张')
            return
        from flow_studio.ui.color_studio_dialog import ColorStudioWindow
        _v2 = getattr(self, '_standalone_color_studio', None)
        if _v2 is None:
            _v2 = ColorStudioWindow(self.ctx, parent=None, on_gallery_refresh=self.refresh, on_open_gallery=self._focus_self_and_refresh)
            self._standalone_color_studio = _v2
        _v2.add_files(_v0)
        _v2.show()
        _v2.raise_()
        _v2.activateWindow()

    def send_to_image_qa(self, paths) -> None:
        _v0 = [str(_v1) for _v1 in paths or [] if _v1 and Path(_v1).is_file()]
        if not _v0:
            QMessageBox.information(self, '图像质检打分', '请先选中或勾选有效的本地图片')
            return
        if callable(self.on_image_qa):
            self.on_image_qa(_v0)
            self.stats_label.setText(f'已送入全维度图像质检打分台 {len(_v0)} 张')
            return
        from flow_studio.ui.ui_image_qa import ImageQaWindow
        _v2 = getattr(self, '_standalone_image_qa', None)
        if _v2 is None:
            _v2 = ImageQaWindow(self.ctx, parent=None)
            self._standalone_image_qa = _v2
        _v2.add_files(_v0)
        _v2.show()
        _v2.raise_()
        _v2.activateWindow()

    def _root_of(self, path: str) -> Path:
        for _v0 in self.images:
            if _v0.path == path:
                return Path(_v0.root)
        return Path(path).parent

    def move_to_excluded(self, paths, folder: str) -> int:
        _v4, _v3 = (0, [])
        for _v6 in paths:
            _v7 = Path(_v6)
            if not _v7.is_file():
                continue
            try:
                _v1 = self._root_of(_v6) / folder
                _v1.mkdir(parents=True, exist_ok=True)
                _v0, _v5 = (_v1 / _v7.name, 1)
                while _v0.exists():
                    _v0 = _v1 / f'{_v7.stem}({_v5}){_v7.suffix}'
                    _v5 += 1
                shutil.move(str(_v7), str(_v0))
            except OSError as _v2:
                _v3.append(f'{_v7.name}：{_v2}')
                continue
            self.checked.discard(_v6)
            _v4 += 1
        if _v3:
            QMessageBox.warning(self, '移至排除目录', f'{len(_v3)} 个文件移动失败（可能被占用）：\n' + '\n'.join(_v3[:10]))
        if _v4:
            self.refresh(sync=True)
        return _v4

    def delete_to_trash(self, paths) -> int:
        _v0 = QMessageBox.question(self, '删除到回收站', f'把 {len(paths)} 张图片移到系统回收站？')
        if _v0 != QMessageBox.StandardButton.Yes:
            return 0
        _v1 = 0
        for _v2 in paths:
            if QFile.moveToTrash(_v2):
                self.checked.discard(_v2)
                _v1 += 1
        if _v1:
            self.refresh(sync=True)
        return _v1

    def _remap_checked(self, record) -> None:
        if not record or not self.checked:
            return
        _v0 = {str(_v2): str(_v1) for _v1, _v2 in record}
        self.checked = {_v0.get(_v3, _v3) for _v3 in self.checked}

    def rename_one(self, path: str) -> str:
        _v5 = Path(path)
        _v2, _v3 = QInputDialog.getText(self, '重命名', '新文件名：', text=_v5.name)
        if not _v3 or not _v2.strip() or _v2.strip() == _v5.name:
            return ''
        _v4 = og.rename_preview([path], _v2.strip(), start=1, digits=1)
        _v0 = _v4[0][1]
        try:
            self._rename_record = og.apply_rename([(path, _v0)])
        except OSError as _v1:
            QMessageBox.warning(self, '重命名', f'重命名失败（文件可能被占用）：{_v1}')
            self.refresh(sync=True)
            return ''
        self._remap_checked(self._rename_record)
        self.refresh(sync=True)
        return _v0

    def rename_dir_dialog(self, directory: str) -> None:
        files = rename_candidates(directory)
        if not files:
            QMessageBox.information(self, '按规则重命名', '该目录下没有图片文件')
            return
        _v1 = QDialog(self)
        _v1.setWindowTitle(f'按规则重命名本目录（{len(files)} 张图片）')
        _v1.resize(560, 480)
        _v3 = QVBoxLayout(_v1)
        _v3.addWidget(QLabel(f'目录：{directory}\n只重命名本目录图片文件，不含递归子目录、文件夹名与视频/字幕等非图片；冲突自动加 (1)(2)。'))
        template = QLineEdit('{date}_{seq}')
        template.setToolTip('变量 {seq} 序号 / {seq:04d} / {name} 原名 / {date} 日期')
        _v3.addWidget(QLabel('命名规则模板'))
        _v3.addWidget(template)
        from PySide6.QtWidgets import QSpinBox
        start_spin, digits_spin = (QSpinBox(), QSpinBox())
        start_spin.setRange(0, 99999)
        start_spin.setValue(1)
        start_spin.setPrefix('起始序号 ')
        digits_spin.setRange(1, 8)
        digits_spin.setValue(2)
        digits_spin.setPrefix('序号位数 ')
        _v3.addLayout(button_row([start_spin, digits_spin]))
        preview = QListWidget()
        _v3.addWidget(preview, stretch=1)

        def refresh_preview():
            preview.clear()
            for _v1, _v0 in og.rename_preview(files, template.text().strip() or '{seq}', start_spin.value(), digits_spin.value()):
                preview.addItem(f'{Path(_v1).name}  →  {_v0}')
        template.textChanged.connect(lambda *_: refresh_preview())
        start_spin.valueChanged.connect(lambda *_: refresh_preview())
        digits_spin.valueChanged.connect(lambda *_: refresh_preview())
        refresh_preview()
        _v4 = style_button(QPushButton('确认执行'), 'primary')
        _v0 = style_button(QPushButton('取消'))
        _v4.clicked.connect(_v1.accept)
        _v0.clicked.connect(_v1.reject)
        _v3.addLayout(button_row([_v4, _v0]))
        if _v1.exec() != QDialog.DialogCode.Accepted:
            return
        _v5 = og.rename_preview(files, template.text().strip() or '{seq}', start_spin.value(), digits_spin.value())
        try:
            self._rename_record = og.apply_rename(_v5)
        except OSError as _v2:
            QMessageBox.warning(self, '按规则重命名', f'重命名中断（文件可能被占用）：{_v2}\n已完成部分以刷新后实际文件名为准')
            self._rename_record = []
            self.refresh(sync=True)
            return
        self._remap_checked(self._rename_record)
        self.stats_label.setText(f'已重命名 {len(self._rename_record)} 个文件（右键可撤销上次重命名）')
        self.refresh(sync=True)

    def undo_last_rename(self) -> None:
        _v5 = list(self._rename_record)
        try:
            _v0 = og.undo_rename(_v5)
        except OSError as _v1:
            QMessageBox.warning(self, '撤销重命名', f'撤销失败（文件可能被占用）：{_v1}')
            self.refresh(sync=True)
            return
        _v6, _v4 = og.partition_undone_rename(_v5)
        self._rename_record = _v4
        self._remap_checked([(_v3, _v2) for _v2, _v3 in _v6])
        self.stats_label.setText(f'已撤销重命名 {_v0} 个文件')
        if _v4:
            QMessageBox.warning(self, '撤销重命名', f'有 {len(_v4)} 个文件未能撤销（可能被其他程序占用），已保留撤销记录，稍后可再次撤销。')
        self.refresh(sync=True)

    def _thumb_menu(self, lst: QListWidget, pos) -> None:
        _v0 = lst.itemAt(pos)
        if _v0 is None:
            return
        _v1 = _v0.data(Qt.ItemDataRole.UserRole)
        self.build_context_menu(_v1).exec(lst.viewport().mapToGlobal(pos))

    def jump_to_folder(self, rel_dir: str) -> None:
        self.group_combo.set_value('folder')
        self.search_edit.setText(rel_dir)
        self._set_view(0)

    def _export_csv(self) -> None:
        if not self.filtered:
            QMessageBox.information(self, '导出清单', '当前筛选无图片可导出')
            return
        _v0 = f'产出清单_{date.today().isoformat()}.csv'
        _v2, _ = QFileDialog.getSaveFileName(self, '导出清单 CSV', _v0, 'CSV (*.csv)')
        if not _v2:
            return
        try:
            Path(_v2).write_text(og.export_csv(self.filtered), encoding='utf-8-sig')
        except OSError as _v1:
            QMessageBox.warning(self, '导出清单', f'导出失败：{_v1}')
            return
        self.stats_label.setText(f'已导出 {len(self.filtered)} 张清单到 {_v2}')
