#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import collections
import copy
import logging
import math
import os
import threading
from pathlib import Path
import numpy as np
import qtawesome as qta
from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QGuiApplication, QIcon, QImage, QImageReader, QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QShortcut
from PySide6.QtWidgets import QAbstractItemView, QAbstractSlider, QAbstractSpinBox, QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QMenu, QMessageBox, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSlider, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget
from flow_studio.common.app_meta import APP_SHORT_NAME, app_icon
from flow_studio.core import color_grader as cg
from flow_studio.core import image_qa_scorer as iqa
from flow_studio.core.skin_retouch import SKIN_PARAM_SPECS, SKIN_PRESETS
from flow_studio.ui.edge_hide import set_always_on_top
from flow_studio.ui.ui_drop import enable_drop
from flow_studio.ui.ui_gallery import PanZoomView
from flow_studio.ui.ui_widgets import LabeledComboBox, LabeledSlider, PersistentSplitter, WindowStateSaver, attach_term_dropdown, copy_text, restore_window_geometry, style_button
_log = logging.getLogger('flow_studio.color_studio')
ALWAYS_ON_TOP_KEY = 'general.color_studio_always_on_top'
PROXY_PREVIEW_MAX_EDGE = 1280
SKIN_SELECTION_FEATHER_PX = 16
MAX_PROXY_CACHE_ITEMS = 24
MAX_UNDO_STEPS = 40
HSL_SWATCH_COLORS: dict[str, str] = {'red': '#e04848', 'orange': '#e8833a', 'yellow': '#d9bc32', 'green': '#43ad64', 'aqua': '#2fb0b5', 'blue': '#447ee0', 'purple': '#9c59d6'}

def _format_slider_readout(val: float, fmt: str) -> str:
    _v0 = 0.0 if abs(val) < 0.0001 else float(val)
    _v1 = fmt.format(_v0)
    if _v1 in ('-0', '-0.0', '-0.00', '-0°', '-0%'):
        _v1 = _v1.lstrip('-')
    return _v1

def _widen_labeled_combo(lcombo: LabeledComboBox, min_width: int) -> None:
    cb = lcombo.combo
    fm = cb.fontMetrics()
    _v0 = max((fm.horizontalAdvance(cb.itemText(i)) for i in range(cb.count())), default=0)
    _v1 = max(int(min_width), int(_v0 + 64))
    cb.setFixedWidth(_v1)
    lcombo.setMinimumWidth(_v1)

def resolve_color_models_dir(ctx=None) -> Path:
    if ctx is not None:
        _v1 = str(ctx.config.get('color_studio.models_dir', '') or '').strip()
        if _v1:
            return Path(_v1).expanduser().resolve()
        _v0 = Path(getattr(ctx, 'root', ctx.dirs.data_dir.parent))
        return (_v0 / 'models' / 'color').resolve()
    return cg.default_color_models_dir()

def resolve_luts_dir(ctx=None) -> Path:
    if ctx is not None:
        _v1 = str(ctx.config.get('color_studio.luts_dir', '') or '').strip()
        if _v1:
            return Path(_v1).expanduser().resolve()
        _v0 = Path(getattr(ctx, 'root', ctx.dirs.data_dir.parent))
        return (_v0 / 'models' / 'luts').resolve()
    return cg.default_luts_dir()

def resolve_qa_models_dir(ctx=None) -> Path:
    if ctx is not None:
        _v1 = str(ctx.config.get('qa_scorer.models_dir', '') or '').strip()
        if _v1:
            return Path(_v1).expanduser().resolve()
        _v0 = Path(getattr(ctx, 'root', ctx.dirs.data_dir.parent))
        return (_v0 / 'models' / 'qa').resolve()
    return iqa.default_qa_models_dir()

def resolve_presets_store_path(ctx=None) -> Path:
    if ctx is not None:
        return (ctx.dirs.data_dir / 'color_presets.json').resolve()
    return (Path.cwd() / 'data' / 'color_presets.json').resolve()

def _rgb_f32_to_qimage(rgb_f32: np.ndarray) -> QImage:
    _v2 = np.ascontiguousarray(np.clip(rgb_f32 * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8))
    _v0, _v3 = _v2.shape[:2]
    _v1 = QImage(_v2.data, _v3, _v0, _v3 * 3, QImage.Format.Format_RGB888)
    return _v1.copy()

class PreviewRenderWorker(QThread):
    frame_ready = Signal(int, str, QImage, QImage, dict)
    render_error = Signal(str)

    def __init__(self, models_dir: Path, luts_dir: Path | None=None, parent=None) -> None:
        super().__init__(parent)
        self._models_dir = models_dir
        self._luts_dir = luts_dir or cg.default_luts_dir()
        self._cond = threading.Condition()
        self._pending_job: tuple | None = None
        self._latest_ticket_id: int = 0
        self._stop = False
        self._proxy_cache: collections.OrderedDict[str, np.ndarray] = collections.OrderedDict()
        self._committed_cache: tuple[str, str, np.ndarray] | None = None

    def submit_job(self, ticket_id: int, image_path: str, record: cg.ImageGradeRecord | cg.ColorGradeParams, *, active_mask: np.ndarray | None=None, active_params: cg.ColorGradeParams | None=None, active_feather: float=0.0, auto_download_awb: bool=False) -> None:
        _v2 = record.clone() if isinstance(record, cg.ImageGradeRecord) else cg.ImageGradeRecord(params=record.clone())
        _v1 = np.array(active_mask, dtype=np.uint8, copy=True) if cg.is_mask_non_empty(active_mask) else None
        _v0 = active_params.clone() if active_params is not None else None
        with self._cond:
            self._latest_ticket_id = int(ticket_id)
            self._pending_job = (int(ticket_id), image_path, _v2, _v1, _v0, float(active_feather), bool(auto_download_awb))
            self._cond.notify()

    def get_magic_wand_reference_u8(self, image_path: str) -> np.ndarray | None:
        if not image_path:
            return None
        _v0: np.ndarray | None = None
        with self._cond:
            if self._committed_cache is not None and self._committed_cache[0] == image_path:
                _v0 = self._committed_cache[2]
            elif image_path in self._proxy_cache:
                _v0 = self._proxy_cache[image_path]
        if _v0 is None:
            try:
                _v0 = self._get_proxy_f32(image_path)
            except Exception:
                _log.debug('魔棒读取代理帧忽略异常：%s', image_path, exc_info=True)
                return None
        return np.ascontiguousarray(np.clip(_v0 * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8))

    def invalidate_cache(self, image_path: str='') -> None:
        with self._cond:
            if image_path:
                self._proxy_cache.pop(image_path, None)
                if self._committed_cache and self._committed_cache[0] == image_path:
                    self._committed_cache = None
            else:
                self._proxy_cache.clear()
                self._committed_cache = None

    def ensure_running(self) -> None:
        if self.isRunning():
            return
        self.wait(300)
        with self._cond:
            self._stop = False
        self.start()

    def shutdown(self) -> None:
        with self._cond:
            self._stop = True
            self._pending_job = None
            self._cond.notify_all()

    def _get_proxy_f32(self, image_path: str) -> np.ndarray:
        with self._cond:
            _v1 = self._proxy_cache.get(image_path)
            if _v1 is not None:
                self._proxy_cache.move_to_end(image_path)
                return _v1
        _v2, _v0 = cg.load_image_float32(image_path, max_edge=PROXY_PREVIEW_MAX_EDGE)
        with self._cond:
            self._proxy_cache[image_path] = _v2
            while len(self._proxy_cache) > MAX_PROXY_CACHE_ITEMS:
                self._proxy_cache.popitem(last=False)
        return _v2

    def run(self) -> None:
        while True:
            with self._cond:
                while not self._stop and self._pending_job is None:
                    self._cond.wait(timeout=0.5)
                if self._stop:
                    return
                _v10 = self._pending_job
                self._pending_job = None
            if _v10 is None:
                continue
            _v16, _v9, _v14, _v1, _v2, _v0, _v3 = _v10
            try:
                _v11 = self._get_proxy_f32(_v9)
                with self._cond:
                    if self._stop or _v16 != self._latest_ticket_id:
                        continue
                    _v15 = _v14.committed_signature()
                    _v13 = self._committed_cache[2] if self._committed_cache is not None and self._committed_cache[0] == _v9 and (self._committed_cache[1] == _v15) else None
                _v6, _v4 = cg.render_graded_composite(_v11, _v14, active_mask=_v1, active_params=_v2, active_feather=_v0, precomputed_committed_base=_v13, models_dir=self._models_dir, luts_dir=self._luts_dir, image_dir=Path(_v9).parent, auto_download_awb=_v3)
                with self._cond:
                    self._committed_cache = (_v9, _v15, _v4)
                    if self._stop or _v16 != self._latest_ticket_id:
                        continue
                _v8 = cg.compute_rgb_histogram(_v6, bins=256)
                _v12 = _rgb_f32_to_qimage(_v11)
                _v7 = _rgb_f32_to_qimage(_v6)
                with self._cond:
                    if self._stop or _v16 != self._latest_ticket_id:
                        continue
                self.frame_ready.emit(_v16, _v9, _v12, _v7, _v8)
            except Exception as _v5:
                _log.warning('后台预览调色渲染异常 %s：%s', _v9, _v5, exc_info=True)
                self.render_error.emit(f'预览渲染异常：{_v5}')

class FilmstripThumbWorker(QThread):
    thumb_ready = Signal(str, QImage)

    def __init__(self, paths: list[str], thumb_edge: int=136, parent=None) -> None:
        super().__init__(parent)
        self._paths = list(paths)
        self._edge = thumb_edge
        self._cancel = threading.Event()

    def request_cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        for _v2 in self._paths:
            if self._cancel.is_set():
                return
            try:
                _v3 = QImageReader(_v2)
                _v3.setAutoTransform(True)
                if hasattr(_v3, 'setAllocationLimit'):
                    _v3.setAllocationLimit(0)
                _v6 = _v3.size()
                if _v6.isValid() and max(_v6.width(), _v6.height()) > self._edge:
                    _v5 = _v6.scaled(QSize(self._edge, self._edge), Qt.AspectRatioMode.KeepAspectRatio)
                    _v3.setScaledSize(_v5)
                _v1 = _v3.read()
                if _v1.isNull():
                    _v4, _v0 = cg.load_image_float32(_v2, max_edge=self._edge)
                    _v1 = _rgb_f32_to_qimage(_v4)
                if not _v1.isNull():
                    self.thumb_ready.emit(_v2, _v1)
            except Exception:
                _log.debug('解码胶片缩略图忽略异常：%s', _v2, exc_info=True)

class MatchExposureWorker(QThread):
    finished_offsets = Signal(list, list, str, str)

    def __init__(self, paths: list[str], *, records: list[cg.ImageGradeRecord] | None=None, anchor_index: int | None=None, basis_label: str='整组中位亮度', parent=None) -> None:
        super().__init__(parent)
        self._paths = list(paths)
        self._records = [_v0.clone() for _v0 in records] if records is not None else None
        self._anchor = anchor_index
        self._basis_label = basis_label

    def run(self) -> None:
        try:
            _v1 = cg.match_total_exposures(self._paths, anchor_index=self._anchor, records=self._records)
            self.finished_offsets.emit(self._paths, _v1, self._basis_label, '')
        except Exception as _v0:
            _log.warning('多图亮度基准拉平计算失败：%s', _v0, exc_info=True)
            self.finished_offsets.emit(self._paths, [], self._basis_label, str(_v0))

class SmartBrightenWorker(QThread):
    finished_brighten = Signal(list, list, float, str)

    def __init__(self, paths: list[str], *, records: list[cg.ImageGradeRecord] | None=None, parent=None) -> None:
        super().__init__(parent)
        self._paths = list(paths)
        self._records = [_v0.clone() for _v0 in records] if records is not None else None

    def run(self) -> None:
        try:
            _v1, _v2 = cg.smart_brighten_batch(self._paths, records=self._records)
            self.finished_brighten.emit(self._paths, _v1, float(_v2), '')
        except Exception as _v0:
            _log.warning('智能自适应提亮整组计算失败：%s', _v0, exc_info=True)
            self.finished_brighten.emit(self._paths, [], 0.0, str(_v0))

class BananaDarkFixWorker(QThread):
    finished_fix = Signal(list, list, float, str)

    def __init__(self, paths: list[str], *, records: list[cg.ImageGradeRecord] | None=None, parent=None) -> None:
        super().__init__(parent)
        self._paths = list(paths)
        self._records = [_v0.clone() for _v0 in records] if records is not None else None

    def run(self) -> None:
        try:
            _v1, _v2 = cg.fix_banana_dark_batch(self._paths, records=self._records)
            self.finished_fix.emit(self._paths, _v1, float(_v2), '')
        except Exception as _v0:
            _log.warning('Banana 偏暗一键修复计算失败：%s', _v0, exc_info=True)
            self.finished_fix.emit(self._paths, [], 0.0, str(_v0))

class AutoToneWorker(QThread):
    tone_ready = Signal(str, dict, str)

    def __init__(self, image_path: str, parent=None) -> None:
        super().__init__(parent)
        self._path = image_path

    def run(self) -> None:
        try:
            _v1, _ = cg.load_image_float32(self._path, max_edge=512)
            _v2 = cg.estimate_auto_tone(_v1)
            self.tone_ready.emit(self._path, _v2, '')
        except Exception as _v0:
            self.tone_ready.emit(self._path, {}, str(_v0))

class LargeFullResRenderWorker(QThread):
    full_frame_ready = Signal(int, str, QImage, QImage)

    def __init__(self, models_dir: Path, luts_dir: Path | None=None, parent=None) -> None:
        super().__init__(parent)
        self._models_dir = models_dir
        self._luts_dir = luts_dir or cg.default_luts_dir()
        self._cond = threading.Condition()
        self._pending_job: tuple | None = None
        self._latest_ticket_id: int = 0
        self._stop = False
        self._full_cache: collections.OrderedDict[str, np.ndarray] = collections.OrderedDict()

    def submit_job(self, ticket_id: int, image_path: str, record: cg.ImageGradeRecord | cg.ColorGradeParams, *, active_mask: np.ndarray | None=None, active_params: cg.ColorGradeParams | None=None, active_feather: float=0.0) -> None:
        _v2 = record.clone() if isinstance(record, cg.ImageGradeRecord) else cg.ImageGradeRecord(params=record.clone())
        _v1 = np.array(active_mask, dtype=np.uint8, copy=True) if cg.is_mask_non_empty(active_mask) else None
        _v0 = active_params.clone() if active_params is not None else None
        with self._cond:
            self._latest_ticket_id = int(ticket_id)
            self._pending_job = (int(ticket_id), image_path, _v2, _v1, _v0, float(active_feather))
            self._cond.notify()

    def clear_cache(self) -> None:
        with self._cond:
            self._full_cache.clear()

    def ensure_running(self) -> None:
        if self.isRunning():
            return
        self.wait(300)
        with self._cond:
            self._stop = False
        self.start()

    def shutdown(self) -> None:
        with self._cond:
            self._stop = True
            self._pending_job = None
            self._cond.notify_all()

    def _get_full_f32(self, image_path: str) -> np.ndarray:
        with self._cond:
            _v1 = self._full_cache.get(image_path)
            if _v1 is not None:
                self._full_cache.move_to_end(image_path)
                return _v1
        _v2, _v0 = cg.load_image_float32(image_path, max_edge=4096)
        with self._cond:
            self._full_cache[image_path] = _v2
            while len(self._full_cache) > 3:
                self._full_cache.popitem(last=False)
        return _v2

    def run(self) -> None:
        while True:
            with self._cond:
                while not self._stop and self._pending_job is None:
                    self._cond.wait(timeout=0.5)
                if self._stop:
                    return
                _v8 = self._pending_job
                self._pending_job = None
            if _v8 is None:
                continue
            _v12, _v7, _v11, _v2, _v3, _v1 = _v8
            try:
                _v9 = self._get_full_f32(_v7)
                with self._cond:
                    if self._stop or _v12 != self._latest_ticket_id:
                        continue
                _v5, _v0 = cg.render_graded_composite(_v9, _v11, active_mask=_v2, active_params=_v3, active_feather=_v1, models_dir=self._models_dir, luts_dir=self._luts_dir, image_dir=Path(_v7).parent, auto_download_awb=False)
                with self._cond:
                    if self._stop or _v12 != self._latest_ticket_id:
                        continue
                _v10 = _rgb_f32_to_qimage(_v9)
                _v6 = _rgb_f32_to_qimage(_v5)
                with self._cond:
                    if self._stop or _v12 != self._latest_ticket_id:
                        continue
                self.full_frame_ready.emit(_v12, _v7, _v10, _v6)
            except Exception as _v4:
                _log.debug('大图全尺寸后台渲染忽略异常 %s：%s', _v7, _v4, exc_info=True)

class BatchGradeExportWorker(QThread):
    progress_updated = Signal(int, int, str, str, str)
    export_finished = Signal(dict)

    def __init__(self, paths: list[str], records_map: dict[str, cg.ImageGradeRecord], *, output_dir: str, min_rating: int, exclude_rejected: bool, output_format: str, models_dir: Path, luts_dir: Path | None=None, parent=None) -> None:
        super().__init__(parent)
        self._paths = list(paths)
        self._records_map = {_v0: _v1.clone() for _v0, _v1 in records_map.items()}
        self._output_dir = output_dir
        self._min_rating = min_rating
        self._exclude_rejected = exclude_rejected
        self._output_format = output_format
        self._models_dir = models_dir
        self._luts_dir = luts_dir or cg.default_luts_dir()
        self.cancel_event = threading.Event()

    def request_cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:

        def _cb(idx: int, total: int, src: str, out: str, err: Exception | None) -> None:
            self.progress_updated.emit(idx, total, src, out, str(err) if err else '')
        _v0 = cg.export_graded_batch(self._paths, output_dir=self._output_dir or None, records_override=self._records_map, min_rating=self._min_rating, exclude_rejected=self._exclude_rejected, output_format=self._output_format, models_dir=self._models_dir, luts_dir=self._luts_dir, cancel_event=self.cancel_event, on_progress=_cb)
        self.export_finished.emit(_v0)

class BatchQaWorker(QThread):
    progress_updated = Signal(int, int, str)
    qa_finished = Signal(dict, str)

    def __init__(self, paths: list[str], *, reference_face_path: str='', custom_objects_query: str='', custom_object_vocab: dict[str, str] | None=None, models_dir: Path, luts_dir: Path | None=None, auto_download: bool=False, parent=None) -> None:
        super().__init__(parent)
        self._paths = list(paths)
        self._ref_face = str(reference_face_path or '').strip()
        self._obj_query = str(custom_objects_query or '').strip()
        self._obj_vocab = dict(custom_object_vocab) if custom_object_vocab else None
        self._models_dir = models_dir
        self._luts_dir = luts_dir or cg.default_luts_dir()
        self._auto_download = bool(auto_download)
        self.cancel_event = threading.Event()

    def request_cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            _v1 = iqa.evaluate_image_batch_qa(self._paths, reference_face_path=self._ref_face or None, custom_objects_query=self._obj_query, custom_object_vocab=self._obj_vocab, models_dir=self._models_dir, luts_dir=self._luts_dir, auto_download_models=self._auto_download, write_sidecar=True, cancel_event=self.cancel_event, on_progress=lambda cur, tot, msg: self.progress_updated.emit(cur, tot, msg))
            self.qa_finished.emit(_v1, '')
        except iqa.QaCancelledError:
            self.qa_finished.emit({'cancelled': True}, '')
        except Exception as _v0:
            _log.warning('后台批量质检打分失败：%s', _v0, exc_info=True)
            self.qa_finished.emit({}, str(_v0))

class ResettableLabel(QLabel):
    double_clicked = Signal()

    def __init__(self, text: str, parent=None) -> None:
        super().__init__(text, parent)
        self._init_ui()

    def _init_ui(self) -> None:
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip('双击此标签自动将该滑块恢复默认值')

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit()
        super().mouseDoubleClickEvent(event)

class HistogramWidget(QWidget):

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._hist: dict[str, list[float]] = {}
        self._init_ui()

    def _init_ui(self) -> None:
        self.setFixedHeight(94)
        self.setMinimumWidth(220)
        self.setToolTip('实时 32 位浮点 RGB 通道与感知亮度（白线）分布波形直方图')

    def set_histogram(self, hist: dict[str, list[float]]) -> None:
        self._hist = hist or {}
        self.update()

    def paintEvent(self, _event) -> None:
        _v15 = QPainter(self)
        _v15.setRenderHint(QPainter.RenderHint.Antialiasing)
        _v19 = self.rect().adjusted(1, 1, -1, -1)
        _v15.fillRect(_v19, QColor(22, 24, 30))
        _v15.setPen(QPen(QColor(58, 63, 76), 1))
        _v15.drawRoundedRect(QRectF(_v19), 6.0, 6.0)
        _v4 = QPen(QColor(255, 255, 255, 24), 1, Qt.PenStyle.DotLine)
        _v15.setPen(_v4)
        for _v3 in (0.25, 0.5, 0.75):
            _v5 = _v19.left() + _v19.width() * _v3
            _v15.drawLine(QPointF(_v5, _v19.top() + 4), QPointF(_v5, _v19.bottom() - 4))
        if not self._hist:
            _v15.setPen(QColor(135, 142, 158))
            _v15.drawText(_v19, Qt.AlignmentFlag.AlignCenter, '选择图片后实时渲染 RGB 直方图')
            return
        _v13, _v14 = (6.0, 8.0)
        _v23 = max(10.0, _v19.width() - 2 * _v13)
        _v6 = max(10.0, _v19.height() - 2 * _v14)
        _v0 = _v19.bottom() - _v14
        _v9 = _v19.left() + _v13
        _v1 = (('r', QColor(240, 78, 82, 95), QColor(252, 105, 108, 190)), ('g', QColor(72, 214, 118, 90), QColor(98, 235, 142, 185)), ('b', QColor(74, 148, 248, 95), QColor(105, 175, 255, 195)))
        for _v8, _v2, _v20 in _v1:
            _v22 = self._hist.get(_v8)
            if not _v22:
                continue
            _v12 = len(_v22)
            _v16 = QPainterPath()
            _v16.moveTo(_v9, _v0)
            for _v7, _v21 in enumerate(_v22):
                _v17 = _v9 + _v7 / float(max(1, _v12 - 1)) * _v23
                _v18 = _v0 - float(_v21) * _v6
                _v16.lineTo(_v17, _v18)
            _v16.lineTo(_v9 + _v23, _v0)
            _v16.closeSubpath()
            _v15.fillPath(_v16, _v2)
            _v15.setPen(QPen(_v20, 1.1))
            _v15.drawPath(_v16)
        _v11 = self._hist.get('luma')
        if _v11:
            _v12 = len(_v11)
            _v10 = QPainterPath()
            for _v7, _v21 in enumerate(_v11):
                _v17 = _v9 + _v7 / float(max(1, _v12 - 1)) * _v23
                _v18 = _v0 - float(_v21) * _v6
                if _v7 == 0:
                    _v10.moveTo(_v17, _v18)
                else:
                    _v10.lineTo(_v17, _v18)
            _v15.setPen(QPen(QColor(245, 247, 250, 175), 1.2))
            _v15.drawPath(_v10)

class BeforeAfterCanvas(QWidget):
    zoom_changed = Signal(float, bool)
    double_clicked = Signal()
    selection_changed = Signal(object, str)
    magic_wand_requested = Signal(int, int, str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._init_ui()

    def _init_ui(self) -> None:
        self._orig_pix: QPixmap | None = None
        self._graded_pix: QPixmap | None = None
        self._split_enabled: bool = True
        self._split_ratio: float = 0.5
        self._space_peeking: bool = False
        self._dragging_split: bool = False
        self._panning: bool = False
        self._press_pos = QPointF()
        self._last_mouse = QPointF()
        self._zoom: float = 1.0
        self._fit_mode: bool = True
        self._pan_offset = QPointF(0.0, 0.0)
        self._selection_tool: str = 'none'
        self._selection_mask: np.ndarray | None = None
        self._ant_contours: list[np.ndarray] = []
        self._ant_offset: float = 0.0
        self._dragging_shape: bool = False
        self._drag_op: str = 'replace'
        self._drag_start_img = QPointF()
        self._drag_curr_img = QPointF()
        self._lasso_pts: list[tuple[float, float]] = []
        self._poly_pts: list[tuple[float, float]] = []
        self._poly_op: str = 'replace'
        self._poly_hover_img = QPointF()
        self._ant_timer = QTimer(self)
        self._ant_timer.setInterval(85)
        self._ant_timer.timeout.connect(self._tick_marching_ants)
        self.setMinimumSize(360, 240)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setToolTip('双击画布打开大图模式窗口 · 选框/套索/魔棒支持 Shift 加选 / Alt 减选 · Ctrl+D 提交选区调色 · 按住空格瞬看原图 · 滚轮光标缩放 · 中键随时拖拽平移')

    @property
    def orig_pixmap(self) -> QPixmap | None:
        return self._orig_pix

    @property
    def graded_pixmap(self) -> QPixmap | None:
        return self._graded_pix

    @property
    def split_enabled(self) -> bool:
        return self._split_enabled

    @property
    def is_fit_mode(self) -> bool:
        return self._fit_mode

    @property
    def current_zoom(self) -> float:
        return self._zoom

    @property
    def selection_tool(self) -> str:
        return self._selection_tool

    @property
    def selection_mask(self) -> np.ndarray | None:
        return self._selection_mask

    @property
    def ant_contours(self) -> list[np.ndarray]:
        return list(self._ant_contours)

    @property
    def is_marching_ants_active(self) -> bool:
        return self._ant_timer.isActive() and bool(self._ant_contours)

    def image_pixel_size(self) -> tuple[int, int]:
        if self._graded_pix is None or self._graded_pix.isNull():
            return (0, 0)
        return (int(self._graded_pix.height()), int(self._graded_pix.width()))

    def set_selection_tool(self, tool_name: str) -> None:
        _v0 = {'none', 'rect', 'ellipse', 'lasso', 'poly', 'wand'}
        self._selection_tool = tool_name if tool_name in _v0 else 'none'
        self._cancel_in_progress_drawing()
        self._refresh_idle_cursor()
        self.update()

    def _cancel_in_progress_drawing(self) -> None:
        self._dragging_shape = False
        self._lasso_pts.clear()
        self._poly_pts.clear()

    def set_selection_mask(self, mask: np.ndarray | None, *, emit_signal: bool=True, op: str='programmatic') -> None:
        if cg.is_mask_non_empty(mask):
            _v0 = np.where(np.asarray(mask) > 127, 255, 0).astype(np.uint8)
            self._selection_mask = _v0
            self._ant_contours = cg.extract_selection_contours(_v0)
            if self._ant_contours and (not self._ant_timer.isActive()):
                self._ant_timer.start()
        else:
            self._selection_mask = None
            self._ant_contours = []
            self._ant_timer.stop()
        self.update()
        if emit_signal:
            self.selection_changed.emit(self._selection_mask, op)

    def clear_selection(self, *, emit_signal: bool=True) -> None:
        self._cancel_in_progress_drawing()
        self.set_selection_mask(None, emit_signal=emit_signal, op='clear')

    def _tick_marching_ants(self) -> None:
        if not self._ant_contours:
            self._ant_timer.stop()
            return
        self._ant_offset = (self._ant_offset + 1.6) % 10.0
        self.update()

    @staticmethod
    def _resolve_modifier_op(modifiers: Qt.KeyboardModifier) -> str:
        _v1 = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        _v0 = bool(modifiers & Qt.KeyboardModifier.AltModifier)
        if _v1 and _v0:
            return 'intersect'
        if _v1:
            return 'add'
        if _v0:
            return 'subtract'
        return 'replace'

    def _widget_to_image_xy(self, pos: QPointF, *, clamp_to_bounds: bool=True) -> tuple[float, float] | None:
        _v0 = self._target_rect()
        _v1, _v2 = self.image_pixel_size()
        if _v0.isEmpty() or _v1 <= 0 or _v2 <= 0:
            return None
        _v3 = (pos.x() - _v0.left()) / max(1e-06, _v0.width()) * float(_v2)
        _v4 = (pos.y() - _v0.top()) / max(1e-06, _v0.height()) * float(_v1)
        if clamp_to_bounds:
            _v3 = max(0.0, min(float(_v2), _v3))
            _v4 = max(0.0, min(float(_v1), _v4))
        return (_v3, _v4)

    @staticmethod
    def _image_to_widget_pt(ix: float, iy: float, dest: QRectF, iw: int, ih: int) -> QPointF:
        _v0 = dest.left() + float(ix) / float(max(1, iw)) * dest.width()
        _v1 = dest.top() + float(iy) / float(max(1, ih)) * dest.height()
        return QPointF(_v0, _v1)

    def set_split_enabled(self, enabled: bool) -> None:
        self._split_enabled = bool(enabled)
        self.update()

    def set_space_peeking(self, peeking: bool) -> None:
        if self._space_peeking != bool(peeking):
            self._space_peeking = bool(peeking)
            self.update()

    def clear_images(self) -> None:
        self._orig_pix = None
        self._graded_pix = None
        self.clear_selection(emit_signal=False)
        self.update()

    def _compute_fit_scale(self) -> float:
        if self._graded_pix is None or self._graded_pix.isNull():
            return 1.0
        _v1 = max(1.0, float(self._graded_pix.width()))
        _v0 = max(1.0, float(self._graded_pix.height()))
        _v3 = max(16.0, float(self.width()) - 20.0)
        _v2 = max(16.0, float(self.height()) - 20.0)
        return min(_v3 / _v1, _v2 / _v0)

    def set_images(self, orig_img: QImage, graded_img: QImage, *, reset_view: bool=False) -> None:
        self._orig_pix = QPixmap.fromImage(orig_img) if not orig_img.isNull() else None
        self._graded_pix = QPixmap.fromImage(graded_img) if not graded_img.isNull() else None
        if reset_view:
            self._fit_mode = True
            self._pan_offset = QPointF(0.0, 0.0)
        if self._fit_mode:
            self._zoom = self._compute_fit_scale()
        self.zoom_changed.emit(self._zoom, self._fit_mode)
        self.update()

    def zoom_to_fit(self) -> None:
        self._fit_mode = True
        self._pan_offset = QPointF(0.0, 0.0)
        self._zoom = self._compute_fit_scale()
        self.zoom_changed.emit(self._zoom, True)
        self.update()

    def reset_fit(self) -> None:
        self.zoom_to_fit()

    def zoom_to_100(self) -> None:
        self._fit_mode = False
        self._zoom = 1.0
        self._pan_offset = QPointF(0.0, 0.0)
        self.zoom_changed.emit(self._zoom, False)
        self.update()

    def set_zoom_factor(self, factor: float, *, anchor: QPointF | None=None) -> None:
        if self._graded_pix is None or self._graded_pix.isNull():
            return
        _v2 = self._compute_fit_scale() if self._fit_mode else self._zoom
        _v1 = max(0.1, min(8.0, float(factor)))
        if anchor is not None and _v2 > 1e-06:
            _v0 = QPointF(self.width() * 0.5, self.height() * 0.5)
            _v4 = anchor - (_v0 + self._pan_offset)
            _v3 = _v1 / _v2
            self._pan_offset = anchor - _v0 - _v4 * _v3
        self._fit_mode = False
        self._zoom = _v1
        self.zoom_changed.emit(self._zoom, False)
        self.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._fit_mode and self._graded_pix is not None and (not self._graded_pix.isNull()):
            self._zoom = self._compute_fit_scale()
            self.zoom_changed.emit(self._zoom, True)

    def _target_rect(self) -> QRectF:
        if self._graded_pix is None or self._graded_pix.isNull():
            return QRectF()
        _v5 = float(self._graded_pix.width())
        _v4 = float(self._graded_pix.height())
        if self._fit_mode:
            _v6 = self._compute_fit_scale()
            self._zoom = _v6
        else:
            _v6 = self._zoom
        _v3 = _v5 * _v6
        _v2 = _v4 * _v6
        _v0 = self.width() * 0.5 + self._pan_offset.x()
        _v1 = self.height() * 0.5 + self._pan_offset.y()
        return QRectF(_v0 - _v3 * 0.5, _v1 - _v2 * 0.5, _v3, _v2)

    def _split_x_on_widget(self, img_rect: QRectF) -> float:
        return img_rect.left() + img_rect.width() * self._split_ratio

    def paintEvent(self, _event) -> None:
        _v5 = QPainter(self)
        _v5.setRenderHint(QPainter.RenderHint.Antialiasing)
        _v5.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        _v5.fillRect(self.rect(), QColor(26, 28, 34))
        if self._graded_pix is None or self._graded_pix.isNull():
            _v5.setPen(QColor(150, 156, 172))
            _v5.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, '拖入图片/文件夹或从图库右键送入，即可开启 32 位浮点非破坏性调色')
            return
        _v0 = self._target_rect()
        _v7 = QRectF(0, 0, self._graded_pix.width(), self._graded_pix.height())
        if self._space_peeking and self._orig_pix is not None:
            _v5.drawPixmap(_v0, self._orig_pix, _v7)
            self._draw_badge(_v5, QPointF(_v0.left() + 12, _v0.top() + 12), '按住空格：原图预览')
        elif not self._split_enabled or self._orig_pix is None:
            _v5.drawPixmap(_v0, self._graded_pix, _v7)
        else:
            _v6 = self._split_x_on_widget(_v0)
            _v5.drawPixmap(_v0, self._graded_pix, _v7)
            _v5.save()
            _v5.setClipRect(QRectF(0, 0, _v6, self.height()))
            _v5.drawPixmap(_v0, self._orig_pix, _v7)
            _v5.restore()
            _v4 = QPen(QColor(255, 255, 255, 220), 1.8)
            _v5.setPen(_v4)
            _v5.drawLine(QPointF(_v6, _v0.top()), QPointF(_v6, _v0.bottom()))
            _v3 = max(_v0.top() + 24.0, min(_v0.bottom() - 24.0, self.height() * 0.5))
            _v2 = QRectF(_v6 - 14.0, _v3 - 14.0, 28.0, 28.0)
            _v5.setBrush(QColor(20, 22, 28, 210))
            _v5.setPen(QPen(QColor(255, 255, 255, 235), 1.6))
            _v5.drawEllipse(_v2)
            _v1 = QFont(self.font())
            _v1.setBold(True)
            _v5.setFont(_v1)
            _v5.drawText(_v2, Qt.AlignmentFlag.AlignCenter, '◀▶')
            if _v6 - _v0.left() > 86:
                self._draw_badge(_v5, QPointF(_v0.left() + 10, _v0.top() + 10), '原图 BEFORE')
            if _v0.right() - _v6 > 96:
                self._draw_badge(_v5, QPointF(_v0.right() - 104, _v0.top() + 10), '调色后 AFTER')
        self._draw_selection_overlay(_v5, _v0)

    def _draw_marching_ants_path(self, painter: QPainter, path: QPainterPath) -> None:
        _v0 = QPen(QColor(15, 17, 22, 238), 1.65, Qt.PenStyle.CustomDashLine)
        _v0.setDashPattern([5.0, 5.0])
        _v0.setDashOffset(self._ant_offset)
        _v1 = QPen(QColor(255, 255, 255, 248), 1.65, Qt.PenStyle.CustomDashLine)
        _v1.setDashPattern([5.0, 5.0])
        _v1.setDashOffset((self._ant_offset + 5.0) % 10.0)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(_v0)
        painter.drawPath(path)
        painter.setPen(_v1)
        painter.drawPath(path)

    def _draw_selection_overlay(self, painter: QPainter, dest: QRectF) -> None:
        _v5, _v6 = self.image_pixel_size()
        if dest.isEmpty() or _v5 <= 0 or _v6 <= 0:
            return
        _v9 = self._selection_mask.shape[0] if self._selection_mask is not None else _v5
        _v10 = self._selection_mask.shape[1] if self._selection_mask is not None else _v6
        if self._ant_contours:
            _v0 = QPainterPath()
            for _v2 in self._ant_contours:
                if len(_v2) < 2:
                    continue
                _v11 = self._image_to_widget_pt(float(_v2[0][0]) + 0.5, float(_v2[0][1]) + 0.5, dest, _v10, _v9)
                _v0.moveTo(_v11)
                for _v14 in _v2[1:]:
                    _v0.lineTo(self._image_to_widget_pt(float(_v14[0]) + 0.5, float(_v14[1]) + 0.5, dest, _v10, _v9))
                _v0.closeSubpath()
            self._draw_marching_ants_path(painter, _v0)
        if self._dragging_shape and self._selection_tool in ('rect', 'ellipse'):
            _v12 = self._image_to_widget_pt(self._drag_start_img.x(), self._drag_start_img.y(), dest, _v6, _v5)
            _v13 = self._image_to_widget_pt(self._drag_curr_img.x(), self._drag_curr_img.y(), dest, _v6, _v5)
            _v1 = QRectF(_v12, _v13).normalized()
            _v3 = QPainterPath()
            if self._selection_tool == 'ellipse':
                _v3.addEllipse(_v1)
            else:
                _v3.addRect(_v1)
            self._draw_marching_ants_path(painter, _v3)
        elif self._dragging_shape and self._selection_tool == 'lasso' and (len(self._lasso_pts) >= 2):
            _v3 = QPainterPath()
            _v4 = self._image_to_widget_pt(self._lasso_pts[0][0], self._lasso_pts[0][1], dest, _v6, _v5)
            _v3.moveTo(_v4)
            for _v7, _v8 in self._lasso_pts[1:]:
                _v3.lineTo(self._image_to_widget_pt(_v7, _v8, dest, _v6, _v5))
            self._draw_marching_ants_path(painter, _v3)
        elif self._selection_tool == 'poly' and self._poly_pts:
            _v3 = QPainterPath()
            _v11 = self._image_to_widget_pt(self._poly_pts[0][0], self._poly_pts[0][1], dest, _v6, _v5)
            _v3.moveTo(_v11)
            for _v15, _v16 in self._poly_pts[1:]:
                _v3.lineTo(self._image_to_widget_pt(_v15, _v16, dest, _v6, _v5))
            _v3.lineTo(self._image_to_widget_pt(self._poly_hover_img.x(), self._poly_hover_img.y(), dest, _v6, _v5))
            self._draw_marching_ants_path(painter, _v3)
            painter.save()
            painter.setPen(QPen(QColor(72, 214, 255, 240), 1.6))
            painter.setBrush(QColor(20, 24, 32, 200))
            painter.drawEllipse(_v11, 4.5, 4.5)
            painter.restore()

    @staticmethod
    def _draw_badge(painter: QPainter, pos: QPointF, text: str) -> None:
        _v0 = QRectF(pos.x(), pos.y(), 96.0, 24.0)
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(15, 17, 22, 175))
        painter.drawRoundedRect(_v0, 5.0, 5.0)
        painter.setPen(QColor(238, 242, 248))
        painter.drawText(_v0, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()

    def _refresh_idle_cursor(self, pos: QPointF | None=None) -> None:
        _v0 = self._target_rect()
        if not _v0.isEmpty() and pos is not None:
            _v1 = self._split_enabled and abs(pos.x() - self._split_x_on_widget(_v0)) <= 15.0 and (_v0.top() - 12.0 <= pos.y() <= _v0.bottom() + 12.0)
            if _v1:
                self.setCursor(Qt.CursorShape.SplitHCursor)
                return
        if self._selection_tool != 'none':
            self.setCursor(Qt.CursorShape.CrossCursor)
        elif not _v0.isEmpty() and (pos is None or _v0.contains(pos)):
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def _finalize_polygon_selection(self) -> bool:
        _v1, _v2 = self.image_pixel_size()
        if len(self._poly_pts) < 3 or _v1 <= 0 or _v2 <= 0:
            self._poly_pts.clear()
            self.update()
            return False
        _v3 = cg.build_polygon_mask(_v1, _v2, self._poly_pts)
        _v0 = cg.combine_selection_masks(self._selection_mask, _v3, self._poly_op)
        _v4 = self._poly_op
        self._poly_pts.clear()
        self.set_selection_mask(_v0, emit_signal=True, op=_v4)
        return True

    def keyPressEvent(self, event) -> None:
        if self._selection_tool == 'poly' and self._poly_pts:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._finalize_polygon_selection()
                event.accept()
                return
            if event.key() == Qt.Key.Key_Escape:
                self._poly_pts.clear()
                self.update()
                event.accept()
                return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        self.setFocus()
        _v9 = event.position()
        _v0 = self._target_rect()
        if event.button() == Qt.MouseButton.MiddleButton and (not _v0.isEmpty()):
            self._panning = True
            self._press_pos = _v9
            self._last_mouse = _v9
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if event.button() == Qt.MouseButton.LeftButton and (not _v0.isEmpty()):
            _v7 = self._split_enabled and abs(_v9.x() - self._split_x_on_widget(_v0)) <= 15.0 and (_v0.top() - 12.0 <= _v9.y() <= _v0.bottom() + 12.0)
            if _v7:
                self._dragging_split = True
                self.setCursor(Qt.CursorShape.SplitHCursor)
                return
            if self._selection_tool == 'none':
                self._panning = True
                self._press_pos = _v9
                self._last_mouse = _v9
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                return
            _v3 = self._widget_to_image_xy(_v9, clamp_to_bounds=True)
            if _v3 is None:
                return
            _v8 = self._resolve_modifier_op(event.modifiers())
            if self._selection_tool in ('rect', 'ellipse'):
                self._dragging_shape = True
                self._drag_op = _v8
                self._drag_start_img = QPointF(_v3[0], _v3[1])
                self._drag_curr_img = QPointF(_v3[0], _v3[1])
                self.update()
                return
            if self._selection_tool == 'lasso':
                self._dragging_shape = True
                self._drag_op = _v8
                self._lasso_pts = [_v3]
                self.update()
                return
            if self._selection_tool == 'poly':
                _v2, _v4 = self.image_pixel_size()
                if not self._poly_pts:
                    self._poly_op = _v8
                    self._poly_pts = [_v3]
                    self._poly_hover_img = QPointF(_v3[0], _v3[1])
                else:
                    _v1 = self._image_to_widget_pt(self._poly_pts[0][0], self._poly_pts[0][1], _v0, _v4, _v2)
                    if len(self._poly_pts) >= 3 and (_v9 - _v1).manhattanLength() <= 12.0:
                        self._finalize_polygon_selection()
                        return
                    self._poly_pts.append(_v3)
                self.update()
                return
            if self._selection_tool == 'wand':
                _v2, _v4 = self.image_pixel_size()
                _v5 = max(0, min(_v4 - 1, int(_v3[0])))
                _v6 = max(0, min(_v2 - 1, int(_v3[1])))
                self.magic_wand_requested.emit(_v5, _v6, _v8)
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        _v6 = event.position()
        _v1 = self._target_rect()
        if self._dragging_split and (not _v1.isEmpty()):
            self._split_ratio = max(0.02, min(0.98, (_v6.x() - _v1.left()) / max(1.0, _v1.width())))
            self.update()
            return
        if self._panning and (not _v1.isEmpty()):
            if self._fit_mode:
                _v5 = (_v6 - self._press_pos).manhattanLength()
                if _v5 < 3.0:
                    return
                self._zoom = self._compute_fit_scale()
                self._fit_mode = False
                self.zoom_changed.emit(self._zoom, False)
            _v0 = _v6 - self._last_mouse
            self._last_mouse = _v6
            self._pan_offset += _v0
            self.update()
            return
        if self._dragging_shape and (not _v1.isEmpty()):
            _v2 = self._widget_to_image_xy(_v6, clamp_to_bounds=True)
            if _v2 is not None:
                if self._selection_tool in ('rect', 'ellipse'):
                    self._drag_curr_img = QPointF(_v2[0], _v2[1])
                elif self._selection_tool == 'lasso':
                    _v3, _v4 = self._lasso_pts[-1]
                    if abs(_v2[0] - _v3) + abs(_v2[1] - _v4) >= 1.5:
                        self._lasso_pts.append(_v2)
                self.update()
            return
        if self._selection_tool == 'poly' and self._poly_pts and (not _v1.isEmpty()):
            _v2 = self._widget_to_image_xy(_v6, clamp_to_bounds=True)
            if _v2 is not None:
                self._poly_hover_img = QPointF(_v2[0], _v2[1])
                self.update()
        self._refresh_idle_cursor(_v6)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging_shape and event.button() == Qt.MouseButton.LeftButton:
            self._dragging_shape = False
            _v2, _v3 = self.image_pixel_size()
            if _v2 > 0 and _v3 > 0:
                if self._selection_tool in ('rect', 'ellipse'):
                    _v5, _v7 = (self._drag_start_img.x(), self._drag_start_img.y())
                    _v6, _v8 = (self._drag_curr_img.x(), self._drag_curr_img.y())
                    if abs(_v6 - _v5) >= 2.0 and abs(_v8 - _v7) >= 2.0:
                        _v0 = cg.build_ellipse_mask if self._selection_tool == 'ellipse' else cg.build_rect_mask
                        _v4 = _v0(_v2, _v3, _v5, _v7, _v6, _v8)
                        _v1 = cg.combine_selection_masks(self._selection_mask, _v4, self._drag_op)
                        self.set_selection_mask(_v1, emit_signal=True, op=self._drag_op)
                    elif self._drag_op == 'replace':
                        self.clear_selection(emit_signal=True)
                elif self._selection_tool == 'lasso':
                    if len(self._lasso_pts) >= 3:
                        _v4 = cg.build_polygon_mask(_v2, _v3, self._lasso_pts)
                        _v1 = cg.combine_selection_masks(self._selection_mask, _v4, self._drag_op)
                        self._lasso_pts.clear()
                        self.set_selection_mask(_v1, emit_signal=True, op=self._drag_op)
                    else:
                        self._lasso_pts.clear()
                        if self._drag_op == 'replace':
                            self.clear_selection(emit_signal=True)
            self.update()
        self._dragging_split = False
        self._panning = False
        self._refresh_idle_cursor(event.position())
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if self._selection_tool == 'poly' and self._poly_pts:
                self._finalize_polygon_selection()
                event.accept()
                return
            if self._selection_tool == 'none' and self._graded_pix is not None and (not self._graded_pix.isNull()):
                self.double_clicked.emit()
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event) -> None:
        if self._graded_pix is None or self._graded_pix.isNull():
            return
        _v0 = event.angleDelta().y()
        if _v0 == 0:
            return
        _v1 = self._compute_fit_scale() if self._fit_mode else self._zoom
        _v2 = 1.15 if _v0 > 0 else 1.0 / 1.15
        self.set_zoom_factor(_v1 * _v2, anchor=event.position())

class HslColorDotButton(QPushButton):

    def __init__(self, band_key: str, label_cn: str, hex_color: str, parent=None) -> None:
        super().__init__(parent)
        self._band_key = band_key
        self._label_cn = label_cn
        self._dot_color = QColor(hex_color)
        self._has_adjustment: bool = False
        self._init_ui()

    def _init_ui(self) -> None:
        self.setCheckable(True)
        self.setFixedSize(32, 32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(f'切换精修【{self._label_cn}】色域的局部色相 (H)、饱和度 (S) 与明度 (L)')

    def set_has_adjustment(self, active: bool) -> None:
        if self._has_adjustment != bool(active):
            self._has_adjustment = bool(active)
            self.update()

    def paintEvent(self, _event) -> None:
        _v4 = QPainter(self)
        _v4.setRenderHint(QPainter.RenderHint.Antialiasing)
        _v1 = self.width() * 0.5
        _v2 = self.height() * 0.5
        _v0 = self.isChecked()
        _v3 = self.underMouse()
        if _v0:
            _v4.setPen(QPen(QColor(250, 252, 255, 240), 2.2))
            _v4.setBrush(QColor(255, 255, 255, 28))
            _v4.drawEllipse(QPointF(_v1, _v2), 13.5, 13.5)
        elif _v3:
            _v4.setPen(QPen(QColor(220, 226, 238, 135), 1.3))
            _v4.setBrush(Qt.BrushStyle.NoBrush)
            _v4.drawEllipse(QPointF(_v1, _v2), 13.0, 13.0)
        _v5 = 9.6 if _v0 else 8.8
        _v4.setPen(QPen(QColor(18, 20, 26, 150), 1.0))
        _v4.setBrush(self._dot_color)
        _v4.drawEllipse(QPointF(_v1, _v2), _v5, _v5)
        if self._has_adjustment:
            _v4.setPen(QPen(QColor(22, 24, 30, 220), 1.0))
            _v4.setBrush(QColor(255, 255, 255, 245))
            _v4.drawEllipse(QPointF(_v1 + 8.5, _v2 - 8.5), 3.1, 3.1)

class PsColorWheelWidget(QWidget):
    interaction_started = Signal()
    color_picked = Signal(float, float)
    interaction_finished = Signal()

    def __init__(self, diameter: int=144, parent=None) -> None:
        super().__init__(parent)
        self._diameter = int(diameter)
        self._hue_deg: float = 0.0
        self._sat_pct: float = 80.0
        self._range_deg: float = 30.0
        self._dragging: bool = False
        self._wheel_img: QImage | None = None
        self._init_ui()

    def _init_ui(self) -> None:
        self.setFixedSize(self._diameter, self._diameter)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setToolTip('PS 360° 连续色环圆盘：左键点击或圆周拖拽选取 0°~360° 任意精确颜色；\n外圈扇形亮弧直观显示当前「色域容差宽度」锁定的颜色范围')
        self._wheel_img = self._build_wheel_image(self._diameter)

    @staticmethod
    def _build_wheel_image(size: int) -> QImage:
        _v13 = 10.0
        _v16 = max(16.0, size * 0.5 - _v13)
        _v24, _v23 = np.mgrid[0:size, 0:size].astype(np.float32)
        _v5 = (size - 1) * 0.5
        _v6 = (size - 1) * 0.5
        _v8 = _v23 - _v5
        _v9 = _v6 - _v24
        _v7 = np.sqrt(_v8 * _v8 + _v9 * _v9)
        _v20 = np.clip(_v7 / _v16, 0.0, 1.0)
        _v2 = (np.degrees(np.arctan2(_v9, _v8)) + 360.0) % 360.0
        _v11 = _v2 / 60.0 % 6.0
        _v4 = _v20
        _v22 = _v4 * (1.0 - np.abs(_v11 % 2.0 - 1.0))
        _v12 = 1.0 - _v4
        _v21 = np.floor(_v11).astype(np.int32)
        _v15 = np.select([_v21 == 0, _v21 == 1, _v21 == 2, _v21 == 3, _v21 == 4], [_v4, _v22, 0.0, 0.0, _v22], default=_v4)
        _v10 = np.select([_v21 == 0, _v21 == 1, _v21 == 2, _v21 == 3, _v21 == 4], [_v22, _v4, _v4, _v22, 0.0], default=0.0)
        _v3 = np.select([_v21 == 0, _v21 == 1, _v21 == 2, _v21 == 3, _v21 == 4], [0.0, 0.0, _v22, _v4, _v4], default=_v22)
        _v17 = np.clip(np.dstack([_v15 + _v12, _v10 + _v12, _v3 + _v12]) * 255.0, 0, 255).astype(np.uint8)
        _v0 = np.clip((_v16 + 0.8 - _v7) / 1.2, 0.0, 1.0)
        _v1 = (_v0 * 255.0).astype(np.uint8)
        _v18 = np.dstack([_v17, _v1])
        _v19 = np.ascontiguousarray(_v18)
        _v14 = QImage(_v19.data, size, size, size * 4, QImage.Format.Format_RGBA8888)
        return _v14.copy()

    def set_state(self, hue_deg: float, sat_pct: float=80.0, range_deg: float=30.0) -> None:
        _v0 = float(hue_deg) % 360.0
        _v2 = max(0.0, min(100.0, float(sat_pct)))
        _v1 = max(8.0, min(120.0, float(range_deg)))
        if abs(_v0 - self._hue_deg) > 0.05 or abs(_v2 - self._sat_pct) > 0.05 or abs(_v1 - self._range_deg) > 0.05:
            self._hue_deg = _v0
            self._sat_pct = _v2
            self._range_deg = _v1
            self.update()

    def current_qcolor(self) -> QColor:
        return QColor.fromHsvF(self._hue_deg % 360.0 / 360.0, max(0.0, min(1.0, self._sat_pct / 100.0)), 1.0)

    def _pick_at_pos(self, pos: QPointF) -> None:
        _v0 = (self._diameter - 1) * 0.5
        _v1 = (self._diameter - 1) * 0.5
        _v6 = max(16.0, self._diameter * 0.5 - 10.0)
        _v3 = float(pos.x()) - _v0
        _v4 = _v1 - float(pos.y())
        _v2 = math.hypot(_v3, _v4)
        _v5 = (math.degrees(math.atan2(_v4, _v3)) + 360.0) % 360.0
        _v7 = max(5.0, min(100.0, _v2 / _v6 * 100.0))
        self._hue_deg = round(_v5, 1)
        self._sat_pct = round(_v7, 1)
        self.update()
        self.color_picked.emit(self._hue_deg, self._sat_pct)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self.interaction_started.emit()
            self._pick_at_pos(event.position())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            self._pick_at_pos(event.position())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self.interaction_finished.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:
        _v4 = QPainter(self)
        _v4.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._wheel_img is not None:
            _v4.drawImage(0, 0, self._wheel_img)
        _v2 = (self._diameter - 1) * 0.5
        _v3 = (self._diameter - 1) * 0.5
        _v9 = max(16.0, self._diameter * 0.5 - 10.0)
        _v0 = _v9 + 4.5
        _v1 = QRectF(_v2 - _v0, _v3 - _v0, _v0 * 2.0, _v0 * 2.0)
        _v11 = int(round((self._hue_deg - self._range_deg) * 16.0))
        _v10 = int(round(self._range_deg * 2.0 * 16.0))
        _v4.setPen(QPen(QColor(255, 255, 255, 225), 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        _v4.drawArc(_v1, _v11, _v10)
        _v8 = math.radians(self._hue_deg)
        _v7 = self._sat_pct / 100.0 * _v9
        _v5 = _v2 + math.cos(_v8) * _v7
        _v6 = _v3 - math.sin(_v8) * _v7
        _v4.setPen(QPen(QColor(15, 18, 24, 230), 2.6))
        _v4.setBrush(Qt.BrushStyle.NoBrush)
        _v4.drawEllipse(QPointF(_v5, _v6), 6.2, 6.2)
        _v4.setPen(QPen(QColor(255, 255, 255, 250), 1.6))
        _v4.drawEllipse(QPointF(_v5, _v6), 5.2, 5.2)
LEVEL_CHANNEL_META: dict[str, tuple[str, str, QColor, QColor]] = {'rgb': ('RGB', 'luma', QColor(225, 230, 240, 110), QColor(245, 247, 252, 235)), 'r': ('红(R)', 'r', QColor(240, 78, 82, 115), QColor(255, 98, 102, 240)), 'g': ('绿(G)', 'g', QColor(72, 214, 118, 115), QColor(98, 238, 142, 240)), 'b': ('蓝(B)', 'b', QColor(74, 148, 248, 120), QColor(105, 178, 255, 245))}

class _LevelsTrackCanvas(QWidget):
    drag_started = Signal()
    values_updated = Signal(dict)
    drag_finished = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._init_ui()

    def _init_ui(self) -> None:
        self._channel: str = 'rgb'
        self._hist_bins: list[float] = []
        self._cfg: dict[str, float] = cg.default_single_level_channel()
        self._active_handle: str = ''
        self.setFixedHeight(138)
        self.setMinimumWidth(200)
        self.setMouseTracking(True)
        self.setToolTip('拖动上方黑/灰/白三角调节输入色阶与 Gamma（灰三角按对数比例自动联动）· 拖动下方渐变条黑白三角调节输出色阶（拉高输出黑场可营造胶片哑光褪色质感）· 双击任意三角单独归零')

    def set_state(self, channel: str, ch_cfg: dict[str, float], hist_bins: list[float]) -> None:
        self._channel = channel if channel in LEVEL_CHANNEL_META else 'rgb'
        self._cfg = dict(ch_cfg)
        self._hist_bins = list(hist_bins or [])
        self.update()

    def _track_bounds(self) -> tuple[float, float, float]:
        _v1 = 11.0
        _v0 = _v1
        _v2 = max(_v0 + 40.0, float(self.width()) - _v1)
        return (_v0, _v2, _v2 - _v0)

    @staticmethod
    def gamma_to_ratio(gamma: float) -> float:
        _v0 = max(0.2, min(3.0, float(gamma)))
        return float(0.5 ** _v0)

    @staticmethod
    def ratio_to_gamma(frac: float) -> float:
        _v0 = max(0.5 ** 3.0, min(0.5 ** 0.2, float(frac)))
        _v1 = math.log(_v0) / math.log(0.5)
        return round(max(0.2, min(3.0, _v1)), 2)

    def _handle_positions(self) -> dict[str, tuple[float, float]]:
        _v4, _v0, _v7 = self._track_bounds()
        _v2 = float(self._cfg.get('in_black', 0.0))
        _v3 = float(self._cfg.get('in_white', 255.0))
        _v1 = float(self._cfg.get('gamma', 1.0))
        _v5 = float(self._cfg.get('out_black', 0.0))
        _v6 = float(self._cfg.get('out_white', 255.0))
        _v10 = _v4 + _v2 / 255.0 * _v7
        _v12 = _v4 + _v3 / 255.0 * _v7
        _v11 = _v10 + self.gamma_to_ratio(_v1) * max(1.0, _v12 - _v10)
        _v8 = _v4 + _v5 / 255.0 * _v7
        _v9 = _v4 + _v6 / 255.0 * _v7
        return {'in_black': (_v10, 75.0), 'gamma': (_v11, 75.0), 'in_white': (_v12, 75.0), 'out_black': (_v8, 119.0), 'out_white': (_v9, 119.0)}

    @staticmethod
    def _draw_triangle_handle(painter: QPainter, tip_x: float, tip_y: float, fill: QColor, stroke: QColor, highlighted: bool=False) -> None:
        _v1 = 6.4 if highlighted else 5.8
        _v0 = 11.2 if highlighted else 10.2
        _v2 = QPolygonF([QPointF(tip_x, tip_y), QPointF(tip_x - _v1, tip_y + _v0), QPointF(tip_x + _v1, tip_y + _v0)])
        painter.setPen(QPen(stroke, 1.6 if highlighted else 1.2))
        painter.setBrush(fill)
        painter.drawPolygon(_v2)

    def paintEvent(self, _event) -> None:
        _v16 = QPainter(self)
        _v16.setRenderHint(QPainter.RenderHint.Antialiasing)
        _v13, _v21, _v22 = self._track_bounds()
        _v1, _v0, _v4, _v23 = LEVEL_CHANNEL_META[self._channel]
        _v10 = QRectF(_v13, 4.0, _v22, 70.0)
        _v16.fillRect(_v10, QColor(19, 21, 27))
        _v16.setPen(QPen(QColor(58, 64, 78), 1.0))
        _v16.drawRect(_v10)
        for _v5 in (0.25, 0.5, 0.75):
            _v8 = _v13 + _v22 * _v5
            _v16.setPen(QPen(QColor(255, 255, 255, 18), 1.0, Qt.PenStyle.DotLine))
            _v16.drawLine(QPointF(_v8, _v10.top() + 2), QPointF(_v8, _v10.bottom() - 2))
        if self._hist_bins:
            _v15 = len(self._hist_bins)
            _v2 = _v10.bottom() - 1.0
            _v24 = _v10.height() - 5.0
            _v17 = QPainterPath()
            _v17.moveTo(_v13, _v2)
            for _v12, _v25 in enumerate(self._hist_bins):
                _v19 = _v13 + _v12 / float(max(1, _v15 - 1)) * _v22
                _v20 = _v2 - max(0.0, min(1.0, float(_v25))) * _v24
                _v17.lineTo(_v19, _v20)
            _v17.lineTo(_v21, _v2)
            _v17.closeSubpath()
            _v16.fillPath(_v17, _v4)
            _v16.setPen(QPen(_v23, 1.1))
            _v16.drawPath(_v17)
        _v18 = self._handle_positions()
        for _v9, _v14 in (('in_black', QColor(255, 255, 255, 75)), ('gamma', QColor(200, 210, 225, 45)), ('in_white', QColor(255, 255, 255, 95))):
            _v11 = _v18[_v9][0]
            _v16.setPen(QPen(_v14, 1.0, Qt.PenStyle.DashLine))
            _v16.drawLine(QPointF(_v11, _v10.top() + 1), QPointF(_v11, _v10.bottom()))
        _v16.setPen(QPen(QColor(82, 90, 108), 1.2))
        _v16.drawLine(QPointF(_v13, 75.0), QPointF(_v21, 75.0))
        self._draw_triangle_handle(_v16, *_v18['in_black'], QColor(14, 16, 22), QColor(235, 240, 248), self._active_handle == 'in_black')
        self._draw_triangle_handle(_v16, *_v18['gamma'], QColor(136, 144, 158), QColor(242, 246, 252), self._active_handle == 'gamma')
        self._draw_triangle_handle(_v16, *_v18['in_white'], QColor(246, 248, 252), QColor(22, 25, 32), self._active_handle == 'in_white')
        _v7 = QRectF(_v13, 105.0, _v22, 13.0)
        _v6 = QLinearGradient(_v13, 0.0, _v21, 0.0)
        _v6.setColorAt(0.0, QColor(0, 0, 0))
        _v3 = {'rgb': QColor(250, 252, 255), 'r': QColor(250, 72, 76), 'g': QColor(72, 232, 118), 'b': QColor(78, 152, 255)}
        _v6.setColorAt(1.0, _v3[self._channel])
        _v16.fillRect(_v7, _v6)
        _v16.setPen(QPen(QColor(68, 74, 90), 1.0))
        _v16.drawRect(_v7)
        self._draw_triangle_handle(_v16, *_v18['out_black'], QColor(14, 16, 22), QColor(235, 240, 248), self._active_handle == 'out_black')
        self._draw_triangle_handle(_v16, *_v18['out_white'], QColor(246, 248, 252), QColor(22, 25, 32), self._active_handle == 'out_white')

    def _hit_test_handle(self, pos: QPointF) -> str:
        _v1 = ''
        _v0 = 13.5
        for _v6, (_v4, _v5) in self._handle_positions().items():
            _v2 = _v5 + 5.5
            _v3 = math.hypot(pos.x() - _v4, pos.y() - _v2)
            if abs(pos.y() - _v2) <= 12.0 and _v3 <= _v0:
                _v0 = _v3
                _v1 = _v6
        return _v1

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            _v0 = self._hit_test_handle(event.position())
            if _v0:
                self._active_handle = _v0
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                self.drag_started.emit()
                self.update()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        _v6 = event.position()
        if self._active_handle:
            _v5, _v0, _v7 = self._track_bounds()
            _v8 = max(0.0, min(255.0, (_v6.x() - _v5) / max(1.0, _v7) * 255.0))
            _v3 = float(self._cfg['in_black'])
            _v4 = float(self._cfg['in_white'])
            if self._active_handle == 'in_black':
                self._cfg['in_black'] = round(min(250.0, _v4 - 5.0, _v8), 0)
            elif self._active_handle == 'in_white':
                self._cfg['in_white'] = round(max(5.0, _v3 + 5.0, _v8), 0)
            elif self._active_handle == 'gamma':
                _v9 = _v5 + _v3 / 255.0 * _v7
                _v10 = _v5 + _v4 / 255.0 * _v7
                _v1 = (_v6.x() - _v9) / max(1.0, _v10 - _v9)
                self._cfg['gamma'] = self.ratio_to_gamma(_v1)
            elif self._active_handle == 'out_black':
                self._cfg['out_black'] = round(_v8, 0)
            elif self._active_handle == 'out_white':
                self._cfg['out_white'] = round(_v8, 0)
            self.update()
            self.values_updated.emit(dict(self._cfg))
            event.accept()
            return
        _v2 = self._hit_test_handle(_v6)
        self.setCursor(Qt.CursorShape.PointingHandCursor if _v2 else Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._active_handle and event.button() == Qt.MouseButton.LeftButton:
            self._active_handle = ''
            self.update()
            self.drag_finished.emit()
            event.accept()
        self.setCursor(Qt.CursorShape.PointingHandCursor if self._hit_test_handle(event.position()) else Qt.CursorShape.ArrowCursor)
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            _v1 = self._hit_test_handle(event.position())
            _v0 = cg.default_single_level_channel()
            if _v1 in _v0:
                self._active_handle = ''
                if abs(float(self._cfg[_v1]) - _v0[_v1]) > 0.0001:
                    self.drag_started.emit()
                    self._cfg[_v1] = _v0[_v1]
                    if self._cfg['in_white'] < self._cfg['in_black'] + 5.0:
                        self._cfg['in_black'] = 0.0
                        self._cfg['in_white'] = 255.0
                    self.update()
                    self.values_updated.emit(dict(self._cfg))
                    self.drag_finished.emit()
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

class LevelsWidget(QWidget):
    interaction_started = Signal()
    levels_changed = Signal(dict)
    interaction_finished = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._init_ui()

    def _init_ui(self) -> None:
        self._active_channel: str = 'rgb'
        self._levels: dict[str, dict[str, float]] = cg.default_levels_dict()
        self._hist: dict[str, list[float]] = {}
        self._syncing: bool = False
        _v11 = QVBoxLayout(self)
        _v11.setContentsMargins(0, 2, 0, 4)
        _v11.setSpacing(4)
        _v15 = QHBoxLayout()
        _v15.setContentsMargins(0, 0, 0, 0)
        _v15.setSpacing(3)
        _v14 = QLabel('色阶')
        _v14.setStyleSheet('font-weight: 600;')
        _v15.addWidget(_v14)
        self._ch_group = QButtonGroup(self)
        self._ch_group.setExclusive(True)
        self.channel_btns: dict[str, QPushButton] = {}
        for _v2 in cg.LEVEL_CURVE_CHANNELS:
            _v3 = LEVEL_CHANNEL_META[_v2][0]
            _v1 = QPushButton(_v3)
            _v1.setCheckable(True)
            _v1.setChecked(_v2 == 'rgb')
            _v1.setMinimumWidth(0)
            _v1.setStyleSheet('QPushButton { padding: 2px 5px; min-width: 0px; font-size: 11px; }')
            _v1.setToolTip(f'切换调节【{_v3}】通道独立输入/输出色阶')
            _v1.clicked.connect(lambda *_, k=_v2: self.switch_channel(k))
            self._ch_group.addButton(_v1)
            self.channel_btns[_v2] = _v1
            _v15.addWidget(_v1)
        _v15.addStretch(1)
        self.reset_ch_btn = QPushButton('↺ 重置')
        self.reset_ch_btn.setMinimumWidth(0)
        self.reset_ch_btn.setStyleSheet('QPushButton { padding: 2px 6px; min-width: 0px; font-size: 11px; }')
        self.reset_ch_btn.setToolTip('重置当前通道色阶为 0 / 1.00 / 255（按住或再点可重置）')
        self.reset_ch_btn.clicked.connect(lambda *_: self.reset_active_channel())
        _v15.addWidget(self.reset_ch_btn)
        _v11.addLayout(_v15)
        self.track_canvas = _LevelsTrackCanvas(self)
        self.track_canvas.drag_started.connect(self.interaction_started.emit)
        self.track_canvas.values_updated.connect(self._on_canvas_values_updated)
        self.track_canvas.drag_finished.connect(self.interaction_finished.emit)
        _v11.addWidget(self.track_canvas)
        _v6 = QHBoxLayout()
        _v6.setContentsMargins(0, 0, 0, 0)
        _v6.setSpacing(4)
        _v7 = ResettableLabel('输入:')
        _v7.setToolTip('输入色阶黑场 / Gamma / 白场（双击重置当前通道输入色阶）')
        _v7.double_clicked.connect(self._reset_active_input_levels)
        _v6.addWidget(_v7)
        self.in_black_spin = QSpinBox()
        self.in_black_spin.setRange(0, 250)
        self.in_black_spin.setToolTip('输入黑场 (0~250)：支持输入/滚轮微调，双击恢复 0')
        self.gamma_spin = QDoubleSpinBox()
        self.gamma_spin.setRange(0.2, 3.0)
        self.gamma_spin.setSingleStep(0.05)
        self.gamma_spin.setDecimals(2)
        self.gamma_spin.setValue(1.0)
        self.gamma_spin.setToolTip('中间调 Gamma (0.20~3.00)：支持输入/滚轮微调，双击恢复 1.00')
        self.in_white_spin = QSpinBox()
        self.in_white_spin.setRange(5, 255)
        self.in_white_spin.setValue(255)
        self.in_white_spin.setToolTip('输入白场 (5~255)：支持输入/滚轮微调，双击恢复 255')
        _v6.addWidget(self.in_black_spin)
        _v6.addStretch(1)
        _v6.addWidget(self.gamma_spin)
        _v6.addStretch(1)
        _v6.addWidget(self.in_white_spin)
        _v11.addLayout(_v6)
        _v9 = QHBoxLayout()
        _v9.setContentsMargins(0, 0, 0, 0)
        _v9.setSpacing(4)
        _v10 = ResettableLabel('输出:')
        _v10.setToolTip('输出色阶暗部/高光限幅（双击恢复 0 / 255）')
        _v10.double_clicked.connect(self._reset_active_output_levels)
        _v9.addWidget(_v10)
        self.out_black_spin = QSpinBox()
        self.out_black_spin.setRange(0, 255)
        self.out_black_spin.setValue(0)
        self.out_black_spin.setToolTip('输出黑场 (0~255，拉高可做出胶片褪色灰暗部)：双击恢复 0')
        self.out_white_spin = QSpinBox()
        self.out_white_spin.setRange(0, 255)
        self.out_white_spin.setValue(255)
        self.out_white_spin.setToolTip('输出白场 (0~255，压低可柔化刺眼纯白高光)：双击恢复 255')
        _v9.addWidget(self.out_black_spin)
        _v9.addStretch(1)
        _v9.addWidget(self.out_white_spin)
        _v11.addLayout(_v9)
        _v13 = "QSpinBox, QDoubleSpinBox { padding: 2px 4px; font-family: Consolas, 'JetBrains Mono', 'Microsoft YaHei UI'; font-weight: 600; }"
        _v8 = max(54, self.in_black_spin.fontMetrics().horizontalAdvance('255') + 22)
        _v5 = max(62, self.gamma_spin.fontMetrics().horizontalAdvance('1.00') + 22)
        self._spin_defaults: dict[QAbstractSpinBox, tuple[str, float]] = {self.in_black_spin: ('in_black', 0.0), self.gamma_spin: ('gamma', 1.0), self.in_white_spin: ('in_white', 255.0), self.out_black_spin: ('out_black', 0.0), self.out_white_spin: ('out_white', 255.0)}
        for _v12, (_v4, _v0) in self._spin_defaults.items():
            _v12.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            _v12.setAlignment(Qt.AlignmentFlag.AlignCenter)
            _v12.setStyleSheet(_v13)
            _v12.setFixedWidth(_v5 if _v12 is self.gamma_spin else _v8)
            _v12.installEventFilter(self)
            if _v12.lineEdit() is not None:
                _v12.lineEdit().installEventFilter(self)
            _v12.valueChanged.connect(lambda v, f=_v4: self._on_spin_edited(f, float(v)))
        self._refresh_view()

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.MouseButtonDblClick:
            for _v2, (_v1, _v0) in self._spin_defaults.items():
                if watched is _v2 or watched is _v2.lineEdit():
                    self._reset_single_field(_v1, _v0)
                    return True
        return super().eventFilter(watched, event)

    @property
    def active_channel(self) -> str:
        return self._active_channel

    def current_levels(self) -> dict[str, dict[str, float]]:
        return copy.deepcopy(self._levels)

    def set_levels(self, levels_cfg: dict[str, dict[str, float]] | None) -> None:
        self._levels = cg._normalize_levels_dict(levels_cfg)
        self._refresh_view()

    def set_histogram(self, hist: dict[str, list[float]] | None) -> None:
        self._hist = dict(hist or {})
        self._refresh_canvas_only()

    def switch_channel(self, ch_key: str) -> None:
        if ch_key not in LEVEL_CHANNEL_META:
            return
        self._active_channel = ch_key
        for _v1, _v0 in self.channel_btns.items():
            _v0.blockSignals(True)
            _v0.setChecked(_v1 == ch_key)
            _v0.blockSignals(False)
        self._refresh_view()

    def reset_active_channel(self) -> None:
        _v0 = self._levels[self._active_channel]
        if cg.is_single_level_identity(_v0):
            return
        self.interaction_started.emit()
        self._levels[self._active_channel] = cg.default_single_level_channel()
        self._refresh_view()
        self.levels_changed.emit(self.current_levels())
        self.interaction_finished.emit()

    def _reset_active_input_levels(self) -> None:
        _v0 = self._levels[self._active_channel]
        if abs(_v0['in_black']) < 0.001 and abs(_v0['gamma'] - 1.0) < 0.001 and (abs(_v0['in_white'] - 255.0) < 0.001):
            return
        self.interaction_started.emit()
        _v0['in_black'] = 0.0
        _v0['gamma'] = 1.0
        _v0['in_white'] = 255.0
        self._refresh_view()
        self.levels_changed.emit(self.current_levels())
        self.interaction_finished.emit()

    def _reset_active_output_levels(self) -> None:
        _v0 = self._levels[self._active_channel]
        if abs(_v0['out_black']) < 0.001 and abs(_v0['out_white'] - 255.0) < 0.001:
            return
        self.interaction_started.emit()
        _v0['out_black'] = 0.0
        _v0['out_white'] = 255.0
        self._refresh_view()
        self.levels_changed.emit(self.current_levels())
        self.interaction_finished.emit()

    def _reset_single_field(self, fld: str, def_v: float) -> None:
        _v0 = self._levels[self._active_channel]
        if abs(float(_v0.get(fld, def_v)) - def_v) < 0.0001:
            return
        self.interaction_started.emit()
        _v0[fld] = def_v
        self._levels = cg._normalize_levels_dict(self._levels)
        self._refresh_view()
        self.levels_changed.emit(self.current_levels())
        self.interaction_finished.emit()

    def _on_canvas_values_updated(self, ch_cfg: dict) -> None:
        self._levels[self._active_channel] = dict(ch_cfg)
        self._levels = cg._normalize_levels_dict(self._levels)
        self._refresh_spins_and_badges()
        self.levels_changed.emit(self.current_levels())

    def _on_spin_edited(self, fld: str, val: float) -> None:
        if self._syncing:
            return
        _v0 = dict(self._levels[self._active_channel])
        if fld == 'in_black' and val > _v0['in_white'] - 5.0:
            val = max(0.0, _v0['in_white'] - 5.0)
        elif fld == 'in_white' and val < _v0['in_black'] + 5.0:
            val = min(255.0, _v0['in_black'] + 5.0)
        if abs(float(_v0.get(fld, 0.0)) - val) < 0.0001:
            return
        self.interaction_started.emit()
        _v0[fld] = val
        self._levels[self._active_channel] = _v0
        self._levels = cg._normalize_levels_dict(self._levels)
        self._refresh_view()
        self.levels_changed.emit(self.current_levels())
        self.interaction_finished.emit()

    def _refresh_canvas_only(self) -> None:
        _v1 = LEVEL_CHANNEL_META[self._active_channel][1]
        _v0 = self._hist.get(_v1, [])
        self.track_canvas.set_state(self._active_channel, self._levels[self._active_channel], _v0)

    def _refresh_spins_and_badges(self) -> None:
        self._syncing = True
        try:
            _v3 = self._levels[self._active_channel]
            self.in_black_spin.setValue(int(round(_v3['in_black'])))
            self.gamma_spin.setValue(float(_v3['gamma']))
            self.in_white_spin.setValue(int(round(_v3['in_white'])))
            self.out_black_spin.setValue(int(round(_v3['out_black'])))
            self.out_white_spin.setValue(int(round(_v3['out_white'])))
            for _v2, _v1 in self.channel_btns.items():
                _v0 = LEVEL_CHANNEL_META[_v2][0]
                _v4 = not cg.is_single_level_identity(self._levels[_v2])
                _v1.setText(f'{_v0}•' if _v4 else _v0)
        finally:
            self._syncing = False

    def _refresh_view(self) -> None:
        self._refresh_spins_and_badges()
        self._refresh_canvas_only()

class _CurvesGridCanvas(QWidget):
    drag_started = Signal()
    points_updated = Signal(list)
    drag_finished = Signal()
    hover_readout = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._init_ui()

    def _init_ui(self) -> None:
        self._channel: str = 'rgb'
        self._all_curves: dict[str, list[list[float]]] = cg.default_curves_dict()
        self._hist_bins: list[float] = []
        self._dragging_idx: int = -1
        self._selected_idx: int = -1
        self.setFixedHeight(224)
        self.setMinimumWidth(200)
        self.setMouseTracking(True)
        self.setToolTip('左键点击曲线添加控制点并实时拖拽 · 右键点击中间控制点删除（两端端点仅沿边滑动）· 双击画布一键重置当前通道曲线')

    def set_state(self, channel: str, all_curves: dict[str, list[list[float]]], hist_bins: list[float]) -> None:
        self._channel = channel if channel in LEVEL_CHANNEL_META else 'rgb'
        self._all_curves = copy.deepcopy(all_curves)
        self._hist_bins = list(hist_bins or [])
        _v0 = self._active_points()
        if self._selected_idx >= len(_v0):
            self._selected_idx = -1
        self.update()

    def _active_points(self) -> list[list[float]]:
        return self._all_curves.setdefault(self._channel, [[0.0, 0.0], [1.0, 1.0]])

    def _plot_rect(self) -> QRectF:
        _v4 = 12.0
        _v1 = max(80.0, float(self.width()) - 2.0 * _v4 - 8.0)
        _v0 = max(80.0, float(self.height()) - 2.0 * _v4 - 8.0)
        _v5 = min(_v1, _v0)
        _v2 = (float(self.width()) - _v5) * 0.5 + 3.0
        _v3 = (float(self.height()) - _v5) * 0.5 - 3.0
        return QRectF(_v2, _v3, _v5, _v5)

    @staticmethod
    def _norm_to_widget(nx: float, ny: float, rect: QRectF) -> QPointF:
        _v0 = rect.left() + float(nx) * rect.width()
        _v1 = rect.bottom() - float(ny) * rect.height()
        return QPointF(_v0, _v1)

    @staticmethod
    def _widget_to_norm(pos: QPointF, rect: QRectF) -> tuple[float, float]:
        _v0 = (pos.x() - rect.left()) / max(1.0, rect.width())
        _v1 = (rect.bottom() - pos.y()) / max(1.0, rect.height())
        return (max(0.0, min(1.0, _v0)), max(0.0, min(1.0, _v1)))

    def _hit_test_point(self, pos: QPointF, radius: float=11.5) -> int:
        _v7 = self._plot_rect()
        _v6 = self._active_points()
        _v1 = -1
        _v0 = radius
        for _v3, (_v4, _v5) in enumerate(_v6):
            _v8 = self._norm_to_widget(_v4, _v5, _v7)
            _v2 = math.hypot(pos.x() - _v8.x(), pos.y() - _v8.y())
            if _v2 <= _v0:
                _v0 = _v2
                _v1 = _v3
        return _v1

    def paintEvent(self, _event) -> None:
        _v26 = QPainter(self)
        _v26.setRenderHint(QPainter.RenderHint.Antialiasing)
        _v31 = self._plot_rect()
        _v1, _v0, _v6, _v32 = LEVEL_CHANNEL_META[self._channel]
        _v26.fillRect(_v31, QColor(19, 21, 27))
        _v3 = QRectF(_v31.left(), _v31.bottom() + 3.0, _v31.width(), 5.0)
        _v12 = QLinearGradient(_v3.left(), 0.0, _v3.right(), 0.0)
        _v12.setColorAt(0.0, QColor(8, 10, 14))
        _v12.setColorAt(1.0, QColor(240, 244, 250))
        _v26.fillRect(_v3, _v12)
        _v18 = QRectF(_v31.left() - 8.0, _v31.top(), 5.0, _v31.height())
        _v35 = QLinearGradient(0.0, _v18.bottom(), 0.0, _v18.top())
        _v35.setColorAt(0.0, QColor(8, 10, 14))
        _v35.setColorAt(1.0, QColor(240, 244, 250))
        _v26.fillRect(_v18, _v35)
        if self._hist_bins:
            _v19 = len(self._hist_bins)
            _v13 = QPainterPath()
            _v13.moveTo(_v31.left(), _v31.bottom())
            for _v14, _v36 in enumerate(self._hist_bins):
                _v28 = _v31.left() + _v14 / float(max(1, _v19 - 1)) * _v31.width()
                _v29 = _v31.bottom() - max(0.0, min(1.0, float(_v36))) * (_v31.height() * 0.88)
                _v13.lineTo(_v28, _v29)
            _v13.lineTo(_v31.right(), _v31.bottom())
            _v13.closeSubpath()
            _v2 = QColor(_v6)
            _v2.setAlpha(72)
            _v26.fillPath(_v13, _v2)
        _v9 = QPen(QColor(255, 255, 255, 26), 1.0, Qt.PenStyle.DotLine)
        _v26.setPen(_v9)
        for _v7 in (0.25, 0.5, 0.75):
            _v10 = _v31.left() + _v31.width() * _v7
            _v11 = _v31.top() + _v31.height() * _v7
            _v26.drawLine(QPointF(_v10, _v31.top()), QPointF(_v10, _v31.bottom()))
            _v26.drawLine(QPointF(_v31.left(), _v11), QPointF(_v31.right(), _v11))
        _v26.setPen(QPen(QColor(180, 188, 204, 80), 1.1, Qt.PenStyle.DashLine))
        _v26.drawLine(QPointF(_v31.left(), _v31.bottom()), QPointF(_v31.right(), _v31.top()))
        _v26.setPen(QPen(QColor(68, 74, 90), 1.1))
        _v26.drawRect(_v31)
        _v39 = np.linspace(0.0, 1.0, 129, dtype=np.float32)
        for _v24 in cg.LEVEL_CURVE_CHANNELS:
            if _v24 == self._channel:
                continue
            _v25 = self._all_curves.get(_v24)
            if not _v25 or cg.is_single_curve_identity(_v25):
                continue
            _v41 = cg.evaluate_monotonic_cubic_curve(_v25, _v39)
            _v23 = QPainterPath()
            for _v14, (_v33, _v34) in enumerate(zip(_v39, _v41)):
                _v37 = self._norm_to_widget(float(_v33), float(_v34), _v31)
                if _v14 == 0:
                    _v23.moveTo(_v37)
                else:
                    _v23.lineTo(_v37)
            _v8 = QColor(LEVEL_CHANNEL_META[_v24][3])
            _v8.setAlpha(95)
            _v26.setPen(QPen(_v8, 1.2))
            _v26.drawPath(_v23)
        _v27 = self._active_points()
        _v38 = np.linspace(0.0, 1.0, 256, dtype=np.float32)
        _v40 = cg.evaluate_monotonic_cubic_curve(_v27, _v38)
        _v5 = QPainterPath()
        for _v14, (_v33, _v34) in enumerate(zip(_v38, _v40)):
            _v37 = self._norm_to_widget(float(_v33), float(_v34), _v31)
            if _v14 == 0:
                _v5.moveTo(_v37)
            else:
                _v5.lineTo(_v37)
        _v26.setPen(QPen(_v32, 2.1))
        _v26.drawPath(_v5)
        _v20 = len(_v27)
        for _v15, (_v21, _v22) in enumerate(_v27):
            _v37 = self._norm_to_widget(_v21, _v22, _v31)
            _v16 = _v15 == 0 or _v15 == _v20 - 1
            _v17 = _v15 == self._selected_idx or _v15 == self._dragging_idx
            if _v16:
                _v30 = 4.6 if _v17 else 3.8
                _v4 = QRectF(_v37.x() - _v30, _v37.y() - _v30, 2 * _v30, 2 * _v30)
                _v26.setPen(QPen(QColor(16, 18, 24), 1.4))
                _v26.setBrush(QColor(250, 252, 255) if _v17 else _v32)
                _v26.drawRect(_v4)
            else:
                _v30 = 5.2 if _v17 else 4.2
                _v26.setPen(QPen(QColor(16, 18, 24), 1.5))
                _v26.setBrush(QColor(255, 255, 255) if _v17 else _v32)
                _v26.drawEllipse(_v37, _v30, _v30)

    def mousePressEvent(self, event) -> None:
        _v7 = event.position()
        _v10 = self._plot_rect()
        _v9 = self._active_points()
        if event.button() == Qt.MouseButton.RightButton:
            _v2 = self._hit_test_point(_v7, radius=13.0)
            if 0 < _v2 < len(_v9) - 1:
                self.drag_started.emit()
                _v9.pop(_v2)
                self._selected_idx = -1
                self._dragging_idx = -1
                self.update()
                self.points_updated.emit(copy.deepcopy(_v9))
                self.drag_finished.emit()
                event.accept()
                return
        if event.button() == Qt.MouseButton.LeftButton:
            _v2 = self._hit_test_point(_v7, radius=11.5)
            if _v2 >= 0:
                self._selected_idx = _v2
                self._dragging_idx = _v2
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                self.drag_started.emit()
                self.update()
                event.accept()
                return
            _v1 = _v10.adjusted(-6.0, -6.0, 6.0, 6.0)
            if _v1.contains(_v7) and len(_v9) < 16:
                _v5, _v6 = self._widget_to_norm(_v7, _v10)
                _v5 = max(0.015, min(0.985, _v5))
                _v3 = 1
                while _v3 < len(_v9) and _v9[_v3][0] < _v5:
                    _v3 += 1
                _v8 = _v9[_v3 - 1][0]
                _v4 = _v9[_v3][0]
                if _v4 - _v8 >= 0.032:
                    _v0 = max(_v8 + 0.015, min(_v4 - 0.015, _v5))
                    self.drag_started.emit()
                    _v9.insert(_v3, [round(_v0, 5), round(_v6, 5)])
                    self._selected_idx = _v3
                    self._dragging_idx = _v3
                    self.setCursor(Qt.CursorShape.ClosedHandCursor)
                    self.update()
                    self.points_updated.emit(copy.deepcopy(_v9))
                    event.accept()
                    return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        _v8 = event.position()
        _v10 = self._plot_rect()
        _v6, _v7 = self._widget_to_norm(_v8, _v10)
        _v9 = self._active_points()
        if 0 <= self._dragging_idx < len(_v9):
            _v4 = self._dragging_idx
            if _v4 == 0:
                _v9[0] = [0.0, round(_v7, 5)]
            elif _v4 == len(_v9) - 1:
                _v9[-1] = [1.0, round(_v7, 5)]
            else:
                _v5 = _v9[_v4 - 1][0] + 0.015
                _v2 = _v9[_v4 + 1][0] - 0.015
                _v9[_v4] = [round(max(_v5, min(_v2, _v6)), 5), round(_v7, 5)]
            _v0, _v1 = _v9[_v4]
            self.hover_readout.emit(f'输入 {int(round(_v0 * 255))} → 输出 {int(round(_v1 * 255))}')
            self.update()
            self.points_updated.emit(copy.deepcopy(_v9))
            event.accept()
            return
        if _v10.contains(_v8):
            self.hover_readout.emit(f'输入 {int(round(_v6 * 255))} / 输出 {int(round(_v7 * 255))}')
        else:
            self.hover_readout.emit('左键加点拖拽 · 右键删点 · 双击重置')
        _v3 = self._hit_test_point(_v8)
        if _v3 >= 0:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif _v10.contains(_v8):
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging_idx >= 0 and event.button() == Qt.MouseButton.LeftButton:
            self._dragging_idx = -1
            self.update()
            self.drag_finished.emit()
            event.accept()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            _v0 = self._active_points()
            self._dragging_idx = -1
            self._selected_idx = -1
            if not cg.is_single_curve_identity(_v0):
                self.drag_started.emit()
                self._all_curves[self._channel] = [[0.0, 0.0], [1.0, 1.0]]
                self.update()
                self.points_updated.emit([[0.0, 0.0], [1.0, 1.0]])
                self.drag_finished.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

class CurvesWidget(QWidget):
    interaction_started = Signal()
    curves_changed = Signal(dict)
    interaction_finished = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._init_ui()

    def _init_ui(self) -> None:
        self._active_channel: str = 'rgb'
        self._curves: dict[str, list[list[float]]] = cg.default_curves_dict()
        self._hist: dict[str, list[float]] = {}
        _v6 = QVBoxLayout(self)
        _v6.setContentsMargins(0, 6, 0, 2)
        _v6.setSpacing(4)
        _v8 = QHBoxLayout()
        _v8.setContentsMargins(0, 0, 0, 0)
        _v8.setSpacing(3)
        _v7 = QLabel('曲线')
        _v7.setStyleSheet('font-weight: 600;')
        _v8.addWidget(_v7)
        self._ch_group = QButtonGroup(self)
        self._ch_group.setExclusive(True)
        self.channel_btns: dict[str, QPushButton] = {}
        for _v2 in cg.LEVEL_CURVE_CHANNELS:
            _v3 = LEVEL_CHANNEL_META[_v2][0]
            _v0 = QPushButton(_v3)
            _v0.setCheckable(True)
            _v0.setChecked(_v2 == 'rgb')
            _v0.setMinimumWidth(0)
            _v0.setStyleSheet('QPushButton { padding: 2px 5px; min-width: 0px; font-size: 11px; }')
            _v0.setToolTip(f'切换编辑【{_v3}】通道独立样条曲线')
            _v0.clicked.connect(lambda *_, k=_v2: self.switch_channel(k))
            self._ch_group.addButton(_v0)
            self.channel_btns[_v2] = _v0
            _v8.addWidget(_v0)
        _v8.addStretch(1)
        self.reset_ch_btn = QPushButton('↺ 重置')
        self.reset_ch_btn.setMinimumWidth(0)
        self.reset_ch_btn.setStyleSheet('QPushButton { padding: 2px 6px; min-width: 0px; font-size: 11px; }')
        self.reset_ch_btn.setToolTip('重置当前通道曲线为 45° 线性默认（双击曲线画布同样可重置）')
        self.reset_ch_btn.clicked.connect(lambda *_: self.reset_active_channel())
        _v8.addWidget(self.reset_ch_btn)
        _v6.addLayout(_v8)
        _v5 = [('选择预设…', ''), *((label, key) for key, (label, _pts) in cg.BUILTIN_CURVE_PRESETS.items())]
        self.preset_combo = LabeledComboBox(_v5, category='曲线', tooltip='一键将经典胶片曲线（柔和S对比/胶片褪色/高光压制等）套用至当前通道')
        self.preset_combo.setMinimumWidth(0)
        _v1 = self.preset_combo.combo
        _v1.setMinimumWidth(140)
        _v1.setMaximumWidth(16777215)
        _v1.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        _v4 = self.preset_combo.layout()
        if _v4 is not None:
            while _v4.count() > 1:
                _v4.takeAt(1)
            _v4.setAlignment(_v1, Qt.AlignmentFlag(0))
            _v4.setStretch(0, 1)
        self.preset_combo.changed.connect(lambda *_: self._on_preset_chosen())
        _v6.addWidget(self.preset_combo)
        self.grid_canvas = _CurvesGridCanvas(self)
        self.grid_canvas.drag_started.connect(self.interaction_started.emit)
        self.grid_canvas.points_updated.connect(self._on_canvas_points_updated)
        self.grid_canvas.drag_finished.connect(self.interaction_finished.emit)
        _v6.addWidget(self.grid_canvas)
        self.coord_label = QLabel('左键加点拖拽 · 右键删点 · 双击重置')
        self.coord_label.setMinimumWidth(0)
        self.coord_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.coord_label.setStyleSheet('font-size: 11px;')
        self.coord_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.grid_canvas.hover_readout.connect(self.coord_label.setText)
        _v6.addWidget(self.coord_label)
        self._refresh_view()

    @property
    def active_channel(self) -> str:
        return self._active_channel

    def current_curves(self) -> dict[str, list[list[float]]]:
        return copy.deepcopy(self._curves)

    def set_curves(self, curves_cfg: dict[str, list[list[float]]] | None) -> None:
        self._curves = cg._normalize_curves_dict(curves_cfg)
        self._refresh_view()

    def set_histogram(self, hist: dict[str, list[float]] | None) -> None:
        self._hist = dict(hist or {})
        self._refresh_canvas_only()

    def switch_channel(self, ch_key: str) -> None:
        if ch_key not in LEVEL_CHANNEL_META:
            return
        self._active_channel = ch_key
        for _v1, _v0 in self.channel_btns.items():
            _v0.blockSignals(True)
            _v0.setChecked(_v1 == ch_key)
            _v0.blockSignals(False)
        self._refresh_view()

    def apply_preset(self, preset_key: str) -> bool:
        if preset_key not in cg.BUILTIN_CURVE_PRESETS:
            return False
        _v0, _v1 = cg.BUILTIN_CURVE_PRESETS[preset_key]
        self.interaction_started.emit()
        self._curves[self._active_channel] = cg.normalize_curve_points(_v1)
        self._refresh_view()
        self.curves_changed.emit(self.current_curves())
        self.interaction_finished.emit()
        return True

    def _on_preset_chosen(self) -> None:
        _v1 = str(self.preset_combo.currentData() or '').strip()
        if not _v1:
            return
        self.apply_preset(_v1)
        _v0 = self.preset_combo.combo
        _v0.blockSignals(True)
        _v0.setCurrentIndex(0)
        _v0.blockSignals(False)

    def reset_active_channel(self) -> None:
        if cg.is_single_curve_identity(self._curves.get(self._active_channel)):
            return
        self.interaction_started.emit()
        self._curves[self._active_channel] = [[0.0, 0.0], [1.0, 1.0]]
        self._refresh_view()
        self.curves_changed.emit(self.current_curves())
        self.interaction_finished.emit()

    def _on_canvas_points_updated(self, pts: list) -> None:
        self._curves[self._active_channel] = cg.normalize_curve_points(pts)
        self._refresh_badges()
        self.curves_changed.emit(self.current_curves())

    def _refresh_badges(self) -> None:
        for _v2, _v1 in self.channel_btns.items():
            _v0 = LEVEL_CHANNEL_META[_v2][0]
            _v3 = not cg.is_single_curve_identity(self._curves.get(_v2))
            _v1.setText(f'{_v0}•' if _v3 else _v0)

    def _refresh_canvas_only(self) -> None:
        _v1 = LEVEL_CHANNEL_META[self._active_channel][1]
        _v0 = self._hist.get(_v1, [])
        self.grid_canvas.set_state(self._active_channel, self._curves, _v0)

    def _refresh_view(self) -> None:
        self._refresh_badges()
        self._refresh_canvas_only()

class _InspectorScrollArea(QScrollArea):

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._init_ui()

    def _init_ui(self) -> None:
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.viewport().installEventFilter(self)

    def setWidget(self, widget: QWidget) -> None:
        super().setWidget(widget)
        self._sync_inner_width()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_inner_width()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.viewport() and event.type() == QEvent.Type.Resize:
            self._sync_inner_width()
        return super().eventFilter(watched, event)

    def _sync_inner_width(self) -> None:
        _v0 = self.widget()
        _v1 = self.viewport()
        if _v0 is not None and _v1 is not None and (_v1.width() > 40):
            _v0.setMaximumWidth(_v1.width())

class CollapsibleSection(QWidget):

    def __init__(self, title: str, expanded: bool=False, parent=None) -> None:
        super().__init__(parent)
        self._base_title = title
        self._init_ui(expanded)

    def _init_ui(self, expanded: bool) -> None:
        _v0 = QVBoxLayout(self)
        _v0.setContentsMargins(0, 1, 0, 1)
        _v0.setSpacing(2)
        self.toggle_btn = QPushButton()
        self.toggle_btn.setCheckable(True)
        self.toggle_btn.setChecked(expanded)
        self.toggle_btn.setMinimumWidth(0)
        self.toggle_btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.toggle_btn.setToolTip(f'点击展开或折叠【{self._base_title}】调色分组')
        self.toggle_btn.setStyleSheet('QPushButton { text-align: left; font-weight: bold; padding: 4px 8px; min-width: 0px; }')
        self.toggle_btn.clicked.connect(lambda *_: self._sync_state())
        _v0.addWidget(self.toggle_btn)
        self.body = QFrame()
        self.body.setFrameShape(QFrame.Shape.StyledPanel)
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(8, 5, 8, 6)
        self.body_layout.setSpacing(4)
        _v0.addWidget(self.body)
        self._sync_state()

    def is_expanded(self) -> bool:
        return self.toggle_btn.isChecked()

    def set_expanded(self, expanded: bool) -> None:
        self.toggle_btn.setChecked(bool(expanded))
        self._sync_state()

    def _sync_state(self) -> None:
        _v1 = self.toggle_btn.isChecked()
        _v0 = '▾' if _v1 else '▸'
        self.toggle_btn.setText(f'{_v0}  {self._base_title}')
        self.body.setVisible(_v1)

class SyncSettingsDialog(QDialog):

    def __init__(self, target_count: int, parent=None) -> None:
        super().__init__(parent)
        self.checks: dict[str, QCheckBox] = {}
        self._init_ui(target_count)

    def _init_ui(self, target_count: int) -> None:
        self.setWindowTitle('选择性同步调色设置（Sync Settings）')
        self.setMinimumWidth(390)
        _v8 = QVBoxLayout(self)
        _v12 = QLabel(f'勾选需要从当前激活图片同步至所选 {target_count} 张图片的调色模块\n（未勾选模块及每张图独立计算的多图亮度基准补偿将保持不变）：')
        _v12.setWordWrap(True)
        _v8.addWidget(_v12)
        for _v6, _v7, _v0 in cg.SYNC_SETTING_GROUPS:
            _v4 = QCheckBox(_v7)
            _v4.setChecked(True)
            self.checks[_v6] = _v4
            _v8.addWidget(_v4)
        _v5 = [('智能匹配亮度基准（Match Total Exposures · 防亮图过曝推荐）', 'match'), ('跳过曝光（仅同步对比度/色彩风格，保留各图原曝光）', 'skip'), ('强制复制绝对曝光数值（仅限固定灯光同机位连拍）', 'absolute')]
        self.exposure_mode_combo = LabeledComboBox(_v5, category='曝光策略', tooltip='防止把暗图拉高的绝对曝光硬套到正常亮度图片上导致整批高光死白过曝')
        _v8.addWidget(self.exposure_mode_combo)
        _v11 = QHBoxLayout()
        _v1 = style_button(QPushButton('全选'))
        _v1.clicked.connect(lambda *_: [c.setChecked(True) for c in self.checks.values()])
        _v9 = style_button(QPushButton('全不选'))
        _v9.clicked.connect(lambda *_: [c.setChecked(False) for c in self.checks.values()])
        _v11.addWidget(_v1)
        _v11.addWidget(_v9)
        _v11.addStretch(1)
        _v8.addLayout(_v11)
        _v2 = QHBoxLayout()
        _v2.addStretch(1)
        _v10 = style_button(QPushButton('同步应用'), 'primary')
        _v10.clicked.connect(lambda *_: self.accept())
        _v3 = style_button(QPushButton('取消'))
        _v3.clicked.connect(lambda *_: self.reject())
        _v2.addWidget(_v10)
        _v2.addWidget(_v3)
        _v8.addLayout(_v2)

    def selected_groups(self) -> set[str]:
        return {_v1 for _v1, _v0 in self.checks.items() if _v0.isChecked()}

    def exposure_sync_mode(self) -> str:
        return str(self.exposure_mode_combo.currentData() or 'match')

class ObjectVocabDictDialog(QDialog):

    def __init__(self, vocab_path: Path | None=None, parent=None) -> None:
        super().__init__(parent)
        self._vocab_path = vocab_path or iqa.default_object_vocab_path()
        self._saved_vocab: dict[str, str] = {}
        self._init_ui()

    def _init_ui(self) -> None:
        self.setWindowTitle('开放词汇关键物体·中英视觉词典管理')
        self.resize(580, 440)
        _v6 = QVBoxLayout(self)
        _v10 = QLabel('内置常用宗教/婚纱/影视道具词典（如：十字架 → cross, crucifix；祭披 → chasuble）。\n您可随时修改现有映射或新增自定义中文词条，底层自动映射为 YOLO-World 英文视觉标签：')
        _v10.setWordWrap(True)
        _v6.addWidget(_v10)
        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels(['中文/自定义物体名称', '标准英文视觉标签 (逗号分隔)'])
        self.table.verticalHeader().setVisible(False)
        _v5 = self.table.horizontalHeader()
        _v5.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(0, 170)
        _v5.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        _v6.addWidget(self.table, stretch=1)
        _v0 = QHBoxLayout()
        _v1 = style_button(QPushButton('+ 新增词条'))
        _v1.clicked.connect(lambda *_: self._add_empty_row())
        _v4 = style_button(QPushButton('删除选中行'))
        _v4.clicked.connect(lambda *_: self._remove_selected_rows())
        _v8 = style_button(QPushButton('恢复默认词典'))
        _v8.clicked.connect(lambda *_: self._populate_rows(iqa.DEFAULT_OBJECT_VOCAB_DICT))
        _v0.addWidget(_v1)
        _v0.addWidget(_v4)
        _v0.addWidget(_v8)
        _v0.addStretch(1)
        _v6.addLayout(_v0)
        _v2 = QHBoxLayout()
        _v2.addStretch(1)
        _v9 = style_button(QPushButton('保存词典'), 'primary')
        _v9.clicked.connect(lambda *_: self._save_and_accept())
        _v3 = style_button(QPushButton('取消'))
        _v3.clicked.connect(lambda *_: self.reject())
        _v2.addWidget(_v9)
        _v2.addWidget(_v3)
        _v6.addLayout(_v2)
        _v7 = iqa.load_custom_object_vocab(self._vocab_path)
        self._populate_rows(_v7)

    def _populate_rows(self, mapping: dict[str, str]) -> None:
        self.table.setRowCount(0)
        for _v0, _v1 in mapping.items():
            _v2 = self.table.rowCount()
            self.table.insertRow(_v2)
            self.table.setItem(_v2, 0, QTableWidgetItem(str(_v0)))
            self.table.setItem(_v2, 1, QTableWidgetItem(str(_v1)))

    def _add_empty_row(self) -> None:
        _v0 = self.table.rowCount()
        self.table.insertRow(_v0)
        self.table.setItem(_v0, 0, QTableWidgetItem(''))
        self.table.setItem(_v0, 1, QTableWidgetItem(''))
        self.table.setCurrentCell(_v0, 0)
        self.table.editItem(self.table.item(_v0, 0))

    def _remove_selected_rows(self) -> None:
        _v2 = sorted({_v0.row() for _v0 in self.table.selectedIndexes()}, reverse=True)
        for _v1 in _v2:
            self.table.removeRow(_v1)

    def collect_table_vocab(self) -> dict[str, str]:
        _v3: dict[str, str] = {}
        for _v4 in range(self.table.rowCount()):
            _v0 = self.table.item(_v4, 0)
            _v1 = self.table.item(_v4, 1)
            _v2 = (_v0.text() if _v0 else '').strip()
            _v5 = (_v1.text() if _v1 else '').strip()
            if _v2 and _v5:
                _v3[_v2] = _v5
        return _v3

    def _save_and_accept(self) -> None:
        _v0 = self.collect_table_vocab()
        try:
            iqa.save_custom_object_vocab(_v0, self._vocab_path)
        except OSError as _v1:
            QMessageBox.warning(self, '保存词典失败', f'无法写入物体词典文件（{self._vocab_path}）：\n{_v1}')
            return
        self._saved_vocab = _v0
        self.accept()

    def saved_vocab(self) -> dict[str, str]:
        return dict(self._saved_vocab)

class ColorLargePreviewWindow(QDialog):
    step_requested = Signal(int)
    export_current_requested = Signal()

    def __init__(self, models_dir: Path, luts_dir: Path, parent=None) -> None:
        super().__init__(parent)
        self._models_dir = models_dir
        self._luts_dir = luts_dir
        self._init_ui()

    def _init_ui(self) -> None:
        self._ticket_id: int = 0
        self._current_path: str = ''
        self._vis_pos: int = 0
        self._vis_total: int = 0
        self._showing_orig: bool = False
        self._space_peeking: bool = False
        self._pinned: bool = False
        self._orig_pix: QPixmap | None = None
        self._graded_pix: QPixmap | None = None
        self._full_size: QSize | None = None
        self._is_full_res: bool = False
        self.setWindowTitle(f'{APP_SHORT_NAME} · 调色实时大图检视模式（全分辨率高清）')
        self.setWindowFlags(Qt.WindowType.Window)
        _v4 = app_icon()
        if not _v4.isNull():
            self.setWindowIcon(_v4)
        self.resize(1100, 800)
        self.setMinimumSize(760, 520)
        self._full_worker = LargeFullResRenderWorker(self._models_dir, luts_dir=self._luts_dir, parent=self)
        self._full_worker.full_frame_ready.connect(self._on_full_frame_ready)
        self._full_worker.start()
        self._full_debounce = QTimer(self)
        self._full_debounce.setSingleShot(True)
        self._full_debounce.setInterval(180)
        self._full_debounce.timeout.connect(self._dispatch_full_render)
        self._pending_record: cg.ImageGradeRecord | None = None
        self._pending_act_mask: np.ndarray | None = None
        self._pending_act_params: cg.ColorGradeParams | None = None
        self._pending_act_feather: float = 0.0
        _v5 = QVBoxLayout(self)
        _v5.setContentsMargins(6, 6, 6, 6)
        _v5.setSpacing(5)
        self.large_view = PanZoomView()
        self.large_view.zoom_changed.connect(self._on_large_zoom_changed)
        self.large_view.nav_prev.connect(lambda: self.step_requested.emit(-1))
        self.large_view.nav_next.connect(lambda: self.step_requested.emit(1))
        _v5.addWidget(self.large_view, stretch=1)
        self.large_info = QLabel('暂无图片')
        self.large_info.setWordWrap(False)
        self.large_info.setMinimumHeight(24)
        self.large_info.setContentsMargins(2, 2, 2, 2)
        self.large_info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        _v5.addWidget(self.large_info)
        self.large_prev_btn = style_button(QPushButton('上一张'))
        self.large_prev_btn.clicked.connect(lambda *_: self.step_requested.emit(-1))
        self.large_next_btn = style_button(QPushButton('下一张'))
        self.large_next_btn.clicked.connect(lambda *_: self.step_requested.emit(1))
        self.fit_btn = style_button(QPushButton('适应窗口'))
        self.fit_btn.clicked.connect(lambda *_: self.large_view.fit())
        self.actual_btn = style_button(QPushButton('100%'))
        self.actual_btn.clicked.connect(lambda *_: self.large_view.actual_size())
        self.compare_orig_btn = style_button(QPushButton('对比原图'))
        self.compare_orig_btn.setCheckable(True)
        self.compare_orig_btn.setToolTip('原位同倍率瞬切查看未调色原图（也可按住空格键瞬看原图）')
        self.compare_orig_btn.toggled.connect(self._on_compare_toggled)
        self.export_current_btn = style_button(QPushButton('导出当前图'), 'primary')
        self.export_current_btn.setToolTip('按 32 位浮点全分辨率单独无损导出当前正在检视的这张图片')
        self.export_current_btn.clicked.connect(lambda *_: self.export_current_requested.emit())
        _v6 = style_button(QPushButton('打开原图'))
        _v6.clicked.connect(lambda *_: self._open_current_file())
        _v2 = style_button(QPushButton('打开文件夹'))
        _v2.clicked.connect(lambda *_: self._open_current_folder())
        _v1 = style_button(QPushButton('复制路径'))
        _v1.clicked.connect(lambda *_: copy_text(self._current_path))
        self.large_zoom_slider = LabeledSlider('大图缩放', 10, 400, 100, 100, unit='%')
        self.large_zoom_slider.setMinimumWidth(210)
        self.large_zoom_slider.setToolTip('也可 Ctrl+滚轮以光标为中心缩放、左键拖拽平移、双击适应窗口/100%')
        self.large_zoom_slider.valueChanged.connect(lambda v: self.large_view.set_zoom(v / 100.0))
        self.pin_btn = style_button(QPushButton('置顶'))
        self.pin_btn.setCheckable(True)
        try:
            self.pin_btn.setIcon(qta.icon('fa5s.thumbtack'))
        except Exception:
            _log.debug('加载大图置顶图标忽略异常', exc_info=True)
        self.pin_btn.toggled.connect(self._set_pinned)
        for _v0 in (self.large_prev_btn, self.large_next_btn, self.fit_btn, self.actual_btn, self.compare_orig_btn, self.export_current_btn, _v6, _v2, _v1, self.pin_btn):
            _v0.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        _v7 = QHBoxLayout()
        _v7.setContentsMargins(0, 2, 0, 0)
        _v7.setSpacing(8)
        _v7.addWidget(self.large_prev_btn)
        _v7.addWidget(self.large_next_btn)
        _v7.addSpacing(6)
        _v7.addWidget(self.fit_btn)
        _v7.addWidget(self.actual_btn)
        _v7.addWidget(self.compare_orig_btn)
        _v7.addSpacing(6)
        _v7.addWidget(self.large_zoom_slider)
        _v7.addStretch(1)
        _v7.addWidget(self.export_current_btn)
        _v7.addWidget(self.pin_btn)
        _v5.addLayout(_v7)
        _v3 = QLabel('←/→ 切换 · 空格对比原图 · 拖拽平移 · Ctrl+滚轮缩放 · 双击适应/100%')
        _v3.setWordWrap(False)
        _v3.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        _v3.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        _v8 = QHBoxLayout()
        _v8.setContentsMargins(0, 0, 0, 0)
        _v8.setSpacing(8)
        _v8.addWidget(_v6)
        _v8.addWidget(_v2)
        _v8.addWidget(_v1)
        _v8.addWidget(_v3, stretch=1)
        _v5.addLayout(_v8)

    def shutdown_worker(self) -> None:
        self._full_debounce.stop()
        self._full_worker.shutdown()
        self._full_worker.wait(1500)

    def _set_pinned(self, on: bool) -> None:
        self._pinned = bool(on)
        _v1 = self.isVisible()
        _v0 = self.geometry()
        set_always_on_top(self, self._pinned)
        if _v0.isValid() and (not self.isMaximized()):
            self.setGeometry(_v0)
        if _v1:
            self.show()

    def _on_large_zoom_changed(self, zoom: float) -> None:
        self.large_zoom_slider.blockSignals(True)
        self.large_zoom_slider.setValue(max(10, min(400, round(float(zoom) * 100))))
        self.large_zoom_slider.blockSignals(False)

    def _on_compare_toggled(self, checked: bool) -> None:
        self._showing_orig = bool(checked)
        self._refresh_displayed_pixmap(preserve_zoom=True, in_place_if_same_size=True)
        self._refresh_info_text()

    @property
    def is_showing_original(self) -> bool:
        return bool(self._showing_orig or self._space_peeking)

    def sync_navigation(self, vis_pos: int, vis_total: int) -> None:
        self._vis_pos = vis_pos
        self._vis_total = vis_total
        _v1 = vis_total > 0 and vis_pos > 0
        _v0 = vis_total > 0 and 0 <= vis_pos < vis_total - 1
        _v3 = '上一张（←）' if _v1 else '已是第一张' if vis_total else '暂无图片'
        _v2 = '下一张（→）' if _v0 else '已是最后一张' if vis_total else '暂无图片'
        self.large_view.set_nav_state(_v1, _v0, _v3, _v2)
        self.large_prev_btn.setEnabled(_v1)
        self.large_prev_btn.setToolTip(_v3)
        self.large_next_btn.setEnabled(_v0)
        self.large_next_btn.setToolTip(_v2)

    def present_entry(self, image_path: str, record: cg.ImageGradeRecord, *, vis_pos: int, vis_total: int, proxy_orig: QPixmap | None=None, proxy_graded: QPixmap | None=None, active_mask: np.ndarray | None=None, active_params: cg.ColorGradeParams | None=None, active_feather: float=0.0, preserve_zoom: bool=False) -> None:
        _v0 = image_path == self._current_path
        if not _v0:
            self._full_size = None
        self._current_path = image_path
        self._record_snapshot = record
        self._pending_record = record.clone()
        self._pending_act_mask = np.array(active_mask, dtype=np.uint8, copy=True) if cg.is_mask_non_empty(active_mask) else None
        self._pending_act_params = active_params.clone() if active_params is not None else None
        self._pending_act_feather = float(active_feather)
        self.sync_navigation(vis_pos, vis_total)
        if not image_path:
            self._orig_pix = None
            self._graded_pix = None
            self._full_size = None
            self.large_view.clear_image()
            self.large_info.setText('暂无图片')
            return
        if proxy_orig is not None and proxy_graded is not None:
            self._orig_pix = proxy_orig
            self._graded_pix = proxy_graded
            self._is_full_res = False
            self._refresh_displayed_pixmap(preserve_zoom=preserve_zoom or _v0, in_place_if_same_size=_v0)
            self._refresh_info_text()
        self._ticket_id += 1
        if _v0:
            self._full_debounce.start()
        else:
            self._full_debounce.stop()
            self._dispatch_full_render()

    def _dispatch_full_render(self) -> None:
        if not self._current_path or self._pending_record is None:
            return
        self._full_worker.ensure_running()
        if self._ticket_id <= 0:
            self._ticket_id = 1
        self._full_worker.submit_job(self._ticket_id, self._current_path, self._pending_record, active_mask=self._pending_act_mask, active_params=self._pending_act_params, active_feather=self._pending_act_feather)

    def _on_full_frame_ready(self, ticket_id: int, img_path: str, orig_qimg: QImage, graded_qimg: QImage) -> None:
        if ticket_id != self._ticket_id or img_path != self._current_path:
            return
        self._orig_pix = QPixmap.fromImage(orig_qimg)
        self._graded_pix = QPixmap.fromImage(graded_qimg)
        self._full_size = self._graded_pix.size()
        self._is_full_res = True
        self._refresh_displayed_pixmap(preserve_zoom=True, in_place_if_same_size=True)
        self._refresh_info_text()

    def _refresh_displayed_pixmap(self, *, preserve_zoom: bool, in_place_if_same_size: bool) -> None:
        _v1 = self._orig_pix if self.is_showing_original else self._graded_pix
        if _v1 is None or _v1.isNull():
            return
        if in_place_if_same_size and getattr(self.large_view, '_item', None) is not None:
            _v0 = self.large_view.logical_size
            _v2 = bool(self._is_full_res and _v0 is not None and (_v0 != _v1.size()))
            if self.large_view.replace_pixmap_inplace(_v1, keep_logical_size=not _v2):
                return
        self.large_view.set_pixmap(_v1, preserve_mode=preserve_zoom)

    def _refresh_info_text(self) -> None:
        if not self._current_path:
            self.large_info.setText('暂无图片')
            return
        _v7 = Path(self._current_path)
        try:
            _v4 = _v7.stat().st_size / 1024.0
        except OSError:
            _v4 = 0.0
        _v8 = self._graded_pix
        _v1 = self._full_size if self._full_size and self._full_size.isValid() else _v8.size() if _v8 and (not _v8.isNull()) else None
        _v0 = f'{_v1.width()}×{_v1.height()}' if _v1 is not None else ''
        _v10 = '高清全尺寸' if self._is_full_res else '实时预览渲染中…'
        _v6 = '【原图 BEFORE】' if self.is_showing_original else '【调色后 AFTER】'
        _v9: cg.ImageGradeRecord | None = getattr(self, '_record_snapshot', None)
        _v11 = ''
        if _v9 is not None:
            if _v9.rejected:
                _v11 = ' · [X 淘汰]'
            elif _v9.rating > 0:
                _v11 = f" · {'★' * _v9.rating}"
            if _v9.has_adjustments():
                _v5 = len(_v9.layers)
                _v2 = f'({_v5}局部层)' if _v5 else ''
                _v11 += f' · 🎨已调色{_v2}'
        _v3 = f'第 {self._vis_pos + 1}/{max(1, self._vis_total)} 张\u3000{_v7.name}\u3000{_v0}（{_v10}） · {_v4:.0f} KB{_v11}\u3000{_v6}'
        self.large_info.setText(_v3)
        self.large_info.setToolTip(f'{_v3}\n路径：{_v7}')

    def _open_current_file(self) -> None:
        if self._current_path and Path(self._current_path).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._current_path))

    def _open_current_folder(self) -> None:
        if self._current_path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(self._current_path).parent)))

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Space and (not event.isAutoRepeat()):
            self._space_peeking = True
            self._refresh_displayed_pixmap(preserve_zoom=True, in_place_if_same_size=True)
            self._refresh_info_text()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right) and (not isinstance(self.focusWidget(), (QLineEdit, QComboBox, QAbstractSpinBox, QAbstractSlider))):
            self.step_requested.emit(-1 if event.key() == Qt.Key.Key_Left else 1)
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Space and (not event.isAutoRepeat()):
            self._space_peeking = False
            self._refresh_displayed_pixmap(preserve_zoom=True, in_place_if_same_size=True)
            self._refresh_info_text()
            event.accept()
            return
        super().keyReleaseEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._full_worker.ensure_running()
        if self._current_path and self._pending_record is not None:
            self._dispatch_full_render()

    def closeEvent(self, event) -> None:
        self._space_peeking = False
        self._full_debounce.stop()
        super().closeEvent(event)

class ColorStudioWindow(QWidget):
    always_on_top_changed = Signal(bool)

    def __init__(self, ctx=None, parent=None, *, on_gallery_refresh=None, on_open_gallery=None, on_send_upscale=None, on_open_qa_window=None, on_upload_drive=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.on_gallery_refresh = on_gallery_refresh
        self.on_open_gallery = on_open_gallery
        self.on_send_upscale = on_send_upscale
        self.on_open_qa_window = on_open_qa_window
        self.on_upload_drive = on_upload_drive
        self.items: list[dict] = []
        self._visible_indices: list[int] = []
        self.always_on_top: bool = False
        self._init_ui(ctx)

    def _cfg_get(self, key: str, default):
        if self.ctx is None:
            return default
        _v0 = self.ctx.config.get(key, default)
        return default if _v0 is None else _v0

    def _cfg_set(self, key: str, value) -> None:
        if self.ctx is not None:
            self.ctx.config.set(key, value)

    def _init_ui(self, ctx) -> None:
        self._current_index: int = -1
        self._active_hsl_band: str = 'orange'
        self._selection_tool: str = 'none'
        self._active_local_params: cg.ColorGradeParams = cg.ColorGradeParams()
        self._was_in_local_context: bool = False
        self._updating_sliders: bool = False
        self._current_ticket_id: int = 0
        self._copied_params: cg.ColorGradeParams | None = None
        self._copied_source_path: str = ''
        self._undo_stack: list[dict[str, dict]] = []
        self._redo_stack: list[dict[str, dict]] = []
        self._pre_drag_snapshot: dict[str, dict] | None = None
        self._sliders: dict[str, tuple[QSlider, QLabel, float, float, str]] = {}
        self._thumb_cache: dict[str, QIcon] = {}
        self._thumb_worker: FilmstripThumbWorker | None = None
        self._match_worker: MatchExposureWorker | None = None
        self._brighten_worker: SmartBrightenWorker | None = None
        self._banana_fix_worker: BananaDarkFixWorker | None = None
        self._tone_worker: AutoToneWorker | None = None
        self._export_worker: BatchGradeExportWorker | None = None
        self._qa_worker: BatchQaWorker | None = None
        self._qa_reference_face_path: str = ''
        self._large_preview_win: ColorLargePreviewWindow | None = None
        self.setWindowTitle(f'{APP_SHORT_NAME} · 专业非破坏性批量调色工作台（AI 校色 / 32 位浮点引擎）')
        _v1 = app_icon()
        if not _v1.isNull():
            self.setWindowIcon(_v1)
        self.resize(1340, 840)
        self.setMinimumSize(980, 640)
        self._debounce_timer = QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.setInterval(22)
        self._debounce_timer.timeout.connect(self._dispatch_preview_render)
        self._preview_worker = PreviewRenderWorker(resolve_color_models_dir(ctx), luts_dir=resolve_luts_dir(ctx), parent=self)
        self._preview_worker.frame_ready.connect(self._on_preview_frame_ready)
        self._preview_worker.render_error.connect(self._set_status_msg)
        self._preview_worker.start()
        _v3 = QVBoxLayout(self)
        _v3.setContentsMargins(6, 6, 6, 6)
        _v3.setSpacing(4)
        _v3.addLayout(self._build_top_toolbar())
        _v3.addLayout(self._build_selection_toolbar())
        if ctx is not None:
            _v0 = PersistentSplitter(ctx.config, 'color_studio.splitter_sizes', [910, 410], orientation=Qt.Orientation.Horizontal)
            _v0.addWidget(self._build_center_and_filmstrip(ctx))
            _v0.addWidget(self._build_right_inspector())
            _v0.finish()
        else:
            from PySide6.QtWidgets import QSplitter
            _v0 = QSplitter(Qt.Orientation.Horizontal)
            _v0.addWidget(self._build_center_and_filmstrip(None))
            _v0.addWidget(self._build_right_inspector())
            _v0.setSizes([910, 410])
        self.main_splitter = _v0
        _v3.addWidget(_v0, stretch=1)
        _v3.addLayout(self._build_bottom_export_bar())
        enable_drop(self, kinds={'dir', 'file'}, on_drop=self._on_dropped_paths, extensions=set(cg.SUPPORTED_IMAGE_EXTS), hint='松开鼠标将图片或文件夹载入非破坏性调色灯箱', on_reject=self._set_status_msg)
        self._install_shortcuts()
        _v2 = bool(self._cfg_get(ALWAYS_ON_TOP_KEY, False))
        self.apply_always_on_top(_v2, persist=False)
        if ctx is not None:
            restore_window_geometry(self, ctx.config, 'color_studio')
            self._window_saver = WindowStateSaver(self, ctx.config, 'color_studio')
        self._reload_presets_combo()
        self._sync_selection_ui_state()

    def _build_top_toolbar(self) -> QHBoxLayout:
        _v0 = QHBoxLayout()
        _v0.setSpacing(5)
        self.add_img_btn = style_button(QPushButton('添加图片…'))
        self.add_img_btn.setToolTip('选择多张本地图片载入底部胶片灯箱（绝不改动原文件）')
        self.add_img_btn.clicked.connect(lambda *_: self._pick_images())
        _v0.addWidget(self.add_img_btn)
        self.open_dir_btn = style_button(QPushButton('打开目录…'))
        self.open_dir_btn.setToolTip('载入文件夹内所有图片并自动读取已有 .grade.json 伴生配方')
        self.open_dir_btn.clicked.connect(lambda *_: self._pick_directory())
        _v0.addWidget(self.open_dir_btn)
        self.remove_selected_btn = style_button(QPushButton('移除选中'))
        self.remove_selected_btn.setToolTip('仅从当前工作台灯箱移除选中的 1 张或多张图片（绝不删除磁盘原图与 .grade.json）')
        self.remove_selected_btn.clicked.connect(lambda *_: self.remove_selected_items())
        _v0.addWidget(self.remove_selected_btn)
        self.clear_btn = style_button(QPushButton('清空'))
        self.clear_btn.setToolTip('清空当前工作台灯箱列表（已保存的 .grade.json 配方保留在磁盘）')
        self.clear_btn.clicked.connect(lambda *_: self.clear_items())
        _v0.addWidget(self.clear_btn)
        self.undo_btn = style_button(QPushButton('↶ 撤销'))
        self.undo_btn.setEnabled(False)
        self.undo_btn.setToolTip('撤销上一步调色修改（Ctrl+Z）')
        self.undo_btn.clicked.connect(lambda *_: self.undo())
        _v0.addWidget(self.undo_btn)
        self.redo_btn = style_button(QPushButton('↷ 重做'))
        self.redo_btn.setEnabled(False)
        self.redo_btn.setToolTip('重做调色修改（Ctrl+Y）')
        self.redo_btn.clicked.connect(lambda *_: self.redo())
        _v0.addWidget(self.redo_btn)
        self.copy_grade_btn = style_button(QPushButton('复制配方'))
        self.copy_grade_btn.setToolTip('复制当前图片的全部调色配方（Ctrl+Shift+C）')
        self.copy_grade_btn.clicked.connect(lambda *_: self.copy_current_grade())
        _v0.addWidget(self.copy_grade_btn)
        self.paste_grade_btn = style_button(QPushButton('粘贴选中'))
        self.paste_grade_btn.setToolTip('将复制的配方一键套用至所选多张图片（Ctrl+Shift+V）')
        self.paste_grade_btn.clicked.connect(lambda *_: self.paste_grade_to_selected())
        _v0.addWidget(self.paste_grade_btn)
        self.sync_btn = style_button(QPushButton('同步设置…'))
        self.sync_btn.setToolTip('打开选择性同步弹窗，勾选特定模块（如白平衡/HSL/LUT）同步至多图')
        self.sync_btn.clicked.connect(lambda *_: self.open_sync_settings_dialog())
        _v0.addWidget(self.sync_btn)
        _v0.addStretch(1)
        self.preset_combo = LabeledComboBox([('选择预设风格…', '')], tooltip='一键套用内置摄影风格或用户自定义保存的调色预设', category='预设')
        _widen_labeled_combo(self.preset_combo, 184)
        self.preset_combo.changed.connect(self._on_preset_selected)
        _v0.addWidget(self.preset_combo)
        self.save_preset_btn = style_button(QPushButton('存为预设…'))
        self.save_preset_btn.setToolTip('将当前图片的调色参数保存至全局自定义预设库')
        self.save_preset_btn.clicked.connect(lambda *_: self._save_current_as_preset())
        _v0.addWidget(self.save_preset_btn)
        self.pin_btn = style_button(QPushButton('置顶'))
        self.pin_btn.setCheckable(True)
        try:
            self.pin_btn.setIcon(qta.icon('fa5s.thumbtack'))
        except Exception:
            _log.debug('加载置顶图标忽略异常', exc_info=True)
        self.pin_btn.setToolTip('调色工作台窗口始终置顶显示（与主窗口视图菜单同步）')
        self.pin_btn.toggled.connect(self._on_pin_toggled)
        _v0.addWidget(self.pin_btn)
        return _v0

    def _build_selection_toolbar(self) -> QHBoxLayout:
        _v0 = QHBoxLayout()
        _v0.setSpacing(4)
        _v7 = QLabel('PS选区:')
        _v7.setStyleSheet('font-weight: 600;')
        _v0.addWidget(_v7)
        self._sel_tool_group = QButtonGroup(self)
        self._sel_tool_group.setExclusive(True)
        self._sel_tool_btns: dict[str, QPushButton] = {}
        _v9 = (('none', '全图', '无选区全图调色模式（左键拖拽平移画布，双击画布进大图模式）'), ('rect', '⬚ 矩形', '矩形选框：拖拽框选矩形选区（Shift 加选 · Alt 减选 · Ctrl+D 提交）'), ('ellipse', '◯ 椭圆', '椭圆选框：拖拽框选椭圆/人像面部选区（Shift 加选 · Alt 减选）'), ('lasso', '✎ 套索', '自由套索：按住左键手绘任意闭合曲线选区（Shift 加选 · Alt 减选）'), ('poly', '⬠ 多边形', '多边形套索：逐点单击绘制折线选区，双击/回车或点首点闭合（Esc 取消绘制）'), ('wand', '🪄 魔棒', '魔棒工具：点击画面按色彩连通容差智能扣选（Shift 加选 · Alt 减选）'))
        for _v4, _v5, _v6 in _v9:
            _v1 = style_button(QPushButton(_v5))
            _v1.setCheckable(True)
            _v1.setChecked(_v4 == 'none')
            _v1.setToolTip(_v6)
            _v1.clicked.connect(lambda *_, k=_v4: self.select_marquee_tool(k))
            self._sel_tool_group.addButton(_v1)
            self._sel_tool_btns[_v4] = _v1
            _v0.addWidget(_v1)
        _v8 = QLabel('容差')
        _v8.setToolTip('魔棒工具色彩容差范围（0 严格单色 ~ 255 宽泛色域）')
        _v0.addWidget(_v8)
        self.wand_tol_slider = QSlider(Qt.Orientation.Horizontal)
        self.wand_tol_slider.setRange(0, 255)
        self.wand_tol_slider.setValue(32)
        self.wand_tol_slider.setFixedWidth(68)
        self.wand_tol_slider.setToolTip('调节魔棒工具点击扣选的色彩容差 (Tolerance 0~255)')
        _v0.addWidget(self.wand_tol_slider)
        self.wand_tol_val_lbl = QLabel('32')
        self.wand_tol_val_lbl.setFixedWidth(26)
        self.wand_tol_val_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.wand_tol_slider.valueChanged.connect(lambda v: self.wand_tol_val_lbl.setText(str(int(v))))
        _v0.addWidget(self.wand_tol_val_lbl)
        _v2 = QLabel('羽化')
        _v2.setToolTip('选区边缘高斯柔化过渡半径（0~100px，消除局部调色硬边痕迹）')
        _v0.addWidget(_v2)
        self.feather_spin = QSpinBox()
        self.feather_spin.setRange(0, 100)
        self.feather_spin.setValue(0)
        self.feather_spin.setSuffix(' px')
        self.feather_spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.feather_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.feather_spin.setStyleSheet('QSpinBox { padding: 2px 5px; font-weight: 600; }')
        _v3 = max(58, self.feather_spin.fontMetrics().horizontalAdvance('100 px') + 16)
        self.feather_spin.setFixedWidth(_v3)
        self.feather_spin.setToolTip('选区羽化半径 (Feather 0~100px，支持直接输入或滚轮调节)，跨预览与2K导出自动等比对齐')
        self.feather_spin.valueChanged.connect(lambda *_: self._on_feather_changed())
        _v0.addWidget(self.feather_spin)
        self.invert_sel_btn = style_button(QPushButton('反选'))
        self.invert_sel_btn.setToolTip('反转当前蚂蚁线选区内外范围（Ctrl+Shift+I）')
        self.invert_sel_btn.clicked.connect(lambda *_: self.invert_active_selection())
        _v0.addWidget(self.invert_sel_btn)
        self.commit_sel_btn = style_button(QPushButton('✓ 提交选区'), 'primary')
        self.commit_sel_btn.setToolTip('提交选区调色（Ctrl+D）：将当前选区掩码（zlib+base64 压缩）与局部调色参数固化为非破坏性图层写入 .grade.json，随后清空选区并将右侧滑块归零（可 Ctrl+Z 撤销）')
        self.commit_sel_btn.clicked.connect(lambda *_: self.commit_or_clear_selection())
        _v0.addWidget(self.commit_sel_btn)
        self.discard_sel_btn = style_button(QPushButton('✕ 取消'))
        self.discard_sel_btn.setToolTip('放弃当前未提交的蚂蚁线选区与临时参数（Esc）')
        self.discard_sel_btn.clicked.connect(lambda *_: self.discard_active_selection())
        _v0.addWidget(self.discard_sel_btn)
        _v0.addStretch(1)
        self.layers_badge_label = QLabel('局部层: 0')
        self.layers_badge_label.setStyleSheet('QLabel { font-weight: 600; padding: 2px 7px; border-radius: 4px; background: rgba(128, 136, 152, 0.16); }')
        self.layers_badge_label.setToolTip('当前图片已提交固化的非破坏性局部选区调色层数（按 Ctrl+Z 可逐层撤销）')
        _v0.addWidget(self.layers_badge_label)
        return _v0

    def _build_canvas_view_bar(self) -> QHBoxLayout:
        _v0 = QHBoxLayout()
        _v0.setContentsMargins(0, 0, 0, 0)
        _v0.setSpacing(5)
        self.split_toggle_btn = style_button(QPushButton('◫ 分割线对比'))
        self.split_toggle_btn.setCheckable(True)
        self.split_toggle_btn.setChecked(True)
        self.split_toggle_btn.setToolTip('开启/关闭画布左右滑动分割线原图对比（也可按住空格瞬看原图）')
        self.split_toggle_btn.toggled.connect(self._on_split_toggled)
        _v0.addWidget(self.split_toggle_btn)
        self.zoom_fit_btn = style_button(QPushButton('适应窗口'))
        self.zoom_fit_btn.setCheckable(True)
        self.zoom_fit_btn.setChecked(True)
        self.zoom_fit_btn.setToolTip('缩放画布以完整适应当前预览窗口')
        self.zoom_fit_btn.clicked.connect(lambda *_: self._set_canvas_zoom_mode('fit'))
        _v0.addWidget(self.zoom_fit_btn)
        self.zoom_100_btn = style_button(QPushButton('100%原大'))
        self.zoom_100_btn.setCheckable(True)
        self.zoom_100_btn.setChecked(False)
        self.zoom_100_btn.setToolTip('切换画布至 100% 原始像素比例并支持左键/中键拖拽平移')
        self.zoom_100_btn.clicked.connect(lambda *_: self._set_canvas_zoom_mode('100'))
        _v0.addWidget(self.zoom_100_btn)
        self.zoom_readout_label = QLabel('适应')
        self.zoom_readout_label.setFixedWidth(52)
        self.zoom_readout_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.zoom_readout_label.setToolTip('当前画布缩放比例（支持鼠标滚轮以光标为中心无级缩放）')
        _v0.addWidget(self.zoom_readout_label)
        self.large_mode_btn = style_button(QPushButton('🔍 大图模式'))
        self.large_mode_btn.setToolTip('打开与产出图库同源的独立完整大图检视窗口（双击画布亦可直接进入）')
        self.large_mode_btn.clicked.connect(lambda *_: self.open_large_preview_window())
        _v0.addWidget(self.large_mode_btn)
        _v0.addStretch(1)
        _v1 = QLabel('滚轮缩放 · 空格瞬看原图 · 双击进大图')
        _v1.setStyleSheet('color: #7b8494; font-size: 11px;')
        _v0.addWidget(_v1)
        return _v0

    def _build_center_and_filmstrip(self, _ctx) -> QWidget:
        _v1 = QWidget()
        _v12 = QVBoxLayout(_v1)
        _v12.setContentsMargins(0, 0, 2, 0)
        _v12.setSpacing(4)
        _v12.addLayout(self._build_canvas_view_bar())
        self.canvas = BeforeAfterCanvas()
        self.canvas.zoom_changed.connect(self._on_canvas_zoom_changed)
        self.canvas.double_clicked.connect(self.open_large_preview_window)
        self.canvas.selection_changed.connect(self._on_canvas_selection_changed)
        self.canvas.magic_wand_requested.connect(self._on_canvas_magic_wand)
        _v12.addWidget(self.canvas, stretch=1)
        _v3 = QWidget()
        _v2 = QVBoxLayout(_v3)
        _v2.setContentsMargins(0, 2, 0, 0)
        _v2.setSpacing(3)
        _v4 = QHBoxLayout()
        self.film_count_label = QLabel('胶片灯箱（0 张）')
        _v4.addWidget(self.film_count_label)
        _v5 = [('全部（隐藏 X 淘汰）', 'active'), ('显示全部（含 X 淘汰）', 'all'), ('🎨 仅已调色图片', 'graded'), ('🏆 质检高分精选 (≥85分)', 'qa_high'), ('⚠️ 跳色/饱和度偏离图', 'qa_color_outlier'), ('⚠️ 关键物体颜色不一致', 'qa_obj_outlier'), ('⚠️ 人物漂移/变脸废片', 'qa_face_outlier'), ('⚠️ 视觉穿帮/低分告警图', 'qa_low'), ('★ 1 星及以上', 'r1'), ('★★ 2 星及以上', 'r2'), ('★★★ 3 星及以上', 'r3'), ('★★★★ 4 星及以上', 'r4'), ('★★★★★ 5 星精选', 'r5')]
        self.filter_combo = LabeledComboBox(_v5, category='筛选', tooltip='按星级、淘汰标记、已调色或质检跳色/人物变脸状态实时筛选胶片灯箱')
        _widen_labeled_combo(self.filter_combo, 192)
        self.filter_combo.changed.connect(lambda *_: self._rebuild_filmstrip_view())
        _v4.addWidget(self.filter_combo)
        _v9 = [('默认导入顺序', 'default'), ('综合质检分 (高→低)', 'qa_desc'), ('综合质检分 (低→高)', 'qa_asc'), ('色差 ΔE00 (大→小)', 'de_desc')]
        self.sort_combo = LabeledComboBox(_v9, category='排序', tooltip='按全维度综合质检总分或 CIEDE2000 色差偏离度实时重排灯箱视图')
        _widen_labeled_combo(self.sort_combo, 168)
        self.sort_combo.changed.connect(lambda *_: self._rebuild_filmstrip_view())
        _v4.addWidget(self.sort_combo)
        _v4.addStretch(1)
        for _v10, _v11 in ((5, '5★'), (3, '3★'), (1, '1★'), (0, '清星')):
            _v0 = style_button(QPushButton(_v11))
            _v0.setToolTip(f'为当前选中的图片标记 {_v11}（快捷键：1-5 打星 · 0 清星）')
            _v0.clicked.connect(lambda *_, n=_v10: self.set_selected_rating(n))
            _v4.addWidget(_v0)
        _v8 = style_button(QPushButton('✕ 淘汰'))
        _v8.setToolTip('切换当前选中图片的 X 淘汰标记（快捷键 X；批量导出默认跳过淘汰图）')
        _v8.clicked.connect(lambda *_: self.toggle_selected_rejected())
        _v4.addWidget(_v8)
        _v2.addLayout(_v4)
        _v6 = QHBoxLayout()
        _v6.setSpacing(5)
        self.qa_batch_btn = style_button(QPushButton('🔍 整组质检'), 'primary')
        self.qa_batch_btn.setToolTip('后台离线运行整组一致性联合质检（人脸连贯度 + CIEDE2000 色差 + 解剖比例 + 毛孔真实度）')
        self.qa_batch_btn.clicked.connect(lambda *_: self.start_batch_qa_scoring(selected_only=False))
        _v6.addWidget(self.qa_batch_btn)
        self.qa_sel_btn = style_button(QPushButton('质检选中'))
        self.qa_sel_btn.setToolTip('仅对底部胶片灯箱当前多选或单选的图片执行质检打分')
        self.qa_sel_btn.clicked.connect(lambda *_: self.start_batch_qa_scoring(selected_only=True))
        _v6.addWidget(self.qa_sel_btn)
        self.qa_ref_face_btn = style_button(QPushButton('👤 参考人脸…'))
        self.qa_ref_face_btn.setToolTip('可选：指定标准主角参考人脸图（未指定时自动通过余弦相似度聚类识别核心主角中心）')
        self.qa_ref_face_btn.clicked.connect(lambda *_: self._pick_qa_reference_face())
        _v6.addWidget(self.qa_ref_face_btn)
        self.qa_clear_ref_btn = style_button(QPushButton('清参考'))
        self.qa_clear_ref_btn.setEnabled(False)
        self.qa_clear_ref_btn.setToolTip('清除外部参考人脸图，恢复整组自动多主角聚类比对')
        self.qa_clear_ref_btn.clicked.connect(lambda *_: self.set_qa_reference_face(''))
        _v6.addWidget(self.qa_clear_ref_btn)
        self.qa_custom_obj_edit = QLineEdit(str(self._cfg_get('image_qa.custom_objects_query', '') or ''))
        self.qa_custom_obj_edit.setPlaceholderText('关键物体(如: 十字架、祭披)')
        self.qa_custom_obj_edit.setMinimumWidth(120)
        self.qa_custom_obj_edit.setMaximumWidth(210)
        self.qa_custom_obj_edit.setToolTip('开放词汇关键物体色彩一致性：支持直接输入中文（如 十字架、祭披、礼服、圣经）或英文；\n自动剔除金属强高光反光 (L>240) 与背景干扰，跨整组对比 ΔE2000 捕获道具跳色穿帮')
        self.qa_custom_obj_edit.editingFinished.connect(lambda: self._cfg_set('image_qa.custom_objects_query', self.qa_custom_obj_edit.text().strip()))
        attach_term_dropdown(self.qa_custom_obj_edit, lambda: list(iqa.load_custom_object_vocab().keys()), on_changed=lambda txt: self._cfg_set('image_qa.custom_objects_query', txt.strip()))
        _v6.addWidget(self.qa_custom_obj_edit, stretch=1)
        self.qa_vocab_btn = style_button(QPushButton('📖 词典…'))
        self.qa_vocab_btn.setToolTip('查看或自定义编辑中英开放词汇关键物体映射词典')
        self.qa_vocab_btn.clicked.connect(lambda *_: self.open_object_vocab_dialog())
        _v6.addWidget(self.qa_vocab_btn)
        _v2.addLayout(_v6)
        _v7 = QHBoxLayout()
        _v7.setSpacing(5)
        self.qa_auto_star_btn = style_button(QPushButton('⭐ 按分打星'))
        self.qa_auto_star_btn.setToolTip('按质检综合得分一键自动打星（≥85分→5★ / ≥75分→4★ / ≥65分→3★，支持 Ctrl+Z 撤销）')
        self.qa_auto_star_btn.clicked.connect(lambda *_: self.auto_rate_by_qa_score())
        _v7.addWidget(self.qa_auto_star_btn)
        self.qa_filter_jump_btn = style_button(QPushButton('🎨 筛跳色图'))
        self.qa_filter_jump_btn.setToolTip('一键筛选并全选 ΔE2000≥8 的跳色/饱和度偏离图，便于点击「统一多图亮度」批量校色')
        self.qa_filter_jump_btn.clicked.connect(lambda *_: self.filter_and_select_color_outliers())
        _v7.addWidget(self.qa_filter_jump_btn)
        self.qa_reject_drift_btn = style_button(QPushButton('🗑 淘汰变脸废片'))
        self.qa_reject_drift_btn.setToolTip('一键将人物漂移/变脸或严重比例畸形的低分废片标记为 [X] 淘汰（支持 Ctrl+Z 撤销）')
        self.qa_reject_drift_btn.clicked.connect(lambda *_: self.reject_low_qa_outliers())
        _v7.addWidget(self.qa_reject_drift_btn)
        self.gate_approve_drive_btn = style_button(QPushButton('✅ 放行上传 Drive'), 'primary')
        self.gate_approve_drive_btn.setToolTip('人工抽检一键放行闸门：将当前选中（或整组未淘汰）的待复核临界分图片放行归档，并一键送入 Google Drive 上传队列回写台账')
        self.gate_approve_drive_btn.clicked.connect(lambda *_: self.approve_gate_and_upload_drive())
        _v7.addWidget(self.gate_approve_drive_btn)
        _v7.addStretch(1)
        self.qa_summary_label = QLabel('质检: 待运行')
        self.qa_summary_label.setToolTip('整组色彩统一度与人物身份连贯性实时质检汇总')
        _v7.addWidget(self.qa_summary_label)
        _v2.addLayout(_v7)
        self.filmstrip = QListWidget()
        self.filmstrip.setViewMode(QListView.ViewMode.IconMode)
        self.filmstrip.setFlow(QListView.Flow.LeftToRight)
        self.filmstrip.setWrapping(False)
        self.filmstrip.setResizeMode(QListView.ResizeMode.Adjust)
        self.filmstrip.setMovement(QListView.Movement.Static)
        self.filmstrip.setIconSize(QSize(84, 52))
        self.filmstrip.setGridSize(QSize(118, 84))
        self.filmstrip.setFixedHeight(100)
        self.filmstrip.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.filmstrip.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.filmstrip.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.filmstrip.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.filmstrip.customContextMenuRequested.connect(self._show_filmstrip_menu)
        self.filmstrip.currentRowChanged.connect(self._on_filmstrip_row_changed)
        self.filmstrip.itemClicked.connect(self._on_filmstrip_item_clicked)
        self.filmstrip.itemSelectionChanged.connect(self._update_export_selected_btn_label)
        self.filmstrip.itemDoubleClicked.connect(lambda *_: self.open_large_preview_window())
        _v2.addWidget(self.filmstrip)
        _v12.addWidget(_v3, stretch=0)
        return _v1

    def _build_right_inspector(self) -> QWidget:
        _v3 = QWidget()
        _v3.setMinimumWidth(376)
        _v2 = QVBoxLayout(_v3)
        _v2.setContentsMargins(4, 0, 2, 0)
        _v2.setSpacing(5)
        self.histogram = HistogramWidget()
        _v2.addWidget(self.histogram)
        _v0 = QGridLayout()
        _v0.setSpacing(4)
        self.banana_fix_btn = style_button(QPushButton('🍌 修复 Banana 偏暗'), 'primary')
        self.banana_fix_btn.setMinimumWidth(0)
        self.banana_fix_btn.setStyleSheet('QPushButton { font-weight: bold; padding: 7px 8px; }')
        self.banana_fix_btn.setToolTip('专为 Nano Banana 偏暗发闷出图优化：自适应保高光中暗调提亮曲线 + 阴影细节还原 +\n立体反差 + 肤色保护自然饱和度（零发黄）。单选修当前图，多选一键修整组并统一亮度！')
        self.banana_fix_btn.clicked.connect(lambda *_: self.trigger_fix_banana_dark())
        self.smart_brighten_btn = style_button(QPushButton('☀ 智能提亮整组'), 'primary')
        self.smart_brighten_btn.setMinimumWidth(0)
        self.smart_brighten_btn.setStyleSheet('QPushButton { font-weight: bold; padding: 7px 8px; }')
        self.smart_brighten_btn.setToolTip('按每张图各自的暗部/主体/高光差异自适应分区提亮（暗图多提阴影护高光，亮图防死白），\n并闭环精确统一整组画面至一致的通透明亮基准（不改动白平衡，绝不发黄，支持 Ctrl+Z 撤销）')
        self.smart_brighten_btn.clicked.connect(lambda *_: self.trigger_smart_brighten_batch())
        self.ai_awb_btn = style_button(QPushButton('✨ AI 自动白平衡'))
        self.ai_awb_btn.setMinimumWidth(0)
        self.ai_awb_btn.setToolTip('启用纯本地离线多策略自适应自动白平衡（Shades of Gray + 高光白点约束 + 暖橙肤色保护）')
        self.ai_awb_btn.clicked.connect(lambda *_: self.trigger_ai_auto_white_balance())
        self.auto_tone_btn = style_button(QPushButton('⚡ 一键自动影调'))
        self.auto_tone_btn.setMinimumWidth(0)
        self.auto_tone_btn.setToolTip('自动分析单图直方图动态范围，生成曝光、对比度、高光与阴影起点')
        self.auto_tone_btn.clicked.connect(lambda *_: self.trigger_auto_tone())
        self.match_exp_btn = style_button(QPushButton('⚖ 统一多图亮度'))
        self.match_exp_btn.setMinimumWidth(0)
        self.match_exp_btn.setToolTip('Match Total Exposures：按当前样板图或整组中位亮度为基准拉平整批明暗')
        self.match_exp_btn.clicked.connect(lambda *_: self.trigger_match_total_exposures())
        self.reset_cur_btn = style_button(QPushButton('↺ 重置本图'))
        self.reset_cur_btn.setMinimumWidth(0)
        self.reset_cur_btn.setToolTip('将当前图片的全部调色参数归零恢复原图状态（可 Ctrl+Z 撤销）')
        self.reset_cur_btn.clicked.connect(lambda *_: self.reset_current_grade())
        self.skin_retouch_btn = style_button(QPushButton('🧴 一键修肤'), 'primary')
        self.skin_retouch_btn.setMinimumWidth(0)
        self.skin_retouch_btn.setToolTip('本地弱化汗毛、毛孔与斑驳，不改变肤色深浅、长相与衣物，不消耗生图额度。\n已画选区：只修选区内的皮肤；没有选区：自动识别皮肤，可多选批量处理。\n强度可在下方「智能修肤」面板细调，支持 Ctrl+Z 撤销')
        self.skin_retouch_btn.clicked.connect(lambda *_: self.apply_skin_preset('汗毛净化'))
        self.skin_glow_btn = style_button(QPushButton('💧 通透水润'), 'primary')
        self.skin_glow_btn.setMinimumWidth(0)
        self.skin_glow_btn.setToolTip('适合 Banana 等偏暗发闷的人像：只给皮肤补光、透出血气并增强原有受光处的光泽，\n同时轻度净肤。色相不变，不做美白；整张画面都偏暗时可再配合「修复 Banana 偏暗」')
        self.skin_glow_btn.clicked.connect(lambda *_: self.apply_skin_preset('通透水润'))
        _v0.addWidget(self.skin_retouch_btn, 3, 0)
        _v0.addWidget(self.skin_glow_btn, 3, 1)
        _v0.addWidget(self.banana_fix_btn, 0, 0)
        _v0.addWidget(self.smart_brighten_btn, 0, 1)
        _v0.addWidget(self.ai_awb_btn, 1, 0)
        _v0.addWidget(self.auto_tone_btn, 1, 1)
        _v0.addWidget(self.match_exp_btn, 2, 0)
        _v0.addWidget(self.reset_cur_btn, 2, 1)
        _v2.addLayout(_v0)
        _v5 = _InspectorScrollArea(_v3)
        _v1 = QWidget()
        _v4 = QVBoxLayout(_v1)
        _v4.setContentsMargins(4, 3, 12, 8)
        _v4.setSpacing(4)
        self.basic_group = self._build_basic_group()
        self.skin_section = self._build_skin_section()
        self.levels_section = self._build_levels_channels_section()
        self.hsl_section = self._build_hsl_section()
        self.split_toning_section = self._build_split_toning_section()
        self.effects_section = self._build_effects_lut_ref_section()
        _v4.addWidget(self.basic_group)
        _v4.addWidget(self.skin_section)
        _v4.addWidget(self.levels_section)
        _v4.addWidget(self.hsl_section)
        _v4.addWidget(self.split_toning_section)
        _v4.addWidget(self.effects_section)
        _v4.addStretch(1)
        _v5.setWidget(_v1)
        self.inspector_scroll = _v5
        self.inspector_inner = _v1
        _v2.addWidget(_v5, stretch=1)
        return _v3

    def _add_param_slider(self, parent_layout: QVBoxLayout, key: str, title: str, min_val: float, max_val: float, default_val: float, *, scale: float=1.0, fmt: str='{:+.0f}', tooltip: str='') -> None:
        _v3 = QHBoxLayout()
        _v3.setContentsMargins(0, 0, 0, 0)
        _v3.setSpacing(5)
        _v0 = ResettableLabel(title)
        _v1 = _v0.fontMetrics()
        _v2 = max(106, _v1.horizontalAdvance('色调 (绿/洋红)') + 8, _v1.horizontalAdvance('局部饱和度 (S)') + 8, _v1.horizontalAdvance(title) + 6)
        _v0.setFixedWidth(_v2)
        if tooltip:
            _v0.setToolTip(f'{tooltip}（双击标签恢复默认值）')
        _v4 = QSlider(Qt.Orientation.Horizontal)
        _v4.setMinimumWidth(72)
        _v4.setRange(int(round(min_val * scale)), int(round(max_val * scale)))
        _v4.setValue(int(round(default_val * scale)))
        if tooltip:
            _v4.setToolTip(tooltip)
        _v5 = ResettableLabel(_format_slider_readout(default_val, fmt))
        _v5.setFixedWidth(58)
        _v5.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        _v5.setStyleSheet("QLabel { font-family: Consolas, 'JetBrains Mono', 'Microsoft YaHei UI'; font-weight: 600; font-size: 12px; padding: 1px 3px; border-radius: 4px; background: rgba(128, 136, 152, 0.14); }")
        _v5.setToolTip('实时参数数值（双击同样可恢复默认值）')
        self._sliders[key] = (_v4, _v5, scale, default_val, fmt)
        _v0.double_clicked.connect(lambda k=key: self._reset_single_slider(k))
        _v5.double_clicked.connect(lambda k=key: self._reset_single_slider(k))
        _v4.sliderPressed.connect(self._capture_pre_drag_snapshot)
        _v4.valueChanged.connect(lambda raw_v, k=key: self._on_slider_changed(k, raw_v))
        _v4.sliderReleased.connect(self._commit_drag_snapshot)
        _v3.addWidget(_v0)
        _v3.addWidget(_v4, stretch=1)
        _v3.addWidget(_v5)
        parent_layout.addLayout(_v3)

    def _build_basic_group(self) -> QGroupBox:
        _v1 = QGroupBox('基础光影与白平衡（双击标签归零）')
        _v1.setMinimumWidth(0)
        _v2 = QVBoxLayout(_v1)
        _v2.setContentsMargins(8, 5, 8, 6)
        _v2.setSpacing(3)
        _v0 = QHBoxLayout()
        self.ai_awb_check = QCheckBox('启用 AI 智能自动白平衡')
        self.ai_awb_check.setToolTip('自动识别场景光源色偏并还原准确中性灰与自然人物肤色')
        self.ai_awb_check.toggled.connect(self._on_ai_awb_toggled)
        self.match_offset_badge = QLabel('')
        self.match_offset_badge.setToolTip('多图亮度基准拉平独立补偿值（点击「统一多图亮度」自动生成）')
        _v0.addWidget(self.ai_awb_check)
        _v0.addStretch(1)
        _v0.addWidget(self.match_offset_badge)
        _v2.addLayout(_v0)
        self._add_param_slider(_v2, 'ai_awb_strength', 'AI 校色强度', 0.0, 100.0, 85.0, scale=1.0, fmt='{:.0f}%', tooltip='AI 自动白平衡与原图色温融合比例 (0%–100%)')
        self._add_param_slider(_v2, 'temperature', '色温 (蓝/黄)', -100.0, 100.0, 0.0, tooltip='向左偏冷蓝，向右偏暖黄')
        self._add_param_slider(_v2, 'tint', '色调 (绿/洋红)', -100.0, 100.0, 0.0, tooltip='向左偏青绿，向右偏洋红')
        self._add_param_slider(_v2, 'exposure', '曝光 (EV)', -4.0, 4.0, 0.0, scale=100.0, fmt='{:+.2f}', tooltip='32 位线性光曝光档位（内置高光柔和滚降防死白）')
        self._add_param_slider(_v2, 'contrast', '对比度', -100.0, 100.0, 0.0, tooltip='围绕中灰支点的 S 型反差曲线')
        self._add_param_slider(_v2, 'highlights', '高光', -100.0, 100.0, 0.0, tooltip='负值追回礼服/天空过亮细节，正值提亮高光通透感')
        self._add_param_slider(_v2, 'shadows', '阴影', -100.0, 100.0, 0.0, tooltip='正值柔和提亮暗部发丝与褶皱细节，负值压实暗调')
        self._add_param_slider(_v2, 'vibrance', '自然饱和度', -100.0, 100.0, 0.0, tooltip='内置暖橙人物肤色保护掩码：鲜艳环境色的同时严防人脸变橘红')
        self._add_param_slider(_v2, 'saturation', '整体饱和度', -100.0, 100.0, 0.0, tooltip='全局色彩饱和度（-100 为纯粹黑白影调）')
        return _v1

    def _build_levels_channels_section(self) -> CollapsibleSection:
        _v1 = CollapsibleSection('色阶、曲线与通道精修', expanded=False)
        _v0 = _v1.body_layout
        self.levels_widget = LevelsWidget(parent=_v1)
        self.levels_widget.interaction_started.connect(self._capture_pre_drag_snapshot)
        self.levels_widget.levels_changed.connect(self._on_levels_widget_changed)
        self.levels_widget.interaction_finished.connect(self._commit_drag_snapshot)
        _v0.addWidget(self.levels_widget)
        self.curves_sync_multi_chk = QCheckBox('多选同步调曲线（灯箱选中多图时同时生效）')
        self.curves_sync_multi_chk.setChecked(True)
        self.curves_sync_multi_chk.setToolTip('勾选后，在底部灯箱 Ctrl/Shift 多选多张图片时拖拽曲线或选用预设，将实时同步应用至所有选中图片（支持一次 Ctrl+Z 整体撤销）')
        _v0.addWidget(self.curves_sync_multi_chk)
        self.curves_widget = CurvesWidget(parent=_v1)
        self.curves_widget.interaction_started.connect(self._capture_curves_pre_drag_snapshot)
        self.curves_widget.curves_changed.connect(self._on_curves_widget_changed)
        self.curves_widget.interaction_finished.connect(self._commit_curves_drag_snapshot)
        _v0.addWidget(self.curves_widget)
        self._add_param_slider(_v0, 'global_hue', '全局色相', -180.0, 180.0, 0.0, fmt='{:+.0f}°', tooltip='整体色轮旋转角度')
        self._add_param_slider(_v0, 'gain_r', '红通道增益 R', 0.2, 2.0, 1.0, scale=100.0, fmt='{:.2f}x', tooltip='独立调节红色通道乘数增益')
        self._add_param_slider(_v0, 'gain_g', '绿通道增益 G', 0.2, 2.0, 1.0, scale=100.0, fmt='{:.2f}x', tooltip='独立调节绿色通道乘数增益')
        self._add_param_slider(_v0, 'gain_b', '蓝通道增益 B', 0.2, 2.0, 1.0, scale=100.0, fmt='{:.2f}x', tooltip='独立调节蓝色通道乘数增益')
        return _v1

    def _build_hsl_section(self) -> CollapsibleSection:
        _v10 = CollapsibleSection('PS 360° 色环圆盘与 HSL 局部单色精修 / 着色', expanded=False)
        _v5 = _v10.body_layout
        _v12 = QHBoxLayout()
        _v12.setContentsMargins(0, 0, 0, 4)
        _v12.setSpacing(10)
        self.color_wheel = PsColorWheelWidget(diameter=138, parent=_v10)
        self.color_wheel.interaction_started.connect(self._capture_pre_drag_snapshot)
        self.color_wheel.color_picked.connect(self._on_color_wheel_picked)
        self.color_wheel.interaction_finished.connect(self._commit_drag_snapshot)
        _v12.addWidget(self.color_wheel)
        _v13 = QVBoxLayout()
        _v13.setSpacing(5)
        _v14 = QLabel('🎯 360° 任意颜色定位与着色')
        _v14.setStyleSheet('font-weight: 600;')
        _v13.addWidget(_v14)
        _v11 = QHBoxLayout()
        _v11.setSpacing(6)
        self.wheel_swatch_lbl = QLabel()
        self.wheel_swatch_lbl.setFixedSize(26, 26)
        self.wheel_swatch_lbl.setStyleSheet('background: #ff0000; border: 1px solid rgba(255,255,255,0.65); border-radius: 4px;')
        _v11.addWidget(self.wheel_swatch_lbl)
        self.wheel_hex_lbl = QLabel('0° · #FF3333')
        _v11.addWidget(self.wheel_hex_lbl, 1)
        _v13.addLayout(_v11)
        self.pick_color_dlg_btn = style_button(QPushButton('🎨 调色板 / 屏幕吸色…'))
        self.pick_color_dlg_btn.setMinimumWidth(0)
        self.pick_color_dlg_btn.setToolTip('打开完整调色板（支持光谱十字框、RGB/HSV 数值、#HTML 颜色码及屏幕任意位置吸色）')
        self.pick_color_dlg_btn.clicked.connect(lambda *_: self.open_ps_color_picker_dialog())
        _v13.addWidget(self.pick_color_dlg_btn)
        _v9 = style_button(QPushButton('重置色环精修与着色'))
        _v9.setMinimumWidth(0)
        _v9.clicked.connect(lambda *_: self._reset_custom_wheel_and_colorize())
        _v13.addWidget(_v9)
        _v13.addStretch(1)
        _v12.addLayout(_v13, 1)
        _v5.addLayout(_v12)
        self._add_param_slider(_v5, 'custom_hsl_range', '色域容差宽度', 8.0, 120.0, 30.0, fmt='{:.0f}°', tooltip='色环外圈扇形亮弧覆盖的半宽角度（越小越精准锁定单一颜色）')
        self._add_param_slider(_v5, 'custom_hsl_hue', '色环色相改色', -180.0, 180.0, 0.0, fmt='{:+.0f}°', tooltip='将色环选定色域旋转至任意新颜色（支持 -180°~+180° 跨全色环换色）')
        self._add_param_slider(_v5, 'custom_hsl_sat', '色环局部饱和', -100.0, 100.0, 0.0, tooltip='仅增减色环所选目标颜色区域的饱和度')
        self._add_param_slider(_v5, 'custom_hsl_lum', '色环局部明度', -100.0, 100.0, 0.0, tooltip='仅提亮或压暗色环所选目标颜色区域')
        self._add_param_slider(_v5, 'colorize_strength', 'PS 着色强度', 0.0, 100.0, 0.0, fmt='{:.0f}%', tooltip='类似 PS 色相/饱和度【着色(Colorize)】：配合选区可将白/黑/灰衣服保留明暗褶皱直接染成色环目标色')
        _v1 = QHBoxLayout()
        _v1.setContentsMargins(0, 6, 0, 2)
        self.hsl_active_label = QLabel(f'快捷七色域：{cg.HSL_BAND_LABELS[self._active_hsl_band]}色')
        self.hsl_active_label.setStyleSheet('font-weight: 600;')
        _v1.addWidget(self.hsl_active_label)
        _v1.addStretch(1)
        _v3 = QLabel('圆点右上白点 = 已精修')
        _v1.addWidget(_v3)
        _v5.addLayout(_v1)
        _v2 = QHBoxLayout()
        _v2.setContentsMargins(2, 0, 2, 2)
        _v2.setSpacing(6)
        self._hsl_btn_group = QButtonGroup(self)
        self._hsl_btn_group.setExclusive(True)
        self._hsl_band_btns: dict[str, HslColorDotButton] = {}
        for _v0 in cg.HSL_BAND_NAMES:
            _v4 = HslColorDotButton(_v0, cg.HSL_BAND_LABELS[_v0], HSL_SWATCH_COLORS[_v0], parent=_v10)
            _v4.setChecked(_v0 == self._active_hsl_band)
            _v4.clicked.connect(lambda *_, b=_v0: self._switch_hsl_band(b))
            self._hsl_btn_group.addButton(_v4)
            self._hsl_band_btns[_v0] = _v4
            _v2.addWidget(_v4)
        _v2.addStretch(1)
        _v5.addLayout(_v2)
        self._add_param_slider(_v5, 'hsl_hue', '局部色相 (H)', -100.0, 100.0, 0.0, tooltip='仅微调当前选中色域的色相倾向（不影响其他色域）')
        self._add_param_slider(_v5, 'hsl_sat', '局部饱和度 (S)', -100.0, 100.0, 0.0, tooltip='仅增减当前选中色域的鲜艳度（如单独压低背景绿植饱和度）')
        self._add_param_slider(_v5, 'hsl_lum', '局部明度 (L)', -100.0, 100.0, 0.0, tooltip='仅提亮或压暗当前选中色域（如橙色提亮使人物皮肤更白皙通透）')
        _v8 = QHBoxLayout()
        _v7 = style_button(QPushButton('重置当前色域'))
        _v7.setMinimumWidth(0)
        _v7.clicked.connect(lambda *_: self._reset_active_hsl_band())
        _v6 = style_button(QPushButton('重置全部 7 色域'))
        _v6.setMinimumWidth(0)
        _v6.clicked.connect(lambda *_: self._reset_all_hsl_bands())
        _v8.addWidget(_v7)
        _v8.addWidget(_v6)
        _v8.addStretch(1)
        _v5.addLayout(_v8)
        return _v10

    def _build_split_toning_section(self) -> CollapsibleSection:
        _v1 = CollapsibleSection('电影色彩分级 / 分离色调', expanded=False)
        _v0 = _v1.body_layout
        self._add_param_slider(_v0, 'highlight_hue', '高光色相', 0.0, 360.0, 42.0, fmt='{:.0f}°', tooltip='高光染色色相角（如 38°–45° 暖金高光）')
        self._add_param_slider(_v0, 'highlight_sat', '高光饱和度', 0.0, 100.0, 0.0, fmt='{:.0f}', tooltip='高光色调注入浓度')
        self._add_param_slider(_v0, 'shadow_hue', '阴影色相', 0.0, 360.0, 210.0, fmt='{:.0f}°', tooltip='暗部染色色相角（如 195°–215° 电影冷青暗部）')
        self._add_param_slider(_v0, 'shadow_sat', '阴影饱和度', 0.0, 100.0, 0.0, fmt='{:.0f}', tooltip='阴影色调注入浓度')
        self._add_param_slider(_v0, 'split_balance', '明暗平衡点', -100.0, 100.0, 0.0, tooltip='负值偏向阴影色彩主导，正值偏向高光色彩主导')
        return _v1

    def _build_skin_section(self) -> CollapsibleSection:
        _v7 = CollapsibleSection('智能修肤（净肤 / 补光 / 水润）', expanded=False)
        _v5 = _v7.body_layout
        _v2 = QGridLayout()
        _v2.setSpacing(4)
        self._skin_preset_btns: dict[str, QPushButton] = {}
        for _v3, _v6 in enumerate(SKIN_PRESETS):
            _v0 = style_button(QPushButton(_v6))
            _v0.setMinimumWidth(0)
            _v0.clicked.connect(lambda *_, n=_v6: self.apply_skin_preset(n))
            _v2.addWidget(_v0, _v3 // 2, _v3 % 2)
            self._skin_preset_btns[_v6] = _v0
        _v5.addLayout(_v2)
        for _v4, _v9, _v1, _v8 in SKIN_PARAM_SPECS:
            self._add_param_slider(_v5, _v4, _v9, 0.0, 100.0, _v1, fmt='{:.0f}%', tooltip=_v8)
        return _v7

    def _build_effects_lut_ref_section(self) -> CollapsibleSection:
        _v7 = CollapsibleSection('质感、3D LUT 与参考图吸色', expanded=False)
        _v2 = _v7.body_layout
        self._add_param_slider(_v2, 'clarity', '清晰度 (质感)', -100.0, 100.0, 0.0, tooltip='中间调局部微反差增强（强化刺绣与建筑立体感，负值柔肤柔焦）')
        self._add_param_slider(_v2, 'vignette', '镜头暗角', -100.0, 100.0, 0.0, tooltip='负值压暗画面四周聚拢视觉中心，正值提亮四角')
        self._add_param_slider(_v2, 'film_grain', '胶片颗粒', 0.0, 100.0, 0.0, fmt='{:.0f}', tooltip='模拟真实银盐胶片中间调微颗粒质感，消除数码塑料感')
        _v3 = QHBoxLayout()
        _v3.setSpacing(4)
        self.lut_path_edit = QLineEdit()
        self.lut_path_edit.setReadOnly(True)
        self.lut_path_edit.setMinimumWidth(60)
        self.lut_path_edit.setPlaceholderText('未加载 .cube LUT')
        _v4 = style_button(QPushButton('加载 LUT…'))
        _v4.setMinimumWidth(0)
        _v4.setToolTip('加载达芬奇 / Photoshop 标准 .cube 3D LUT（32 位三线性插值）')
        _v4.clicked.connect(lambda *_: self._pick_cube_lut())
        _v0 = style_button(QPushButton('清除'))
        _v0.setMinimumWidth(0)
        _v0.clicked.connect(lambda *_: self._clear_cube_lut())
        _v3.addWidget(self.lut_path_edit, stretch=1)
        _v3.addWidget(_v4)
        _v3.addWidget(_v0)
        _v2.addLayout(_v3)
        self._add_param_slider(_v2, 'lut_strength', 'LUT 混合强度', 0.0, 100.0, 100.0, fmt='{:.0f}%', tooltip='3D LUT 调色效果混合比例')
        self.ref_status_lbl = QLabel('参考图吸色：未吸取')
        self.ref_status_lbl.setWordWrap(True)
        _v2.addWidget(self.ref_status_lbl)
        _v6 = QHBoxLayout()
        _v6.setSpacing(4)
        _v5 = style_button(QPushButton('🎨 选择参考图吸色…'))
        _v5.setMinimumWidth(0)
        _v5.setToolTip('选取任意电影剧照或样片，提取其 LAB 色彩空间分布一键迁移到当前图')
        _v5.clicked.connect(lambda *_: self._pick_reference_color_image())
        _v1 = style_button(QPushButton('清除'))
        _v1.setMinimumWidth(0)
        _v1.clicked.connect(lambda *_: self._clear_reference_color())
        _v6.addWidget(_v5)
        _v6.addWidget(_v1)
        _v6.addStretch(1)
        _v2.addLayout(_v6)
        self._add_param_slider(_v2, 'ref_match_strength', '吸色迁移强度', 0.0, 100.0, 0.0, fmt='{:.0f}%', tooltip='向参考样片色调与影调靠拢的融合强度')
        return _v7

    def _build_bottom_export_bar(self) -> QVBoxLayout:
        self._last_export_dir: str = ''
        _v4 = QVBoxLayout()
        _v4.setContentsMargins(0, 2, 0, 0)
        _v4.setSpacing(4)
        _v0 = QHBoxLayout()
        _v0.setSpacing(6)
        _v2 = [('全部未淘汰图片', 'active'), ('仅当前选中图片', 'selected'), ('仅打星图片 (≥1★)', 'r1'), ('仅三星及以上精选 (≥3★)', 'r3'), ('仅五星精选 (5★)', 'r5')]
        self.export_scope_combo = LabeledComboBox(_v2, category='范围', tooltip='选择全分辨率批量导出的图片范围')
        _widen_labeled_combo(self.export_scope_combo, 224)
        _v0.addWidget(self.export_scope_combo)
        self.export_fmt_combo = LabeledComboBox([('PNG 无损', 'png'), ('WebP 高清', 'webp'), ('JPG 高画质', 'jpg')], tooltip='导出成片格式（推荐 PNG 无损保留 32 位浮点计算后的细腻渐变）', category='格式')
        _widen_labeled_combo(self.export_fmt_combo, 158)
        self.export_fmt_combo.set_value(str(self._cfg_get('color_studio.output_format', 'png')))
        _v0.addWidget(self.export_fmt_combo)
        self.export_dir_edit = QLineEdit(str(self._cfg_get('color_studio.output_dir', '') or ''))
        self.export_dir_edit.setPlaceholderText('导出目录（留空自动存入原图旁 graded/ 子目录）')
        self.export_dir_edit.setMinimumWidth(140)
        self.export_dir_edit.editingFinished.connect(lambda: self._cfg_set('color_studio.output_dir', self.export_dir_edit.text().strip()))
        try:
            _v1 = self.export_dir_edit.addAction(qta.icon('fa5s.folder-open'), QLineEdit.ActionPosition.TrailingPosition)
            _v1.setToolTip('浏览选择自定义导出目录')
            _v1.triggered.connect(lambda *_: self._pick_export_dir())
        except Exception:
            _log.debug('导出目录框尾随图标加载忽略异常', exc_info=True)
        _v0.addWidget(self.export_dir_edit, stretch=1)
        self.open_export_dir_btn = style_button(QPushButton('📂 打开导出目录'))
        self.open_export_dir_btn.setToolTip('在系统文件管理器中直接打开无损导出的目标目录（默认原图旁 graded/ 子目录）')
        self.open_export_dir_btn.clicked.connect(lambda *_: self.open_export_directory())
        _v0.addWidget(self.open_export_dir_btn)
        self.open_gallery_btn = style_button(QPushButton('🖼 产出图库'))
        self.open_gallery_btn.setToolTip('打开并刷新全局产出图库，双向浏览全部产出与调色导出成片')
        self.open_gallery_btn.clicked.connect(lambda *_: self.open_gallery_window())
        _v0.addWidget(self.open_gallery_btn)
        self.export_selected_btn = style_button(QPushButton('导出选中'))
        self.export_selected_btn.setToolTip('仅导出灯箱中当前选中的 1 张或多张图片（支持 Ctrl/Shift 多选；未选中时默认导出当前查看图）')
        self.export_selected_btn.clicked.connect(lambda *_: self.start_batch_export(scope_override='selected'))
        _v0.addWidget(self.export_selected_btn)
        self.export_btn = style_button(QPushButton('▶ 批量无损导出'), 'primary')
        self.export_btn.setToolTip('按左侧所选范围在后台多线程执行 32 位浮点全分辨率导出（绝不覆盖原图）')
        self.export_btn.clicked.connect(lambda *_: self.start_batch_export())
        _v0.addWidget(self.export_btn)
        self.stop_export_btn = style_button(QPushButton('⏹ 停止'))
        self.stop_export_btn.setEnabled(False)
        self.stop_export_btn.clicked.connect(lambda *_: self.stop_batch_export())
        _v0.addWidget(self.stop_export_btn)
        _v4.addLayout(_v0)
        _v3 = QHBoxLayout()
        _v3.setSpacing(8)
        self.status_label = QLabel('就绪 · 所有调色与星标自动保存在同名 .grade.json，原图 100% 零修改')
        self.status_label.setMinimumWidth(200)
        _v3.addWidget(self.status_label, stretch=1)
        self.export_progress = QProgressBar()
        self.export_progress.setFixedWidth(180)
        self.export_progress.setRange(0, 100)
        self.export_progress.setValue(0)
        _v3.addWidget(self.export_progress)
        _v4.addLayout(_v3)
        return _v4

    def _install_shortcuts(self) -> None:
        _v9 = QShortcut(QKeySequence('Ctrl+Z'), self)
        _v9.activated.connect(self.undo)
        _v5 = QShortcut(QKeySequence('Ctrl+Y'), self)
        _v5.activated.connect(self.redo)
        _v6 = QShortcut(QKeySequence('Ctrl+Shift+Z'), self)
        _v6.activated.connect(self.redo)
        _v1 = QShortcut(QKeySequence('Ctrl+Shift+C'), self)
        _v1.activated.connect(self.copy_current_grade)
        _v4 = QShortcut(QKeySequence('Ctrl+Shift+V'), self)
        _v4.activated.connect(self.paste_grade_to_selected)
        for _v10 in range(6):
            _v8 = QShortcut(QKeySequence(str(_v10)), self)
            _v8.activated.connect(lambda n=_v10: self.set_selected_rating(n))
        _v7 = QShortcut(QKeySequence('X'), self)
        _v7.activated.connect(self.toggle_selected_rejected)
        _v0 = QShortcut(QKeySequence('Ctrl+D'), self)
        _v0.activated.connect(self.commit_or_clear_selection)
        _v3 = QShortcut(QKeySequence('Ctrl+Shift+I'), self)
        _v3.activated.connect(self.invert_active_selection)
        _v2 = QShortcut(QKeySequence('Esc'), self)
        _v2.activated.connect(self.discard_active_selection)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Space and (not event.isAutoRepeat()):
            self.canvas.set_space_peeking(True)
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Space and (not event.isAutoRepeat()):
            self.canvas.set_space_peeking(False)
            event.accept()
            return
        super().keyReleaseEvent(event)

    def _on_pin_toggled(self, checked: bool) -> None:
        self.apply_always_on_top(bool(checked), persist=True)

    def apply_always_on_top(self, enabled: bool, *, persist: bool=True) -> None:
        self.always_on_top = bool(enabled)
        self.pin_btn.blockSignals(True)
        self.pin_btn.setChecked(self.always_on_top)
        self.pin_btn.blockSignals(False)
        _v0 = self.isVisible()
        set_always_on_top(self, self.always_on_top)
        if _v0:
            self.show()
        if persist:
            self._cfg_set(ALWAYS_ON_TOP_KEY, self.always_on_top)
        self.always_on_top_changed.emit(self.always_on_top)

    def _on_split_toggled(self, checked: bool) -> None:
        self.canvas.set_split_enabled(bool(checked))

    def _set_canvas_zoom_mode(self, mode: str) -> None:
        if mode == '100':
            self.canvas.zoom_to_100()
        else:
            self.canvas.zoom_to_fit()

    def _on_canvas_zoom_changed(self, zoom_val: float, is_fit: bool) -> None:
        _v1 = max(1, int(round(float(zoom_val) * 100.0)))
        _v0 = not is_fit and abs(float(zoom_val) - 1.0) < 0.015
        self.zoom_fit_btn.blockSignals(True)
        self.zoom_100_btn.blockSignals(True)
        self.zoom_fit_btn.setChecked(bool(is_fit))
        self.zoom_100_btn.setChecked(bool(_v0))
        self.zoom_fit_btn.blockSignals(False)
        self.zoom_100_btn.blockSignals(False)
        self.zoom_readout_label.setText(f'{_v1}%')

    def _set_status_msg(self, msg: str) -> None:
        self.status_label.setText(str(msg))

    def add_files(self, paths) -> int:
        _v4 = {os.path.normcase(_v7['path']) for _v7 in self.items}
        _v6: list[Path] = []
        for _v10 in paths or []:
            if not _v10:
                continue
            _v9 = Path(str(_v10)).expanduser()
            if _v9.is_file() and _v9.suffix.lower() in cg.SUPPORTED_IMAGE_EXTS:
                _v6.append(_v9.resolve())
            elif _v9.is_dir():
                try:
                    for _v12 in sorted(_v9.iterdir()):
                        if _v12.is_file() and _v12.suffix.lower() in cg.SUPPORTED_IMAGE_EXTS:
                            _v6.append(_v12.resolve())
                except OSError:
                    _log.debug('扫描调色目录忽略异常：%s', _v9, exc_info=True)
        _v0: list[str] = []
        _v5: str = str(_v6[0]) if _v6 else ''
        for _v1 in _v6:
            _v2 = str(_v1)
            _v8 = os.path.normcase(_v2)
            if _v8 in _v4:
                self._preview_worker.invalidate_cache(_v2)
                continue
            _v4.add(_v8)
            _v11 = cg.load_grade_sidecar(_v1)
            self.items.append({'path': _v2, 'record': _v11})
            _v0.append(_v2)
        _v14 = _v0[0] if _v0 else _v5
        if _v14:
            self._preview_worker.ensure_running()
            _v3 = str(self.filter_combo.currentData() or 'active')
            target_norm = os.path.normcase(_v14)
            _v13 = next((_v7 for _v7 in self.items if os.path.normcase(_v7['path']) == target_norm), None)
            if _v13 is not None and (not self._item_matches_filter(_v13, _v3)):
                self.filter_combo.blockSignals(True)
                self.filter_combo.set_value('all')
                self.filter_combo.blockSignals(False)
            self._rebuild_filmstrip_view(select_path=_v14)
            if _v0:
                self._start_thumb_decoding(_v0)
                self._set_status_msg(f'已载入 {len(_v0)} 张图片（当前灯箱共 {len(self.items)} 张）')
            else:
                self._schedule_preview_render(immediate=True, reset_view=True)
                self._set_status_msg(f'已定位并刷新图片预览：{Path(_v14).name}')
        return len(_v0)

    def clear_items(self) -> None:
        if self._is_exporting():
            QMessageBox.information(self, '导出进行中', '请等待或停止当前批量导出后再清空灯箱。')
            return
        self.items.clear()
        self._visible_indices.clear()
        self._current_index = -1
        self._active_local_params = cg.ColorGradeParams()
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._sync_undo_buttons()
        self.filmstrip.clear()
        self.canvas.clear_images()
        self._sync_selection_ui_state()
        self.histogram.set_histogram({})
        self.levels_widget.set_histogram({})
        self.curves_widget.set_histogram({})
        self._preview_worker.invalidate_cache()
        if self._large_preview_win is not None:
            self._large_preview_win._full_worker.clear_cache()
            self._sync_large_preview_window(force=True)
        self.film_count_label.setText('胶片灯箱（0 张）')
        self.qa_summary_label.setText('质检: 待运行')
        self._update_export_selected_btn_label()

    def remove_selected_items(self) -> int:
        if self._is_exporting():
            QMessageBox.information(self, '导出进行中', '请等待或停止当前导出后再移除图片。')
            return 0
        if self._qa_worker is not None and self._qa_worker.isRunning():
            QMessageBox.information(self, '质检进行中', '请等待或停止当前质检后再移除图片。')
            return 0
        if not self.items:
            return 0
        _v6 = self.selected_item_indices()
        if not _v6 and 0 <= self._current_index < len(self.items):
            _v6 = [self._current_index]
        if not _v6:
            QMessageBox.information(self, '移除选中', '请先在底部胶片灯箱中选中至少 1 张图片。')
            return 0
        _v4 = set(_v6)
        _v5 = len(_v4)
        if _v5 >= len(self.items):
            self.clear_items()
            self._set_status_msg(f'已从灯箱移除 {_v5} 张图片（磁盘原图与 .grade.json 均完整保留）')
            return _v5
        _v3 = ''
        if 0 <= self._current_index < len(self.items) and self._current_index not in _v4:
            _v3 = self.items[self._current_index]['path']
        else:
            _v0 = self._current_index if self._current_index >= 0 else min(_v4)
            for _v1 in range(_v0 + 1, len(self.items)):
                if _v1 not in _v4:
                    _v3 = self.items[_v1]['path']
                    break
            if not _v3:
                for _v1 in range(_v0 - 1, -1, -1):
                    if _v1 not in _v4:
                        _v3 = self.items[_v1]['path']
                        break
        self.items = [_v2 for _v1, _v2 in enumerate(self.items) if _v1 not in _v4]
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._sync_undo_buttons()
        self._active_local_params = cg.ColorGradeParams()
        self._current_index = -1
        self._rebuild_filmstrip_view(select_path=_v3)
        self._update_export_selected_btn_label()
        if self._large_preview_win is not None:
            self._sync_large_preview_window(preserve_zoom=False, force=True)
        self._set_status_msg(f'已从灯箱移除 {_v5} 张图片（剩余 {len(self.items)} 张，磁盘原图与 .grade.json 均完整保留）')
        return _v5

    def _on_dropped_paths(self, paths: list[str], *_extra) -> None:
        self.add_files(paths)

    def _pick_images(self) -> None:
        _v0, _ = QFileDialog.getOpenFileNames(self, '选择要调色的图片', '', '图片文件 (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)')
        if _v0:
            self.add_files(_v0)

    def _pick_directory(self) -> None:
        _v0 = QFileDialog.getExistingDirectory(self, '选择包含图片的目录')
        if _v0:
            self.add_files([_v0])

    def _start_thumb_decoding(self, paths: list[str]) -> None:
        if self._qa_worker is not None and self._qa_worker.isRunning():
            self._qa_worker.request_cancel()
            self._qa_worker.wait(1500)
        if self._thumb_worker is not None and self._thumb_worker.isRunning():
            self._thumb_worker.request_cancel()
            self._thumb_worker.wait(500)
        _v0 = [_v1 for _v1 in paths if _v1 not in self._thumb_cache]
        if not _v0:
            return
        _v2 = FilmstripThumbWorker(_v0, parent=self)
        _v2.thumb_ready.connect(self._on_thumb_decoded)
        self._thumb_worker = _v2
        _v2.start()

    def _on_thumb_decoded(self, path: str, qimg: QImage) -> None:
        _v0 = QIcon(QPixmap.fromImage(qimg))
        self._thumb_cache[path] = _v0
        for _v3, _v1 in enumerate(self._visible_indices):
            if 0 <= _v1 < len(self.items) and self.items[_v1]['path'] == path:
                _v2 = self.filmstrip.item(_v3)
                if _v2 is not None:
                    _v2.setIcon(_v0)

    @staticmethod
    def _format_film_caption(entry: dict) -> str:
        _v3 = Path(entry['path']).name
        _v6 = _v3 if len(_v3) <= 15 else _v3[:12] + '…'
        _v5: cg.ImageGradeRecord = entry['record']
        _v1: list[str] = []
        if entry.get('qa_error'):
            _v1.append('❌坏图')
        elif isinstance(_v5.qa_report, dict):
            _v4 = str(_v5.qa_report.get('summary_badge', '') or '').strip()
            if not _v4:
                _v4, _v0 = iqa.format_qa_badge_and_card(_v5.qa_report)
            _v1.append(_v4)
        elif _v5.has_adjustments():
            _v1.append('🎨')
        if _v5.rejected:
            _v1.append('[X]')
        elif _v5.rating > 0:
            _v1.append(f'{_v5.rating}★' if isinstance(_v5.qa_report, dict) else '★' * _v5.rating)
        _v2 = ' '.join(_v1)
        return f'{_v2}\n{_v6}' if _v2 else _v6

    @staticmethod
    def _format_film_tooltip(entry: dict) -> str:
        _v4: cg.ImageGradeRecord = entry['record']
        _v1 = str(entry['path'])
        _v3 = str(entry.get('qa_error') or '').strip()
        if _v3:
            return f'{_v1}\n\n❌ 质检读取失败（已跳过）：\n{_v3}'
        if not isinstance(_v4.qa_report, dict):
            return _v1
        _v2 = str(_v4.qa_report.get('tooltip_card', '') or '').strip()
        if not _v2:
            _v0, _v2 = iqa.format_qa_badge_and_card(_v4.qa_report)
        return f'{_v1}\n\n{_v2}'

    def _item_matches_filter(self, entry: dict, mode: str) -> bool:
        _v0: cg.ImageGradeRecord = entry['record']
        if mode == 'all':
            return True
        if _v0.rejected:
            return False
        if mode == 'graded':
            return _v0.has_adjustments()
        if mode == 'qa_high':
            return isinstance(_v0.qa_report, dict) and float(_v0.qa_report.get('overall_score', 0.0)) >= 85.0
        if mode == 'qa_color_outlier':
            return isinstance(_v0.qa_report, dict) and bool(_v0.qa_report.get('color_outlier'))
        if mode == 'qa_obj_outlier':
            return isinstance(_v0.qa_report, dict) and bool(_v0.qa_report.get('object_color_outlier'))
        if mode == 'qa_face_outlier':
            return isinstance(_v0.qa_report, dict) and bool(_v0.qa_report.get('identity_outlier'))
        if mode == 'qa_low':
            if not isinstance(_v0.qa_report, dict):
                return False
            return float(_v0.qa_report.get('overall_score', 100.0)) < 70.0 or bool(_v0.qa_report.get('color_outlier')) or bool(_v0.qa_report.get('object_color_outlier')) or bool(_v0.qa_report.get('identity_outlier')) or bool(_v0.qa_report.get('proportion_outlier')) or bool(_v0.qa_report.get('plastic_skin_warning')) or bool(_v0.qa_report.get('severe_issues'))
        if mode.startswith('r') and mode[1:].isdigit():
            return _v0.rating >= int(mode[1:])
        return True

    def _sorted_candidate_indices(self) -> list[int]:
        _v1 = str(self.sort_combo.currentData() or 'default') if hasattr(self, 'sort_combo') else 'default'
        _v0 = list(range(len(self.items)))
        if _v1 == 'qa_desc':
            _v0.sort(key=lambda i: float((self.items[i]['record'].qa_report or {}).get('overall_score', -1.0)), reverse=True)
        elif _v1 == 'qa_asc':
            _v0.sort(key=lambda i: float((self.items[i]['record'].qa_report or {}).get('overall_score', 999.0)))
        elif _v1 == 'de_desc':
            _v0.sort(key=lambda i: float((self.items[i]['record'].qa_report or {}).get('delta_e_2000', -1.0)), reverse=True)
        return _v0

    def _rebuild_filmstrip_view(self, select_path: str='') -> None:
        _v6 = str(self.filter_combo.currentData() or 'active')
        _v4 = select_path or (self.items[self._current_index]['path'] if 0 <= self._current_index < len(self.items) else '')
        self.filmstrip.blockSignals(True)
        self.filmstrip.clear()
        self._visible_indices.clear()
        _v7 = -1
        for _v3 in self._sorted_candidate_indices():
            _v2 = self.items[_v3]
            if not self._item_matches_filter(_v2, _v6):
                continue
            _v8 = len(self._visible_indices)
            self._visible_indices.append(_v3)
            _v5 = QListWidgetItem(self._format_film_caption(_v2))
            _v5.setToolTip(self._format_film_tooltip(_v2))
            _v0 = self._thumb_cache.get(_v2['path'])
            if _v0 is not None:
                _v5.setIcon(_v0)
            self.filmstrip.addItem(_v5)
            if _v4 and os.path.normcase(_v2['path']) == os.path.normcase(_v4):
                _v7 = _v8
        self.film_count_label.setText(f'胶片灯箱（显示 {len(self._visible_indices)} / 共 {len(self.items)} 张）')
        if self._visible_indices:
            _v1 = _v7 if _v7 >= 0 else 0
            self.filmstrip.setCurrentRow(_v1)
            self.filmstrip.blockSignals(False)
            self._on_filmstrip_row_changed(_v1)
        else:
            self.filmstrip.blockSignals(False)
            self._current_index = -1
            self.canvas.clear_images()
            self.histogram.set_histogram({})
            self.levels_widget.set_histogram({})
            self.curves_widget.set_histogram({})

    def _refresh_filmstrip_captions(self) -> None:
        for _v3, _v1 in enumerate(self._visible_indices):
            _v2 = self.filmstrip.item(_v3)
            if _v2 is not None and 0 <= _v1 < len(self.items):
                _v0 = self.items[_v1]
                _v2.setText(self._format_film_caption(_v0))
                _v2.setToolTip(self._format_film_tooltip(_v0))

    def selected_item_indices(self) -> list[int]:
        _v3 = sorted({_v0.row() for _v0 in self.filmstrip.selectedIndexes()})
        _v1 = [self._visible_indices[_v2] for _v2 in _v3 if 0 <= _v2 < len(self._visible_indices)]
        if not _v1 and 0 <= self._current_index < len(self.items):
            return [self._current_index]
        return _v1

    def _on_filmstrip_item_clicked(self, item: QListWidgetItem) -> None:
        _v1 = self.filmstrip.row(item)
        if not 0 <= _v1 < len(self._visible_indices):
            return
        if _v1 != self.filmstrip.currentRow():
            self.filmstrip.setCurrentRow(_v1)
            return
        _v0 = self._visible_indices[_v1]
        if _v0 != self._current_index or self.canvas._graded_pix is None:
            self._on_filmstrip_row_changed(_v1)

    def _on_filmstrip_row_changed(self, vis_row: int) -> None:
        if not 0 <= vis_row < len(self._visible_indices):
            return
        _v1 = self._visible_indices[vis_row]
        _v0 = _v1 != self._current_index
        if _v0:
            self._auto_commit_pending_selection_if_modified()
            self.canvas.clear_selection(emit_signal=False)
            self._active_local_params = cg.ColorGradeParams()
        self._current_index = _v1
        self._sync_selection_ui_state()
        _v2 = self._editing_params()
        if _v2 is not None:
            self._load_params_into_controls(_v2)
        self._schedule_preview_render(immediate=True, reset_view=_v0)

    @property
    def has_active_selection(self) -> bool:
        return cg.is_mask_non_empty(self.canvas.selection_mask)

    def _is_local_editing_context(self) -> bool:
        return self.has_active_selection or self._selection_tool != 'none'

    def _editing_params(self) -> cg.ColorGradeParams | None:
        _v0 = self._current_record()
        if _v0 is None:
            return None
        if self._is_local_editing_context():
            return self._active_local_params
        return _v0.params

    def _sync_selection_ui_state(self) -> None:
        _v0 = self.has_active_selection
        _v1 = self._is_local_editing_context()
        self._was_in_local_context = _v1
        self.invert_sel_btn.setEnabled(_v0)
        self.commit_sel_btn.setEnabled(_v0)
        self.discard_sel_btn.setEnabled(_v0)
        _v3 = self._current_record()
        _v2 = len(_v3.layers) if _v3 is not None else 0
        self.layers_badge_label.setText(f'局部层: {_v2}')
        if _v0:
            self.basic_group.setTitle('🎯 当前选区局部调色（Ctrl+D 提交固化）')
        elif self._selection_tool != 'none':
            self.basic_group.setTitle('🎯 局部选区模式（请在画布框选区域）')
        else:
            self.basic_group.setTitle('基础光影与白平衡（双击标签归零）')

    def select_marquee_tool(self, tool_name: str) -> None:
        _v5 = {'none', 'rect', 'ellipse', 'lasso', 'poly', 'wand'}
        _v4 = tool_name if tool_name in _v5 else 'none'
        self._selection_tool = _v4
        for _v2, _v0 in self._sel_tool_btns.items():
            _v0.blockSignals(True)
            _v0.setChecked(_v2 == _v4)
            _v0.blockSignals(False)
        self.canvas.set_selection_tool(_v4)
        if _v4 == 'none':
            self._auto_commit_pending_selection_if_modified()
            _v1 = self.has_active_selection
            if _v1:
                self.canvas.clear_selection(emit_signal=False)
            self._active_local_params = cg.ColorGradeParams()
            self._sync_selection_ui_state()
            _v3 = self._current_record()
            if _v3 is not None:
                self._load_params_into_controls(_v3.params)
            if _v1:
                self._schedule_preview_render(immediate=True)
            self._set_status_msg('已切回【无选区(全图)】全局调色模式')
        else:
            if not self.has_active_selection:
                self._active_local_params = cg.ColorGradeParams()
            self._sync_selection_ui_state()
            self._load_params_into_controls(self._active_local_params)
            self._set_status_msg('选区模式已启用：画布建选区（Shift加选/Alt减选）→ 右侧实时调色 → Ctrl+D 提交')

    def _on_canvas_selection_changed(self, mask: np.ndarray | None, op: str) -> None:
        _v3 = cg.is_mask_non_empty(mask)
        if _v3:
            if self._selection_tool == 'none':
                self._selection_tool = 'rect'
                for _v4, _v0 in self._sel_tool_btns.items():
                    _v0.blockSignals(True)
                    _v0.setChecked(_v4 == 'rect')
                    _v0.blockSignals(False)
                self.canvas.set_selection_tool('rect')
            if not self._was_in_local_context:
                self._active_local_params = cg.ColorGradeParams()
            self._sync_selection_ui_state()
            self._load_params_into_controls(self._active_local_params)
            _v5 = int(np.count_nonzero(mask))
            self._set_status_msg(f'蚂蚁线选区就绪（{op} · {_v5} px）：右侧滑块仅作用于选区内，按 Ctrl+D 提交')
            if self._active_local_params.is_modified():
                self._schedule_preview_render(immediate=True)
        else:
            _v2 = self._active_local_params.is_modified()
            self._active_local_params = cg.ColorGradeParams()
            self._sync_selection_ui_state()
            _v1 = self._editing_params()
            if _v1 is not None:
                self._load_params_into_controls(_v1)
            if _v2:
                self._schedule_preview_render(immediate=True)
            self._set_status_msg('已清空当前蚂蚁线选区')

    def _on_canvas_magic_wand(self, ix: int, iy: int, op: str) -> None:
        if not 0 <= self._current_index < len(self.items):
            return
        _v3 = self.items[self._current_index]['path']
        _v4 = self._preview_worker.get_magic_wand_reference_u8(_v3)
        if _v4 is None:
            return
        _v5, _v6 = _v4.shape[:2]
        _v0, _v2 = self.canvas.image_pixel_size()
        if _v0 > 0 and _v2 > 0 and (_v5 != _v0 or _v6 != _v2):
            _v7 = max(0, min(_v6 - 1, int(round(ix * _v6 / float(_v2)))))
            _v8 = max(0, min(_v5 - 1, int(round(iy * _v5 / float(_v0)))))
        else:
            _v7 = max(0, min(_v6 - 1, int(ix)))
            _v8 = max(0, min(_v5 - 1, int(iy)))
        _v9 = float(self.wand_tol_slider.value())
        _v10 = cg.build_magic_wand_mask(_v4, _v7, _v8, tolerance=_v9, contiguous=True)
        _v1 = cg.combine_selection_masks(self.canvas.selection_mask, _v10, op)
        self.canvas.set_selection_mask(_v1, emit_signal=True, op=op)

    def _on_feather_changed(self) -> None:
        if self.has_active_selection and self._active_local_params.is_modified():
            self._schedule_preview_render()

    def invert_active_selection(self) -> bool:
        if not self.has_active_selection:
            return False
        _v0 = cg.invert_selection_mask(self.canvas.selection_mask)
        self.canvas.set_selection_mask(_v0, emit_signal=True, op='invert')
        self._schedule_preview_render(immediate=True)
        self._set_status_msg('✓ 已反选当前蚂蚁线选区（Ctrl+Shift+I）')
        return True

    def discard_active_selection(self) -> bool:
        if self.canvas.selection_tool == 'poly' and self.canvas._poly_pts:
            self.canvas._poly_pts.clear()
            self.canvas.update()
            return True
        if not self.has_active_selection:
            return False
        _v1 = self._active_local_params.is_modified()
        self.canvas.clear_selection(emit_signal=False)
        self._active_local_params = cg.ColorGradeParams()
        self._sync_selection_ui_state()
        _v0 = self._editing_params()
        if _v0 is not None:
            self._load_params_into_controls(_v0)
        if _v1:
            self._schedule_preview_render(immediate=True)
        self._set_status_msg('✕ 已取消当前未提交选区，右侧局部滑块已归零')
        return True

    def _auto_commit_pending_selection_if_modified(self) -> bool:
        if 0 <= self._current_index < len(self.items) and self.has_active_selection and self._active_local_params.is_modified():
            return self.commit_or_clear_selection()
        return False

    def commit_or_clear_selection(self) -> bool:
        if not self.has_active_selection or not 0 <= self._current_index < len(self.items):
            self._active_local_params = cg.ColorGradeParams()
            if self._is_local_editing_context():
                self._load_params_into_controls(self._active_local_params)
            return False
        _v3 = self.items[self._current_index]
        _v8: cg.ImageGradeRecord = _v3['record']
        _v7 = self.canvas.selection_mask
        _v1 = False
        if _v7 is not None and self._active_local_params.is_modified():
            _v0 = self._snapshot_indices([self._current_index])
            _v2 = cg.encode_mask_zlib_b64(_v7)
            _v5 = float(self.feather_spin.value())
            _v6 = cg.LocalGradeLayer(name=f'局部选区 #{len(_v8.layers) + 1}', params=self._active_local_params.clone(), mask=_v2, feather=_v5, enabled=True).normalized()
            _v8.layers.append(_v6)
            self._push_undo_snapshot(_v0)
            self._persist_sidecar_quiet(_v3['path'], _v8)
            self._refresh_filmstrip_captions()
            _v1 = True
        self.canvas.clear_selection(emit_signal=False)
        self._active_local_params = cg.ColorGradeParams()
        self._sync_selection_ui_state()
        _v4 = self._editing_params()
        if _v4 is not None:
            self._load_params_into_controls(_v4)
        self._schedule_preview_render(immediate=True)
        if _v1:
            self._set_status_msg(f'✓ 已提交固化第 {len(_v8.layers)} 层局部选区调色至 .grade.json（滑块已归零，可继续框选叠加或按 Ctrl+Z 撤销整层）')
        else:
            self._set_status_msg('已取消当前选区（选区内未修改参数，未新增图层）')
        return True

    def _current_record(self) -> cg.ImageGradeRecord | None:
        if 0 <= self._current_index < len(self.items):
            return self.items[self._current_index]['record']
        return None

    def _snapshot_indices(self, indices: list[int]) -> dict[str, dict]:
        _v4: dict[str, dict] = {}
        for _v0 in indices:
            if 0 <= _v0 < len(self.items):
                _v1 = self.items[_v0]
                _v3: cg.ImageGradeRecord = _v1['record']
                _v4[_v1['path']] = {'params': _v3.params.to_dict(), 'layers': [_v2.to_dict() for _v2 in _v3.layers or []], 'qa_report': copy.deepcopy(_v3.qa_report), 'rating': _v3.rating, 'rejected': _v3.rejected}
        return _v4

    def _push_undo_snapshot(self, before_snap: dict[str, dict]) -> None:
        if not before_snap:
            return
        self._undo_stack.append(before_snap)
        if len(self._undo_stack) > MAX_UNDO_STEPS:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._sync_undo_buttons()

    def _apply_snapshot_dict(self, snap: dict[str, dict]) -> None:
        _v0 = {_v2['path']: _v2 for _v2 in self.items}
        for _v4, _v8 in snap.items():
            _v2 = _v0.get(_v4)
            if _v2 is None:
                continue
            _v5 = _v8.get('layers')
            _v3 = [cg.LocalGradeLayer.from_dict(_v9) for _v9 in _v5 if isinstance(_v9, dict)] if isinstance(_v5, list) else []
            _v6 = _v8.get('qa_report')
            if _v6 is None and isinstance(_v2['record'].qa_report, dict):
                _v6 = copy.deepcopy(_v2['record'].qa_report)
            _v7 = cg.ImageGradeRecord(params=cg.ColorGradeParams.from_dict(_v8['params']), layers=_v3, qa_report=_v6 if isinstance(_v6, dict) else None, rating=int(_v8.get('rating', 0)), rejected=bool(_v8.get('rejected', False))).normalized()
            _v2['record'] = _v7
            self._persist_sidecar_quiet(_v4, _v7)
        self._sync_selection_ui_state()
        _v1 = self._editing_params()
        if _v1 is not None:
            self._load_params_into_controls(_v1)
            self._schedule_preview_render(immediate=True)
        self._refresh_filmstrip_captions()

    def _sync_undo_buttons(self) -> None:
        self.undo_btn.setEnabled(len(self._undo_stack) > 0)
        self.redo_btn.setEnabled(len(self._redo_stack) > 0)

    def undo(self) -> bool:
        if not self._undo_stack:
            return False
        _v4 = self._undo_stack.pop()
        _v0 = [_v2 for _v2, _v3 in enumerate(self.items) if _v3['path'] in _v4]
        _v1 = self._snapshot_indices(_v0)
        self._redo_stack.append(_v1)
        self._apply_snapshot_dict(_v4)
        self._sync_undo_buttons()
        self._set_status_msg('↶ 已撤销上一步调色操作')
        return True

    def redo(self) -> bool:
        if not self._redo_stack:
            return False
        _v4 = self._redo_stack.pop()
        _v0 = [_v2 for _v2, _v3 in enumerate(self.items) if _v3['path'] in _v4]
        _v1 = self._snapshot_indices(_v0)
        self._undo_stack.append(_v1)
        self._apply_snapshot_dict(_v4)
        self._sync_undo_buttons()
        self._set_status_msg('↷ 已重做调色操作')
        return True

    def _capture_pre_drag_snapshot(self) -> None:
        if self._is_local_editing_context():
            self._pre_drag_snapshot = None
            return
        if 0 <= self._current_index < len(self.items):
            self._pre_drag_snapshot = self._snapshot_indices([self._current_index])

    def _commit_drag_snapshot(self) -> None:
        if self._is_local_editing_context():
            self._pre_drag_snapshot = None
            return
        if self._pre_drag_snapshot is not None and 0 <= self._current_index < len(self.items):
            _v0 = self._snapshot_indices([self._current_index])
            if _v0 != self._pre_drag_snapshot:
                self._push_undo_snapshot(self._pre_drag_snapshot)
                _v1 = self.items[self._current_index]
                self._persist_sidecar_quiet(_v1['path'], _v1['record'])
                self._refresh_filmstrip_captions()
        self._pre_drag_snapshot = None

    def _persist_sidecar_quiet(self, path: str, rec: cg.ImageGradeRecord) -> None:
        try:
            cg.save_grade_sidecar(path, rec, luts_dir=resolve_luts_dir(self.ctx))
        except Exception:
            _log.warning('保存伴生 .grade.json 失败：%s', path, exc_info=True)

    def _load_params_into_controls(self, p: cg.ColorGradeParams) -> None:
        self._updating_sliders = True
        try:
            self.ai_awb_check.setChecked(p.ai_awb_enabled)
            if abs(p.auto_exposure_offset) > 0.001:
                self.match_offset_badge.setText(f'亮度拉平 {p.auto_exposure_offset:+.2f} EV')
            else:
                self.match_offset_badge.setText('')
            _v2 = {'ai_awb_strength': p.ai_awb_strength * 100.0, 'temperature': p.temperature, 'tint': p.tint, 'exposure': p.exposure, 'contrast': p.contrast, 'highlights': p.highlights, 'shadows': p.shadows, 'vibrance': p.vibrance, 'saturation': p.saturation, 'level_black': p.level_black, 'level_gamma': p.level_gamma, 'level_white': p.level_white, 'global_hue': p.global_hue, 'gain_r': p.gain_r, 'gain_g': p.gain_g, 'gain_b': p.gain_b, 'highlight_hue': p.highlight_hue, 'highlight_sat': p.highlight_sat, 'shadow_hue': p.shadow_hue, 'shadow_sat': p.shadow_sat, 'split_balance': p.split_balance, 'clarity': p.clarity, 'vignette': p.vignette, 'film_grain': p.film_grain, **{_v4: getattr(p, _v4) for _v4, *_ in SKIN_PARAM_SPECS}, 'lut_strength': p.lut_strength * 100.0, 'ref_match_strength': p.ref_match_strength * 100.0, 'custom_hsl_range': p.custom_hsl_range, 'custom_hsl_hue': p.custom_hsl_hue, 'custom_hsl_sat': p.custom_hsl_sat, 'custom_hsl_lum': p.custom_hsl_lum, 'colorize_strength': p.colorize_strength}
            _v1 = p.hsl.get(self._active_hsl_band, {'hue': 0.0, 'sat': 0.0, 'lum': 0.0})
            _v2['hsl_hue'] = _v1['hue']
            _v2['hsl_sat'] = _v1['sat']
            _v2['hsl_lum'] = _v1['lum']
            for _v4, _v8 in _v2.items():
                if _v4 not in self._sliders:
                    continue
                _v7, _v9, _v6, _v0, _v3 = self._sliders[_v4]
                _v7.blockSignals(True)
                _v7.setValue(int(round(_v8 * _v6)))
                _v7.blockSignals(False)
                _v9.setText(_format_slider_readout(_v8, _v3))
            _v5 = p.lut_name or (Path(p.lut_path).name if p.lut_path else '')
            self.lut_path_edit.setText(_v5)
            self.lut_path_edit.setToolTip(f'内置仓库相对名: {p.lut_name}' if p.lut_name else p.lut_path or '未加载 .cube LUT')
            self.ref_status_lbl.setText('参考图吸色：✓ 已提取 LAB 色彩特征' if p.ref_color_stats is not None else '参考图吸色：未吸取')
            if hasattr(self, 'levels_widget'):
                self.levels_widget.set_levels(p.levels)
            if hasattr(self, 'curves_widget'):
                self.curves_widget.set_curves(p.curves)
            self._refresh_color_wheel_ui(p)
            self._refresh_hsl_band_indicators(p)
        finally:
            self._updating_sliders = False

    def _refresh_hsl_band_indicators(self, p: cg.ColorGradeParams) -> None:
        for _v1, _v2 in self._hsl_band_btns.items():
            _v6 = p.hsl.get(_v1, {})
            _v0 = any((abs(float(v)) > 0.5 for v in _v6.values()))
            _v2.set_has_adjustment(_v0)
        if hasattr(self, 'hsl_active_label'):
            _v4 = p.hsl.get(self._active_hsl_band, {})
            _v3 = any((abs(float(v)) > 0.5 for v in _v4.values()))
            _v5 = '（已精修）' if _v3 else ''
            self.hsl_active_label.setText(f'快捷七色域：{cg.HSL_BAND_LABELS[self._active_hsl_band]}色{_v5}')

    def _refresh_color_wheel_ui(self, p: cg.ColorGradeParams) -> None:
        if not hasattr(self, 'color_wheel'):
            return
        _v2 = p.colorize_sat if p.colorize_strength > 0.5 else max(35.0, p.colorize_sat)
        self.color_wheel.set_state(p.custom_hsl_center, _v2, p.custom_hsl_range)
        _v1 = QColor.fromHsvF(p.custom_hsl_center % 360.0 / 360.0, max(0.15, min(1.0, p.colorize_sat / 100.0)), 1.0)
        _v0 = _v1.name().upper()
        self.wheel_swatch_lbl.setStyleSheet(f'background: {_v0}; border: 1px solid rgba(255,255,255,0.7); border-radius: 4px;')
        self.wheel_hex_lbl.setText(f'{p.custom_hsl_center:.0f}° · {_v0}')

    def _on_color_wheel_picked(self, hue_deg: float, sat_pct: float) -> None:
        if self._updating_sliders:
            return
        _v0 = self._editing_params()
        if _v0 is None:
            return
        _v0.custom_hsl_center = float(hue_deg) % 360.0
        _v0.colorize_hue = float(hue_deg) % 360.0
        _v0.colorize_sat = float(sat_pct)
        self._refresh_color_wheel_ui(_v0)
        if self._is_local_editing_context():
            if self.has_active_selection:
                self._schedule_preview_render()
            return
        self._schedule_preview_render()

    def open_ps_color_picker_dialog(self) -> bool:
        _v1 = self._editing_params()
        if _v1 is None:
            return False
        _v2 = QColor.fromHsvF(_v1.custom_hsl_center % 360.0 / 360.0, max(0.0, min(1.0, _v1.colorize_sat / 100.0)), 1.0)
        _v0 = QColorDialog.getColor(_v2, self, '选择目标精修或着色颜色（支持屏幕吸色与 #HTML 颜色码）', QColorDialog.ColorDialogOption.DontUseNativeDialog)
        if not _v0.isValid():
            return False
        self.apply_picked_qcolor(_v0)
        return True

    def apply_picked_qcolor(self, chosen: QColor) -> None:
        _v1 = self._editing_params()
        if _v1 is None or not chosen.isValid():
            return
        _v2 = chosen.hsvHueF()
        _v3 = 0.0 if _v2 < 0.0 else _v2 * 360.0 % 360.0
        _v5 = max(5.0, min(100.0, chosen.hsvSaturationF() * 100.0))
        if self._is_local_editing_context():
            _v1.custom_hsl_center = round(_v3, 1)
            _v1.colorize_hue = round(_v3, 1)
            _v1.colorize_sat = round(_v5, 1)
            self._refresh_color_wheel_ui(_v1)
            if self.has_active_selection:
                self._schedule_preview_render(immediate=True)
            return
        _v0 = self._snapshot_indices([self._current_index])
        _v1.custom_hsl_center = round(_v3, 1)
        _v1.colorize_hue = round(_v3, 1)
        _v1.colorize_sat = round(_v5, 1)
        self._push_undo_snapshot(_v0)
        self._refresh_color_wheel_ui(_v1)
        _v4 = self.items[self._current_index]
        self._persist_sidecar_quiet(_v4['path'], _v4['record'])
        self._refresh_filmstrip_captions()
        self._schedule_preview_render(immediate=True)

    def _reset_custom_wheel_and_colorize(self) -> None:
        _v1 = self._editing_params()
        if _v1 is None:
            return
        if self._is_local_editing_context():
            _v1.custom_hsl_range = 30.0
            _v1.custom_hsl_hue = 0.0
            _v1.custom_hsl_sat = 0.0
            _v1.custom_hsl_lum = 0.0
            _v1.colorize_strength = 0.0
            self._load_params_into_controls(_v1)
            if self.has_active_selection:
                self._schedule_preview_render(immediate=True)
            return
        _v2 = self._current_record()
        _v0 = self._snapshot_indices([self._current_index])
        _v2.params.custom_hsl_range = 30.0
        _v2.params.custom_hsl_hue = 0.0
        _v2.params.custom_hsl_sat = 0.0
        _v2.params.custom_hsl_lum = 0.0
        _v2.params.colorize_strength = 0.0
        self._push_undo_snapshot(_v0)
        self._load_params_into_controls(_v2.params)
        self._persist_sidecar_quiet(self.items[self._current_index]['path'], _v2)
        self._refresh_filmstrip_captions()
        self._schedule_preview_render(immediate=True)

    def _write_single_param_to_record(self, key: str, real_val: float) -> None:
        _v0 = self._editing_params()
        if _v0 is None:
            return
        if key == 'ai_awb_strength':
            _v0.ai_awb_strength = real_val / 100.0
        elif key == 'lut_strength':
            _v0.lut_strength = real_val / 100.0
        elif key == 'ref_match_strength':
            _v0.ref_match_strength = real_val / 100.0
        elif key in ('hsl_hue', 'hsl_sat', 'hsl_lum'):
            _v1 = key.split('_', 1)[1]
            _v0.hsl.setdefault(self._active_hsl_band, {'hue': 0.0, 'sat': 0.0, 'lum': 0.0})[_v1] = real_val
            self._refresh_hsl_band_indicators(_v0)
        elif hasattr(_v0, key):
            setattr(_v0, key, real_val)
            if key == 'custom_hsl_range':
                self._refresh_color_wheel_ui(_v0)

    def _on_slider_changed(self, key: str, raw_int: int) -> None:
        if key not in self._sliders:
            return
        _v1, _v9, _v8, _v0, _v3 = self._sliders[key]
        _v6 = raw_int / float(_v8)
        _v9.setText(_format_slider_readout(_v6, _v3))
        if self._updating_sliders:
            return
        _v7 = self._current_record()
        if _v7 is None:
            return
        if self._is_local_editing_context():
            self._write_single_param_to_record(key, _v6)
            if self.has_active_selection:
                self._schedule_preview_render()
            else:
                self._set_status_msg('提示：当前处于选区工具模式，请先在画布框选/点选蚂蚁线选区以实时预览局部调色')
            return
        if key.startswith('skin_') and _v7.params.skin_strength <= 0 and (key != 'skin_strength'):
            self._set_status_msg('提示：修肤尚未开启，请先点一个修肤预设或调高「整体强度」')
        _v4 = self._pre_drag_snapshot is not None
        _v2 = None if _v4 else self._snapshot_indices([self._current_index])
        self._write_single_param_to_record(key, _v6)
        if _v2 is not None:
            self._push_undo_snapshot(_v2)
            _v5 = self.items[self._current_index]
            self._persist_sidecar_quiet(_v5['path'], _v5['record'])
            self._refresh_filmstrip_captions()
        self._schedule_preview_render()

    def _reset_single_slider(self, key: str) -> None:
        if key not in self._sliders or self._current_record() is None:
            return
        _v4, _v1, _v3, _v2, _v0 = self._sliders[key]
        _v5 = int(round(_v2 * _v3))
        if _v4.value() == _v5:
            return
        self._pre_drag_snapshot = None
        _v4.setValue(_v5)

    def _on_levels_widget_changed(self, new_levels: dict) -> None:
        if self._updating_sliders:
            return
        _v1 = self._editing_params()
        if _v1 is None:
            return
        if self._is_local_editing_context():
            _v1.levels = cg._normalize_levels_dict(new_levels)
            if self.has_active_selection:
                self._schedule_preview_render()
            else:
                self._set_status_msg('提示：当前处于选区工具模式，请先在画布框选蚂蚁线选区以实时预览局部色阶')
            return
        _v2 = self._pre_drag_snapshot is not None
        _v0 = None if _v2 else self._snapshot_indices([self._current_index])
        _v1.levels = cg._normalize_levels_dict(new_levels)
        if _v0 is not None:
            self._push_undo_snapshot(_v0)
            _v3 = self.items[self._current_index]
            self._persist_sidecar_quiet(_v3['path'], _v3['record'])
            self._refresh_filmstrip_captions()
        self._schedule_preview_render()

    def _curve_edit_target_indices(self) -> list[int]:
        if not 0 <= self._current_index < len(self.items):
            return []
        _v1 = getattr(self, 'curves_sync_multi_chk', None)
        if _v1 is not None and _v1.isChecked():
            _v0 = self.selected_item_indices()
            if len(_v0) >= 2:
                if self._current_index not in _v0:
                    return [self._current_index, *_v0]
                return _v0
        return [self._current_index]

    def _capture_curves_pre_drag_snapshot(self) -> None:
        if self._is_local_editing_context():
            self._pre_drag_snapshot = None
            self._pre_drag_curve_indices: list[int] = []
            return
        _v0 = self._curve_edit_target_indices()
        if _v0:
            self._pre_drag_curve_indices = list(_v0)
            self._pre_drag_snapshot = self._snapshot_indices(_v0)
        else:
            self._pre_drag_curve_indices = []
            self._pre_drag_snapshot = None

    def _commit_curves_drag_snapshot(self) -> None:
        if self._is_local_editing_context():
            self._pre_drag_snapshot = None
            self._pre_drag_curve_indices = []
            return
        _v4 = getattr(self, '_pre_drag_curve_indices', []) or self._curve_edit_target_indices()
        _v5 = [_v1 for _v1 in _v4 if 0 <= _v1 < len(self.items)]
        if self._pre_drag_snapshot is not None and _v5:
            _v0 = self._snapshot_indices(_v5)
            if _v0 != self._pre_drag_snapshot:
                self._push_undo_snapshot(self._pre_drag_snapshot)
                for _v2 in _v5:
                    _v3 = self.items[_v2]
                    self._persist_sidecar_quiet(_v3['path'], _v3['record'])
                self._refresh_filmstrip_captions()
                if len(_v5) > 1:
                    self._set_status_msg(f'✓ 曲线已同步应用至 {len(_v5)} 张选中图片（Ctrl+Z 可一键撤销）')
        self._pre_drag_snapshot = None
        self._pre_drag_curve_indices = []

    def _on_curves_widget_changed(self, new_curves: dict) -> None:
        if self._updating_sliders:
            return
        _v2 = self._editing_params()
        if _v2 is None:
            return
        if self._is_local_editing_context():
            _v2.curves = cg._normalize_curves_dict(new_curves)
            if self.has_active_selection:
                self._schedule_preview_render()
            else:
                self._set_status_msg('提示：当前处于选区工具模式，请先在画布框选蚂蚁线选区以实时预览局部曲线')
            return
        _v5 = self._pre_drag_snapshot is not None
        _v10 = getattr(self, '_pre_drag_curve_indices', []) if _v5 else self._curve_edit_target_indices()
        _v11 = [_v3 for _v3 in _v10 if 0 <= _v3 < len(self.items)] or [self._current_index]
        _v0 = None if _v5 else self._snapshot_indices(_v11)
        _v7 = cg._normalize_curves_dict(new_curves)
        for _v4 in _v11:
            self.items[_v4]['record'].params.curves = {_v1: [list(_v8) for _v8 in _v9] for _v1, _v9 in _v7.items()}
        if _v0 is not None:
            self._push_undo_snapshot(_v0)
            for _v4 in _v11:
                _v6 = self.items[_v4]
                self._persist_sidecar_quiet(_v6['path'], _v6['record'])
            self._refresh_filmstrip_captions()
            if len(_v11) > 1:
                self._set_status_msg(f'✓ 曲线已同步应用并保存至 {len(_v11)} 张选中图片（Ctrl+Z 可一键撤销）')
        self._schedule_preview_render()

    def _on_ai_awb_toggled(self, checked: bool) -> None:
        if self._updating_sliders or self._current_record() is None:
            return
        if self._is_local_editing_context():
            self._active_local_params.ai_awb_enabled = bool(checked)
            if self.has_active_selection:
                self._schedule_preview_render(immediate=True)
            return
        _v0 = self._snapshot_indices([self._current_index])
        _v2 = self._current_record()
        _v2.params.ai_awb_enabled = bool(checked)
        self._push_undo_snapshot(_v0)
        _v1 = self.items[self._current_index]
        self._persist_sidecar_quiet(_v1['path'], _v2)
        self._refresh_filmstrip_captions()
        self._schedule_preview_render(immediate=True)

    def _switch_hsl_band(self, band: str) -> None:
        self._active_hsl_band = band
        if hasattr(self, 'hsl_active_label'):
            self.hsl_active_label.setText(f'快捷七色域：{cg.HSL_BAND_LABELS[self._active_hsl_band]}色')
        _v2 = self._editing_params()
        if _v2 is not None:
            _v1, _v0 = cg.HSL_BAND_CENTERS.get(band, (0.0, 30.0))
            _v2.custom_hsl_center = _v1
            _v2.colorize_hue = _v1
            self._load_params_into_controls(_v2)

    def _reset_active_hsl_band(self) -> None:
        _v1 = self._editing_params()
        if _v1 is None:
            return
        if self._is_local_editing_context():
            _v1.hsl[self._active_hsl_band] = {'hue': 0.0, 'sat': 0.0, 'lum': 0.0}
            self._load_params_into_controls(_v1)
            if self.has_active_selection:
                self._schedule_preview_render(immediate=True)
            return
        _v2 = self._current_record()
        _v0 = self._snapshot_indices([self._current_index])
        _v2.params.hsl[self._active_hsl_band] = {'hue': 0.0, 'sat': 0.0, 'lum': 0.0}
        self._push_undo_snapshot(_v0)
        self._load_params_into_controls(_v2.params)
        self._persist_sidecar_quiet(self.items[self._current_index]['path'], _v2)
        self._refresh_filmstrip_captions()
        self._schedule_preview_render(immediate=True)

    def _reset_all_hsl_bands(self) -> None:
        _v1 = self._editing_params()
        if _v1 is None:
            return
        if self._is_local_editing_context():
            _v1.hsl = cg.default_hsl_dict()
            self._load_params_into_controls(_v1)
            if self.has_active_selection:
                self._schedule_preview_render(immediate=True)
            return
        _v2 = self._current_record()
        _v0 = self._snapshot_indices([self._current_index])
        _v2.params.hsl = cg.default_hsl_dict()
        self._push_undo_snapshot(_v0)
        self._load_params_into_controls(_v2.params)
        self._persist_sidecar_quiet(self.items[self._current_index]['path'], _v2)
        self._refresh_filmstrip_captions()
        self._schedule_preview_render(immediate=True)

    def trigger_ai_auto_white_balance(self) -> None:
        if self._is_local_editing_context() and self._current_record() is not None:
            self._active_local_params.ai_awb_enabled = True
            if self._active_local_params.ai_awb_strength < 0.15:
                self._active_local_params.ai_awb_strength = 0.85
            self._load_params_into_controls(self._active_local_params)
            if self.has_active_selection:
                self._schedule_preview_render(immediate=True)
            self._set_status_msg('✨ 已为当前局部选区启用 AI 智能自动白平衡（按 Ctrl+D 提交固化）')
            return
        _v4 = self.selected_item_indices()
        if not _v4:
            return
        _v0 = self._snapshot_indices(_v4)
        for _v2 in _v4:
            _v3: cg.ImageGradeRecord = self.items[_v2]['record']
            _v3.params.ai_awb_enabled = True
            if _v3.params.ai_awb_strength < 0.15:
                _v3.params.ai_awb_strength = 0.85
            self._persist_sidecar_quiet(self.items[_v2]['path'], _v3)
        self._push_undo_snapshot(_v0)
        _v1 = self._current_record()
        if _v1 is not None:
            self._load_params_into_controls(_v1.params)
        self._refresh_filmstrip_captions()
        self._schedule_preview_render(immediate=True)
        self._set_status_msg(f'✨ 已为所选 {len(_v4)} 张图片启用 AI 智能自动白平衡')

    def apply_skin_preset(self, name: str) -> None:
        _v7 = SKIN_PRESETS[name]
        if self._is_local_editing_context():
            if not self.has_active_selection:
                self._set_status_msg('请先在画布上圈出要修的皮肤，或切回【无选区(全图)】自动识别皮肤')
                return
            for _v6, _v1, _v4, _v0 in SKIN_PARAM_SPECS:
                setattr(self._active_local_params, _v6, _v7.get(_v6, _v4))
            if self.feather_spin.value() == 0:
                self.feather_spin.setValue(SKIN_SELECTION_FEATHER_PX)
            self._load_params_into_controls(self._active_local_params)
            self._schedule_preview_render(immediate=True)
            self._set_status_msg(f'🧴 已对选区套用「{name}」（按 Ctrl+D 提交固化）')
            return
        _v9 = self.selected_item_indices()
        if not _v9 and 0 <= self._current_index < len(self.items):
            _v9 = [self._current_index]
        if not _v9:
            self._set_status_msg('请先向灯箱添加至少 1 张图片')
            return
        _v2 = self._snapshot_indices(_v9)
        for _v5 in _v9:
            _v8: cg.ImageGradeRecord = self.items[_v5]['record']
            for _v6, _v1, _v4, _v0 in SKIN_PARAM_SPECS:
                setattr(_v8.params, _v6, _v7.get(_v6, _v4))
            self._persist_sidecar_quiet(self.items[_v5]['path'], _v8)
        self._push_undo_snapshot(_v2)
        _v3 = self._current_record()
        if _v3 is not None:
            self._load_params_into_controls(_v3.params)
        self._refresh_filmstrip_captions()
        self._schedule_preview_render(immediate=True)
        self._set_status_msg(f'🧴 已对 {len(_v9)} 张图片套用「{name}」（Ctrl+Z 可撤销）')

    def trigger_auto_tone(self) -> None:
        if not 0 <= self._current_index < len(self.items):
            return
        if self._tone_worker is not None and self._tone_worker.isRunning():
            return
        _v0 = self.items[self._current_index]['path']
        self._set_status_msg('⚡ 正在后台分析图像动态范围与自动影调…')
        _v1 = AutoToneWorker(_v0, parent=self)
        _v1.tone_ready.connect(self._on_auto_tone_ready)
        self._tone_worker = _v1
        _v1.start()

    def _on_auto_tone_ready(self, img_path: str, suggestion: dict, err: str) -> None:
        if err or not suggestion:
            self._set_status_msg(f'自动影调分析失败：{err}')
            return
        _v3 = next((i for i, it in enumerate(self.items) if it['path'] == img_path), -1)
        if _v3 < 0:
            return
        if _v3 == self._current_index and self._is_local_editing_context():
            for _v1, _v4 in suggestion.items():
                if hasattr(self._active_local_params, _v1):
                    setattr(self._active_local_params, _v1, float(_v4))
            self._load_params_into_controls(self._active_local_params)
            if self.has_active_selection:
                self._schedule_preview_render(immediate=True)
            self._set_status_msg('⚡ 自动影调已填入当前局部选区参数（按 Ctrl+D 提交固化）')
            return
        _v0 = self._snapshot_indices([_v3])
        _v2: cg.ImageGradeRecord = self.items[_v3]['record']
        for _v1, _v4 in suggestion.items():
            if hasattr(_v2.params, _v1):
                setattr(_v2.params, _v1, float(_v4))
        self._push_undo_snapshot(_v0)
        self._persist_sidecar_quiet(img_path, _v2)
        if _v3 == self._current_index:
            self._load_params_into_controls(_v2.params)
            self._schedule_preview_render(immediate=True)
        self._refresh_filmstrip_captions()
        self._set_status_msg(f"⚡ 自动影调已应用：曝光 {suggestion['exposure']:+.2f} EV，对比度 {suggestion['contrast']:+.0f}，高光 {suggestion['highlights']:+.0f}，阴影 {suggestion['shadows']:+.0f}")

    def trigger_smart_brighten_batch(self) -> None:
        _v3 = self.selected_item_indices()
        if len(_v3) < 2 and len(self._visible_indices) >= 2:
            _v3 = list(self._visible_indices)
        if not _v3:
            QMessageBox.information(self, '智能提亮', '请先向灯箱添加至少 1 张图片。')
            return
        if self._brighten_worker is not None and self._brighten_worker.isRunning():
            return
        _v1 = [self.items[_v0]['path'] for _v0 in _v3]
        _v2 = [self.items[_v0]['record'].clone() for _v0 in _v3]
        self._set_status_msg(f'☀ 正在后台分析 {len(_v1)} 张图片的主体与明暗分布并执行智能提亮统一…')
        _v4 = SmartBrightenWorker(_v1, records=_v2, parent=self)
        _v4.finished_brighten.connect(self._on_smart_brighten_done)
        self._brighten_worker = _v4
        _v4.start()

    def _on_smart_brighten_done(self, paths: list, suggestions: list, target_l: float, err: str) -> None:
        if err or len(paths) != len(suggestions):
            self._set_status_msg(f'智能提亮整组失败：{err}')
            return
        _v7 = {_v8['path']: _v5 for _v5, _v8 in enumerate(self.items)}
        _v0 = [_v7[_v11] for _v11 in paths if _v11 in _v7]
        _v1 = self._snapshot_indices(_v0)
        _v4: list[float] = []
        for _v11, _v13 in zip(paths, suggestions):
            _v6 = _v7.get(_v11)
            if _v6 is None:
                continue
            _v12: cg.ImageGradeRecord = self.items[_v6]['record']
            _v12.params.exposure = float(_v13['exposure'])
            _v12.params.shadows = float(_v13['shadows'])
            _v12.params.highlights = float(_v13['highlights'])
            _v12.params.contrast = float(_v13['contrast'])
            _v12.params.auto_exposure_offset = 0.0
            _v4.append(_v12.params.exposure)
            self._persist_sidecar_quiet(_v11, _v12)
        self._push_undo_snapshot(_v1)
        _v2 = self._current_record()
        _v3 = ''
        if _v2 is not None:
            self._load_params_into_controls(_v2.params)
            self._schedule_preview_render(immediate=True)
            _v3 = f'，当前图 曝光 {_v2.params.exposure:+.2f} EV / 阴影 {_v2.params.shadows:+.0f} / 高光 {_v2.params.highlights:+.0f}'
        self._refresh_filmstrip_captions()
        _v10 = min(_v4) if _v4 else 0.0
        _v9 = max(_v4) if _v4 else 0.0
        self._set_status_msg(f'☀ 已智能提亮并统一 {len(_v0)} 张图片（目标亮度 L*≈{target_l:.1f}，曝光范围 {_v10:+.2f}~{_v9:+.2f} EV{_v3}）')

    def trigger_fix_banana_dark(self) -> None:
        _v3 = self.selected_item_indices()
        if not _v3 and 0 <= self._current_index < len(self.items):
            _v3 = [self._current_index]
        if not _v3:
            QMessageBox.information(self, '修复 Banana 偏暗', '请先向灯箱添加至少 1 张图片。')
            return
        if self._banana_fix_worker is not None and self._banana_fix_worker.isRunning():
            return
        _v1 = [self.items[_v0]['path'] for _v0 in _v3]
        _v2 = [self.items[_v0]['record'].clone() for _v0 in _v3]
        self._set_status_msg(f'🍌 正在后台为 {len(_v1)} 张图计算 Banana 偏暗专属保高光提亮曲线与影调…')
        _v4 = BananaDarkFixWorker(_v1, records=_v2, parent=self)
        _v4.finished_fix.connect(self._on_fix_banana_dark_done)
        self._banana_fix_worker = _v4
        _v4.start()

    def _on_fix_banana_dark_done(self, paths: list, suggestions: list, target_l: float, err: str) -> None:
        if err or len(paths) != len(suggestions):
            self._set_status_msg(f'Banana 偏暗修复失败：{err}')
            return
        _v6 = {_v7['path']: _v4 for _v4, _v7 in enumerate(self.items)}
        _v0 = [_v6[_v8] for _v8 in paths if _v8 in _v6]
        _v1 = self._snapshot_indices(_v0)
        for _v8, _v11 in zip(paths, suggestions):
            _v5 = _v6.get(_v8)
            if _v5 is None:
                continue
            _v10: cg.ImageGradeRecord = self.items[_v5]['record']
            _v10.params.curves['rgb'] = [list(_v9) for _v9 in _v11['rgb_curve']]
            _v10.params.exposure = float(_v11['exposure'])
            _v10.params.shadows = float(_v11['shadows'])
            _v10.params.highlights = float(_v11['highlights'])
            _v10.params.contrast = float(_v11['contrast'])
            _v10.params.vibrance = float(_v11['vibrance'])
            _v10.params.auto_exposure_offset = 0.0
            self._persist_sidecar_quiet(_v8, _v10)
        self._push_undo_snapshot(_v1)
        _v2 = self._current_record()
        _v3 = ''
        if _v2 is not None:
            self._load_params_into_controls(_v2.params)
            self._schedule_preview_render(immediate=True)
            _v3 = f'，当前图 曝光 {_v2.params.exposure:+.2f} EV / 阴影 {_v2.params.shadows:+.0f} / 高光 {_v2.params.highlights:+.0f}'
        self._refresh_filmstrip_captions()
        self._set_status_msg(f'🍌 已修复 {len(_v0)} 张 Banana 偏暗图（保高光中调曲线 + 目标 L*≈{target_l:.1f}{_v3}，Ctrl+Z 可一键撤销）')

    def trigger_match_total_exposures(self) -> None:
        _v7 = self.selected_item_indices()
        if len(_v7) < 2:
            _v7 = list(self._visible_indices)
        if len(_v7) < 2:
            QMessageBox.information(self, '统一多图亮度', '请至少载入或选中 2 张以上图片以进行多图亮度基准拉平。')
            return
        if self._match_worker is not None and self._match_worker.isRunning():
            return
        _v5 = [self.items[_v4]['path'] for _v4 in _v7]
        _v6 = [self.items[_v4]['record'].clone() for _v4 in _v7]
        _v0: int | None = None
        _v1 = '整组中位亮度'
        if self._current_index in _v7:
            _v3 = _v7.index(self._current_index)
            _v2 = _v6[_v3].params.clone()
            _v2.auto_exposure_offset = 0.0
            if not _v2.is_identity() or bool(_v6[_v3].layers):
                _v0 = _v3
                _v1 = f'当前样板图「{Path(_v5[_v3]).name}」'
        self._set_status_msg(f'⚖ 正在后台以{_v1}为基准拉平 {len(_v5)} 张图片的 CIE LAB 亮度…')
        _v8 = MatchExposureWorker(_v5, records=_v6, anchor_index=_v0, basis_label=_v1, parent=self)
        _v8.finished_offsets.connect(self._on_match_exposures_done)
        self._match_worker = _v8
        _v8.start()

    def _on_match_exposures_done(self, paths: list, offsets: list, basis_label: str, err: str) -> None:
        if err or len(paths) != len(offsets):
            self._set_status_msg(f'多图亮度拉平失败：{err}')
            return
        _v7 = {_v8['path']: _v5 for _v5, _v8 in enumerate(self.items)}
        _v0 = [_v7[_v11] for _v11 in paths if _v11 in _v7]
        _v1 = self._snapshot_indices(_v0)
        for _v11, _v4 in zip(paths, offsets):
            _v6 = _v7.get(_v11)
            if _v6 is None:
                continue
            _v12: cg.ImageGradeRecord = self.items[_v6]['record']
            _v12.params.auto_exposure_offset = float(_v4)
            self._persist_sidecar_quiet(_v11, _v12)
        self._push_undo_snapshot(_v1)
        _v2 = self._current_record()
        _v3 = ''
        if _v2 is not None:
            self._load_params_into_controls(_v2.params)
            self._schedule_preview_render(immediate=True)
            _v3 = f'，当前图补偿 {_v2.params.auto_exposure_offset:+.2f} EV'
        self._refresh_filmstrip_captions()
        _v10 = min(offsets) if offsets else 0.0
        _v9 = max(offsets) if offsets else 0.0
        self._set_status_msg(f'⚖ 已按{basis_label}拉平 {len(_v0)} 张图片亮度（全批补偿 {_v10:+.2f} ~ {_v9:+.2f} EV{_v3}）')

    def reset_current_grade(self) -> None:
        if not 0 <= self._current_index < len(self.items):
            return
        if self._is_local_editing_context():
            self._active_local_params = cg.ColorGradeParams()
            self._load_params_into_controls(self._active_local_params)
            if self.has_active_selection:
                self._schedule_preview_render(immediate=True)
            self._set_status_msg('↺ 已将当前选区的临时局部调色参数全部归零')
            return
        _v0 = self._snapshot_indices([self._current_index])
        _v1 = self.items[self._current_index]['record']
        _v1.params = cg.ColorGradeParams()
        _v1.layers = []
        self._push_undo_snapshot(_v0)
        self._persist_sidecar_quiet(self.items[self._current_index]['path'], _v1)
        self._sync_selection_ui_state()
        self._load_params_into_controls(_v1.params)
        self._refresh_filmstrip_captions()
        self._schedule_preview_render(immediate=True)
        self._set_status_msg('↺ 已将当前图片的全局调色与全部局部图层恢复为原始状态（可 Ctrl+Z 撤销）')

    def _pick_cube_lut(self) -> None:
        _v1 = self._editing_params()
        if _v1 is None:
            return
        _v3, _ = QFileDialog.getOpenFileName(self, '选择 3D LUT (.cube) 文件', '', '3D LUT 文件 (*.cube)')
        if not _v3:
            return
        try:
            _v4 = cg.parse_cube_lut(_v3)
            _v6 = cg.import_lut_to_repository(_v3, luts_dir=resolve_luts_dir(self.ctx))
        except Exception as _v2:
            QMessageBox.warning(self, 'LUT 解析或入库失败', str(_v2))
            return
        if self._is_local_editing_context():
            _v1.lut_name = _v6
            _v1.lut_path = ''
            if _v1.lut_strength <= 0.01:
                _v1.lut_strength = 1.0
            self._load_params_into_controls(_v1)
            if self.has_active_selection:
                self._schedule_preview_render(immediate=True)
            self._set_status_msg(f'已为当前选区加载 3D LUT：{_v6}（按 Ctrl+D 提交固化）')
            return
        _v5 = self._current_record()
        _v0 = self._snapshot_indices([self._current_index])
        _v5.params.lut_name = _v6
        _v5.params.lut_path = ''
        if _v5.params.lut_strength <= 0.01:
            _v5.params.lut_strength = 1.0
        self._push_undo_snapshot(_v0)
        self._persist_sidecar_quiet(self.items[self._current_index]['path'], _v5)
        self._load_params_into_controls(_v5.params)
        self._refresh_filmstrip_captions()
        self._schedule_preview_render(immediate=True)
        self._set_status_msg(f'已入库并加载 3D LUT：{_v6}（{_v4.title} · {_v4.size}³）')

    def _clear_cube_lut(self) -> None:
        _v1 = self._editing_params()
        if _v1 is None or not (_v1.lut_name or _v1.lut_path):
            return
        if self._is_local_editing_context():
            _v1.lut_name = ''
            _v1.lut_path = ''
            self._load_params_into_controls(_v1)
            if self.has_active_selection:
                self._schedule_preview_render(immediate=True)
            return
        _v2 = self._current_record()
        _v0 = self._snapshot_indices([self._current_index])
        _v2.params.lut_name = ''
        _v2.params.lut_path = ''
        self._push_undo_snapshot(_v0)
        self._persist_sidecar_quiet(self.items[self._current_index]['path'], _v2)
        self._load_params_into_controls(_v2.params)
        self._refresh_filmstrip_captions()
        self._schedule_preview_render(immediate=True)

    def _pick_reference_color_image(self) -> None:
        _v1 = self._editing_params()
        if _v1 is None:
            return
        _v3, _ = QFileDialog.getOpenFileName(self, '选择吸色参考样片', '', '图片文件 (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)')
        if not _v3:
            return
        try:
            _v5 = cg.extract_reference_color_stats(_v3)
        except Exception as _v2:
            QMessageBox.warning(self, '参考图吸色失败', str(_v2))
            return
        if self._is_local_editing_context():
            _v1.ref_color_stats = _v5
            if _v1.ref_match_strength <= 0.05:
                _v1.ref_match_strength = 0.65
            self._load_params_into_controls(_v1)
            if self.has_active_selection:
                self._schedule_preview_render(immediate=True)
            self._set_status_msg(f'🎨 已从参考图 {Path(_v3).name} 提取色彩并应用至当前选区（按 Ctrl+D 提交）')
            return
        _v4 = self._current_record()
        _v0 = self._snapshot_indices([self._current_index])
        _v4.params.ref_color_stats = _v5
        if _v4.params.ref_match_strength <= 0.05:
            _v4.params.ref_match_strength = 0.65
        self._push_undo_snapshot(_v0)
        self._persist_sidecar_quiet(self.items[self._current_index]['path'], _v4)
        self._load_params_into_controls(_v4.params)
        self._refresh_filmstrip_captions()
        self._schedule_preview_render(immediate=True)
        self._set_status_msg(f'🎨 已从参考图 {Path(_v3).name} 提取色彩分布并应用迁移')

    def _clear_reference_color(self) -> None:
        _v1 = self._editing_params()
        if _v1 is None or _v1.ref_color_stats is None:
            return
        if self._is_local_editing_context():
            _v1.ref_color_stats = None
            _v1.ref_match_strength = 0.0
            self._load_params_into_controls(_v1)
            if self.has_active_selection:
                self._schedule_preview_render(immediate=True)
            return
        _v2 = self._current_record()
        _v0 = self._snapshot_indices([self._current_index])
        _v2.params.ref_color_stats = None
        _v2.params.ref_match_strength = 0.0
        self._push_undo_snapshot(_v0)
        self._persist_sidecar_quiet(self.items[self._current_index]['path'], _v2)
        self._load_params_into_controls(_v2.params)
        self._refresh_filmstrip_captions()
        self._schedule_preview_render(immediate=True)

    def copy_current_grade(self) -> bool:
        _v0 = self._current_record()
        if _v0 is None:
            return False
        self._copied_params = _v0.params.clone()
        self._copied_source_path = self.items[self._current_index]['path']
        self._set_status_msg(f'已复制 {Path(self._copied_source_path).name} 的调色配方')
        return True

    def paste_grade_to_selected(self, *, exposure_mode: str='match') -> int:
        if self._copied_params is None:
            self._set_status_msg('尚未复制调色配方（请先按 Ctrl+Shift+C 复制）')
            return 0
        _v7 = self.selected_item_indices()
        if not _v7:
            return 0
        _v6 = self._copied_source_path if Path(self._copied_source_path).is_file() else None
        _v0 = self._snapshot_indices(_v7)
        for _v4 in _v7:
            _v2 = self.items[_v4]['path']
            _v5: cg.ImageGradeRecord = self.items[_v4]['record']
            _v3 = 'absolute' if _v6 and _v2 == _v6 else exposure_mode
            _v5.params = cg.sync_grade_params(self._copied_params, _v5.params, selected_groups=None, exposure_mode=_v3, source_image=_v6, target_image=_v2)
            self._persist_sidecar_quiet(_v2, _v5)
        self._push_undo_snapshot(_v0)
        _v1 = self._current_record()
        if _v1 is not None:
            self._load_params_into_controls(_v1.params)
            self._schedule_preview_render(immediate=True)
        self._refresh_filmstrip_captions()
        self._set_status_msg(f'✓ 已安全同步调色配方至所选 {len(_v7)} 张图片（防过曝亮度自适应）')
        return len(_v7)

    def open_sync_settings_dialog(self) -> None:
        _v9 = self._current_record()
        _v11 = self.selected_item_indices()
        if _v9 is None or not _v11:
            return
        _v10 = self.items[self._current_index]['path']
        _v2 = SyncSettingsDialog(len(_v11), parent=self)
        if _v2.exec() != QDialog.DialogCode.Accepted:
            return
        _v6 = _v2.selected_groups()
        if not _v6:
            return
        _v5 = _v2.exposure_sync_mode()
        _v0 = self._snapshot_indices(_v11)
        for _v7 in _v11:
            _v3 = self.items[_v7]['path']
            _v8: cg.ImageGradeRecord = self.items[_v7]['record']
            _v4 = 'absolute' if _v3 == _v10 else _v5
            _v8.params = cg.sync_grade_params(_v9.params, _v8.params, _v6, exposure_mode=_v4, source_image=_v10, target_image=_v3)
            self._persist_sidecar_quiet(_v3, _v8)
        self._push_undo_snapshot(_v0)
        _v1 = self._current_record()
        if _v1 is not None:
            self._load_params_into_controls(_v1.params)
        self._refresh_filmstrip_captions()
        self._schedule_preview_render(immediate=True)
        self._set_status_msg(f'✓ 已按勾选的 {len(_v6)} 个模块（曝光策略: {_v5}）同步至 {len(_v11)} 张图片')

    def set_selected_rating(self, stars: int) -> None:
        _v4 = self.selected_item_indices()
        if not _v4:
            return
        _v1 = max(0, min(5, int(stars)))
        _v0 = self._snapshot_indices(_v4)
        for _v2 in _v4:
            _v3: cg.ImageGradeRecord = self.items[_v2]['record']
            _v3.rating = _v1
            if _v1 > 0:
                _v3.rejected = False
            self._persist_sidecar_quiet(self.items[_v2]['path'], _v3)
        self._push_undo_snapshot(_v0)
        if str(self.filter_combo.currentData() or 'active') != 'active':
            self._rebuild_filmstrip_view()
        else:
            self._refresh_filmstrip_captions()
        self._set_status_msg(f"已为 {len(_v4)} 张图片标记 {('★' * _v1 if _v1 else '0 星（无星标）')}")

    def toggle_selected_rejected(self) -> None:
        _v4 = self.selected_item_indices()
        if not _v4:
            return
        _v0 = self._snapshot_indices(_v4)
        _v2 = not bool(self.items[_v4[0]]['record'].rejected)
        for _v1 in _v4:
            _v3: cg.ImageGradeRecord = self.items[_v1]['record']
            _v3.rejected = _v2
            self._persist_sidecar_quiet(self.items[_v1]['path'], _v3)
        self._push_undo_snapshot(_v0)
        self._rebuild_filmstrip_view()
        self._set_status_msg(f"已为 {len(_v4)} 张图片{('标记 [X 淘汰]' if _v2 else '取消淘汰标记')}")

    def _reload_presets_combo(self) -> None:
        _v5 = cg.load_user_presets(resolve_presets_store_path(self.ctx))
        self._presets_map = _v5
        _v4 = [('选择预设风格…', ''), *((name, name) for name in _v5)]
        _v3 = self.preset_combo.combo
        _v2 = self.preset_combo.category
        _v3.blockSignals(True)
        _v3.clear()
        self.preset_combo._labels = [_v6 for _v6, _v1 in _v4]
        self.preset_combo._values = [_v8 for _v0, _v8 in _v4]
        for _v7, _v9 in _v4:
            _v3.addItem(f'{_v2}：{_v7}' if _v2 else _v7, _v9)
        _v3.setCurrentIndex(0)
        _v3.blockSignals(False)
        _widen_labeled_combo(self.preset_combo, 196)

    def _on_preset_selected(self, *_) -> None:
        _v3 = str(self.preset_combo.currentData() or '').strip()
        if not _v3 or _v3 not in getattr(self, '_presets_map', {}):
            return
        _v6 = self.selected_item_indices()
        if not _v6:
            return
        _v4 = cg.ColorGradeParams.from_dict(self._presets_map[_v3])
        _v0 = self._snapshot_indices(_v6)
        for _v2 in _v6:
            _v5: cg.ImageGradeRecord = self.items[_v2]['record']
            _v5.params = cg.sync_grade_params(_v4, _v5.params, selected_groups=None)
            self._persist_sidecar_quiet(self.items[_v2]['path'], _v5)
        self._push_undo_snapshot(_v0)
        _v1 = self._current_record()
        if _v1 is not None:
            self._load_params_into_controls(_v1.params)
            self._schedule_preview_render(immediate=True)
        self._refresh_filmstrip_captions()
        self._set_status_msg(f'✓ 已应用调色预设「{_v3}」至 {len(_v6)} 张图片')

    def _save_current_as_preset(self) -> None:
        _v2 = self._current_record()
        if _v2 is None:
            return
        _v0, _v1 = QInputDialog.getText(self, '保存自定义调色预设', '请输入预设名称：')
        if not _v1 or not _v0.strip():
            return
        cg.save_user_preset(resolve_presets_store_path(self.ctx), _v0.strip(), _v2.params)
        self._reload_presets_combo()
        self._sync_selection_ui_state()
        self._set_status_msg(f'✓ 已保存全局自定义调色预设：{_v0.strip()}')

    @property
    def current_ticket_id(self) -> int:
        return self._current_ticket_id

    def _schedule_preview_render(self, *, immediate: bool=False, reset_view: bool=False) -> None:
        self._current_ticket_id += 1
        if reset_view:
            self._pending_reset_view = True
        if immediate:
            self._debounce_timer.stop()
            self._dispatch_preview_render()
        else:
            self._debounce_timer.start()

    def _dispatch_preview_render(self) -> None:
        if not 0 <= self._current_index < len(self.items):
            return
        _v3 = self.items[self._current_index]
        _v4: cg.ImageGradeRecord = _v3['record']
        if self._current_ticket_id <= 0:
            self._current_ticket_id = 1
        _v1 = self.canvas.selection_mask if self.has_active_selection else None
        _v2 = self._active_local_params if _v1 is not None else None
        _v0 = float(self.feather_spin.value()) if _v1 is not None else 0.0
        self._preview_worker.ensure_running()
        self._preview_worker.submit_job(self._current_ticket_id, _v3['path'], _v4, active_mask=_v1, active_params=_v2, active_feather=_v0, auto_download_awb=False)

    def _on_preview_frame_ready(self, ticket_id: int, img_path: str, orig_qimg: QImage, graded_qimg: QImage, hist: dict) -> None:
        if ticket_id != self._current_ticket_id:
            return
        if not 0 <= self._current_index < len(self.items):
            return
        _v0 = self.items[self._current_index]['path']
        if os.path.normcase(_v0) != os.path.normcase(img_path):
            return
        _v1 = bool(getattr(self, '_pending_reset_view', False))
        self._pending_reset_view = False
        self.canvas.set_images(orig_qimg, graded_qimg, reset_view=_v1)
        self.histogram.set_histogram(hist)
        self.levels_widget.set_histogram(hist)
        self.curves_widget.set_histogram(hist)
        self._sync_large_preview_window(preserve_zoom=True)

    def open_large_preview_window(self) -> ColorLargePreviewWindow | None:
        if not 0 <= self._current_index < len(self.items):
            return None
        if self._large_preview_win is None:
            _v0 = ColorLargePreviewWindow(resolve_color_models_dir(self.ctx), resolve_luts_dir(self.ctx), parent=self)
            _v0.step_requested.connect(self._step_filmstrip_row)
            _v0.export_current_requested.connect(lambda: self.start_batch_export(scope_override='current'))
            self._large_preview_win = _v0
        self._sync_large_preview_window(preserve_zoom=False, force=True)
        self._large_preview_win.show()
        self._large_preview_win.raise_()
        self._large_preview_win.activateWindow()
        return self._large_preview_win

    def _step_filmstrip_row(self, delta: int) -> bool:
        if not self._visible_indices:
            return False
        _v0 = self.filmstrip.currentRow()
        _v1 = _v0 + int(delta)
        if not 0 <= _v1 < len(self._visible_indices):
            if self._large_preview_win is not None:
                self._large_preview_win.sync_navigation(max(0, _v0), len(self._visible_indices))
            return False
        self.filmstrip.setCurrentRow(_v1)
        return True

    def _sync_large_preview_window(self, *, preserve_zoom: bool=True, force: bool=False) -> None:
        _v5 = self._large_preview_win
        if _v5 is None or (not force and (not _v5.isVisible())):
            return
        if not 0 <= self._current_index < len(self.items):
            _v5.present_entry('', cg.ImageGradeRecord(), vis_pos=0, vis_total=0)
            return
        _v3 = self.items[self._current_index]
        _v4 = self._visible_indices.index(self._current_index) if self._current_index in self._visible_indices else 0
        _v1 = self.canvas.selection_mask if self.has_active_selection else None
        _v2 = self._active_local_params if _v1 is not None else None
        _v0 = float(self.feather_spin.value()) if _v1 is not None else 0.0
        _v5.present_entry(_v3['path'], _v3['record'], vis_pos=_v4, vis_total=len(self._visible_indices), proxy_orig=self.canvas.orig_pixmap, proxy_graded=self.canvas.graded_pixmap, active_mask=_v1, active_params=_v2, active_feather=_v0, preserve_zoom=preserve_zoom)

    def _show_filmstrip_menu(self, pos) -> None:
        _v2 = self.filmstrip.itemAt(pos)
        if _v2 is None:
            return
        _v7 = self.filmstrip.row(_v2)
        if not 0 <= _v7 < len(self._visible_indices):
            return
        _v0 = self.items[self._visible_indices[_v7]]
        path = _v0['path']
        sel_paths = [self.items[_v1]['path'] for _v1 in self.selected_item_indices()]
        _v4 = QMenu(self)
        _v4.addAction('查看大图模式（双击画布）', self.open_large_preview_window)
        _v4.addAction(f'导出选中图片 ({max(1, len(sel_paths))} 张)', lambda: self.start_batch_export(scope_override='selected'))
        _v4.addAction(f'从灯箱移除选中 ({max(1, len(sel_paths))} 张)', self.remove_selected_items)
        _v4.addSeparator()
        _v4.addAction('复制此图配方 (Ctrl+Shift+C)', self.copy_current_grade)
        _v4.addAction(f'粘贴配方至选中 ({len(sel_paths)} 张)', self.paste_grade_to_selected).setEnabled(self._copied_params is not None)
        _v4.addAction('选择性同步设置…', self.open_sync_settings_dialog)
        _v4.addSeparator()
        _v6 = _v4.addMenu('标记星级')
        for _v5 in (5, 4, 3, 2, 1, 0):
            _v3 = '★' * _v5 if _v5 else '清除星标 (0)'
            _v6.addAction(_v3, lambda n=_v5: self.set_selected_rating(n))
        _v4.addAction('切换 [X] 淘汰标记', self.toggle_selected_rejected)
        _v4.addSeparator()
        _v4.addAction(f'🔍 质检选中图片 ({len(sel_paths)} 张)', lambda: self.start_batch_qa_scoring(selected_only=True))
        _v4.addAction('🔍 整组一致性联合质检', lambda: self.start_batch_qa_scoring(selected_only=False))
        if callable(self.on_open_qa_window):
            _v4.addAction(f'在独立图像质检窗口查看 ({len(sel_paths)} 张)…', lambda: self.on_open_qa_window(sel_paths))
        _v4.addSeparator()
        if callable(self.on_send_upscale):
            _v4.addAction(f'送入本地无损 2K 超分（{len(sel_paths)} 张）…', lambda: self.on_send_upscale(sel_paths))
        _v4.addAction('打开所在文件夹', lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent))))
        _v4.addAction('复制原图路径', lambda: copy_text(path))
        _v4.exec(self.filmstrip.mapToGlobal(pos))

    def _pick_export_dir(self) -> None:
        _v0 = QFileDialog.getExistingDirectory(self, '选择调色成片导出目录', self.export_dir_edit.text().strip())
        if _v0:
            self.export_dir_edit.setText(_v0)
            self._cfg_set('color_studio.output_dir', _v0)

    def resolve_export_directory(self) -> Path | None:
        _v1 = self.export_dir_edit.text().strip()
        if _v1:
            return Path(_v1)
        _v2 = str(getattr(self, '_last_export_dir', '') or '').strip()
        if _v2 and Path(_v2).is_dir():
            return Path(_v2)
        _v0 = self.items[self._current_index] if 0 <= self._current_index < len(self.items) else self.items[0] if self.items else None
        if _v0 is not None and _v0.get('path'):
            return Path(_v0['path']).parent / 'graded'
        return None

    def open_export_directory(self) -> Path | None:
        _v2 = self.resolve_export_directory()
        if _v2 is None:
            self._set_status_msg('灯箱为空且未设置导出目录，请先载入图片或导出成片')
            return None
        _v0 = _v2
        _v1 = ''
        if not _v0.exists():
            if _v0.parent.exists():
                _v0 = _v0.parent
                _v1 = f'（{_v2.name}/ 尚未导出生成，已打开上级目录）'
            else:
                self._set_status_msg(f'导出目录尚不存在：{_v2}')
                return None
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(_v0)))
        self._set_status_msg(f'已打开无损导出目录：{_v0}{_v1}')
        return _v0

    def open_gallery_window(self):
        if callable(self.on_open_gallery):
            return self.on_open_gallery()
        from flow_studio.ui.ui_gallery import GalleryWindow
        _v0 = getattr(self, '_standalone_gallery_win', None)
        if _v0 is None:

            def _focus_color(files):
                if files:
                    self.add_files(files)
                self.show()
                self.raise_()
                self.activateWindow()
            _v0 = GalleryWindow(self.ctx, parent=None, on_color_studio=_focus_color)
            self._standalone_gallery_win = _v0
        _v0.show()
        _v0.raise_()
        _v0.activateWindow()
        if not _v0._scanned and (not _v0._scanning):
            _v0.refresh()
        return _v0

    def _is_exporting(self) -> bool:
        return self._export_worker is not None and self._export_worker.isRunning()

    def _update_export_selected_btn_label(self) -> None:
        _v0 = getattr(self, 'export_selected_btn', None)
        if _v0 is None:
            return
        _v1 = len(self.selected_item_indices())
        if _v1 > 0:
            _v0.setText(f'导出选中({_v1})')
        elif 0 <= self._current_index < len(self.items):
            _v0.setText('导出当前(1)')
        else:
            _v0.setText('导出选中')

    def start_batch_export(self, scope_override: str | None=None) -> bool:
        if self._is_exporting():
            return False
        if not self.items:
            QMessageBox.information(self, '无损导出', '灯箱为空，请先添加图片。')
            return False
        self._auto_commit_pending_selection_if_modified()
        _v9 = scope_override or str(self.export_scope_combo.currentData() or 'active')
        _v4 = 0
        _v0 = True
        if _v9 == 'current':
            if 0 <= self._current_index < len(self.items):
                _v3 = [self._current_index]
            else:
                _v3 = self.selected_item_indices()[:1]
            _v0 = False
        elif _v9 == 'selected':
            _v3 = self.selected_item_indices()
            if not _v3 and 0 <= self._current_index < len(self.items):
                _v3 = [self._current_index]
            _v0 = False
        else:
            _v3 = list(range(len(self.items)))
            if _v9.startswith('r') and _v9[1:].isdigit():
                _v4 = int(_v9[1:])
        if not _v3:
            QMessageBox.information(self, '无损导出', '请先在底部胶片灯箱中选中至少 1 张需要导出的图片。')
            return False
        _v7 = [self.items[_v2]['path'] for _v2 in _v3]
        _v8 = {self.items[_v2]['path']: self.items[_v2]['record'] for _v2 in _v3}
        _v1 = str(self.export_fmt_combo.currentData() or 'png')
        _v6 = self.export_dir_edit.text().strip()
        self._cfg_set('color_studio.output_format', _v1)
        self._cfg_set('color_studio.output_dir', _v6)
        self.export_progress.setRange(0, max(1, len(_v7)))
        self.export_progress.setValue(0)
        self.export_btn.setEnabled(False)
        if hasattr(self, 'export_selected_btn'):
            self.export_selected_btn.setEnabled(False)
        self.stop_export_btn.setEnabled(True)
        _v5 = '选中' if _v9 in ('selected', 'current') else '批量'
        self._set_status_msg(f'正在后台按 32 位浮点全分辨率{_v5}导出（共 {len(_v7)} 张）…')
        _v10 = BatchGradeExportWorker(_v7, _v8, output_dir=_v6, min_rating=_v4, exclude_rejected=_v0, output_format=_v1, models_dir=resolve_color_models_dir(self.ctx), luts_dir=resolve_luts_dir(self.ctx), parent=self)
        _v10.progress_updated.connect(self._on_export_progress)
        _v10.export_finished.connect(self._on_export_finished)
        self._export_worker = _v10
        _v10.start()
        return True

    def stop_batch_export(self) -> None:
        if self._export_worker is not None and self._export_worker.isRunning():
            self.stop_export_btn.setEnabled(False)
            self._export_worker.request_cancel()
            self._set_status_msg('正在请求停止批量导出…')

    def _on_export_progress(self, idx: int, total: int, src: str, out_path: str, err: str) -> None:
        self.export_progress.setRange(0, max(1, total))
        self.export_progress.setValue(idx)
        _v0 = Path(src).name
        if err:
            self._set_status_msg(f'[{idx}/{total}] ✗ 导出失败 {_v0}：{err}')
        else:
            if out_path:
                self._last_export_dir = str(Path(out_path).parent)
            self._set_status_msg(f'[{idx}/{total}] ✓ 已导出 {_v0} → {Path(out_path).name}')

    def _on_export_finished(self, summary: dict) -> None:
        self.export_btn.setEnabled(True)
        if hasattr(self, 'export_selected_btn'):
            self.export_selected_btn.setEnabled(True)
        self.stop_export_btn.setEnabled(False)
        _v0 = '已停止' if summary.get('cancelled') else '导出完成'
        self._set_status_msg(f"✓ 批量{_v0}：成功 {summary.get('succeeded', 0)}/{summary.get('total', 0)} 张（星级/淘汰过滤跳过 {summary.get('skipped_by_filter', 0)} 张，失败 {summary.get('failed', 0)} 张）")
        if summary.get('succeeded', 0) > 0 and callable(self.on_gallery_refresh):
            try:
                self.on_gallery_refresh()
            except Exception:
                _log.debug('调色导出后刷新图库忽略异常', exc_info=True)

    def set_qa_reference_face(self, path: str) -> None:
        _v0 = str(path or '').strip()
        if _v0 and Path(_v0).is_file():
            self._qa_reference_face_path = str(Path(_v0).resolve())
            _v1 = Path(self._qa_reference_face_path).name
            if len(_v1) > 14:
                _v1 = _v1[:11] + '…'
            self.qa_ref_face_btn.setText(f'👤 {_v1}')
            self.qa_ref_face_btn.setToolTip(f'参考人脸锚点：{self._qa_reference_face_path}')
            self.qa_clear_ref_btn.setEnabled(True)
            self._set_status_msg(f'已设定质检参考人脸锚点：{Path(_v0).name}')
        else:
            self._qa_reference_face_path = ''
            self.qa_ref_face_btn.setText('👤 参考人脸…')
            self.qa_ref_face_btn.setToolTip('可选：指定标准主角参考人脸图（未指定时自动通过余弦相似度聚类识别核心主角中心）')
            self.qa_clear_ref_btn.setEnabled(False)
            self._set_status_msg('已清除参考人脸图，质检将采用整组自动多主角聚类中心')

    def _pick_qa_reference_face(self) -> None:
        _v0, _ = QFileDialog.getOpenFileName(self, '选择标准主角参考人脸图片', '', '图片文件 (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)')
        if _v0:
            self.set_qa_reference_face(_v0)

    def open_object_vocab_dialog(self) -> bool:
        _v0 = ObjectVocabDictDialog(parent=self)
        if _v0.exec() == QDialog.DialogCode.Accepted:
            self._set_status_msg(f'✓ 已保存自定义关键物体中英词典（共 {len(_v0.saved_vocab())} 条映射）')
            return True
        return False

    def start_batch_qa_scoring(self, *, selected_only: bool=False, auto_download: bool=False) -> bool:
        if self._qa_worker is not None and self._qa_worker.isRunning():
            self._qa_worker.request_cancel()
            self._set_status_msg('正在停止上一轮后台质检任务…')
            return False
        if not self.items:
            self._set_status_msg('灯箱为空，请先添加图片后再运行质检打分')
            return False
        if selected_only:
            _v1 = self.selected_item_indices()
        else:
            _v1 = [_v0 for _v0, _v2 in enumerate(self.items) if not _v2['record'].rejected]
        _v4 = [self.items[_v0]['path'] for _v0 in _v1]
        if not _v4:
            self._set_status_msg('没有未淘汰的可检测图片')
            return False
        _v3 = self.qa_custom_obj_edit.text().strip()
        self._cfg_set('image_qa.custom_objects_query', _v3)
        self.qa_batch_btn.setEnabled(False)
        self.qa_sel_btn.setEnabled(False)
        self.export_progress.setRange(0, max(1, len(_v4)))
        self.export_progress.setValue(0)
        _v5 = f'选中 {len(_v4)} 张' if selected_only else f'整组 {len(_v4)} 张'
        self.qa_summary_label.setText(f'质检中 ({_v5})…')
        _v6 = BatchQaWorker(_v4, reference_face_path=self._qa_reference_face_path, custom_objects_query=_v3, models_dir=resolve_qa_models_dir(self.ctx), luts_dir=resolve_luts_dir(self.ctx), auto_download=auto_download, parent=self)
        _v6.progress_updated.connect(self._on_qa_progress)
        _v6.qa_finished.connect(self._on_qa_finished)
        self._qa_worker = _v6
        _v6.start()
        return True

    def _on_qa_progress(self, cur: int, total: int, msg: str) -> None:
        self.export_progress.setRange(0, max(1, total))
        self.export_progress.setValue(cur)
        self._set_status_msg(msg)

    def _on_qa_finished(self, summary: dict, err: str) -> None:
        self.qa_batch_btn.setEnabled(True)
        self.qa_sel_btn.setEnabled(True)
        if err:
            self.qa_summary_label.setText('质检异常')
            self._set_status_msg(f'✗ 质检打分中止：{err}')
            return
        if summary.get('cancelled'):
            self.qa_summary_label.setText('质检已取消')
            self._set_status_msg('已取消质检打分')
            return
        _v20: dict = summary.get('reports') or {}
        _v17: dict = summary.get('failed_items') or {}
        _v0: dict[str, dict] = {}
        for _v12 in self.items:
            _v0[_v12['path']] = _v12
            try:
                _v0[str(Path(_v12['path']).resolve())] = _v12
            except OSError:
                pass
        for _v15, _v19 in _v20.items():
            _v3 = _v0.get(_v15)
            if _v3 is not None:
                _v3['qa_error'] = ''
                _v3['record'].qa_report = copy.deepcopy(_v19)
        for _v9, _v18 in _v17.items():
            _v3 = _v0.get(str(_v9))
            if _v3 is None:
                try:
                    _v3 = _v0.get(str(Path(_v9).resolve()))
                except OSError:
                    _v3 = None
            if _v3 is not None:
                _v3['qa_error'] = str(_v18)
                _v3['record'].qa_report = None
        if str(self.sort_combo.currentData() or 'default') != 'default' or str(self.filter_combo.currentData() or 'active').startswith('qa_'):
            self._rebuild_filmstrip_view()
        else:
            self._refresh_filmstrip_captions()
        _v21 = int(summary.get('total', 0) or 0)
        _v6 = int(summary.get('failed_count', len(_v17)) or 0)
        _v7 = [Path(_v13).name for _v13 in _v17.keys()]
        _v16 = '、'.join(_v7[:3]) + (f' 等 {_v6} 张' if _v6 > 3 else '')
        if _v21 == 0:
            if _v6 > 0:
                self.qa_summary_label.setText(f'⚠️ 无有效图片（失败 {_v6} 张）')
                self._set_status_msg(f'✗ 质检未检出有效图片：{_v6} 张损坏或无法读取（{_v16}）')
            else:
                self.qa_summary_label.setText('未检出有效图片')
                self._set_status_msg('未发现可检测的有效图片')
            return
        _v2 = float(summary.get('batch_color_score') or 0.0)
        _v11 = float(summary.get('batch_identity_score') or 0.0)
        _v1 = summary.get('color_outlier_count', 0)
        _v10 = summary.get('identity_outlier_count', 0)
        _v14 = summary.get('object_color_outlier_count', 0)
        _v8 = summary.get('visual_flaw_image_count', 0)
        _v4 = f' | 物体跳色 {_v14}' if summary.get('queried_objects') else ''
        _v5 = f' | ⚠️跳过坏图 {_v6}' if _v6 > 0 else ''
        self.qa_summary_label.setText(f'色彩 {_v2:.1f} | 人物 {_v11:.1f} | 跳色 {_v1} | 变脸 {_v10} | 穿帮 {_v8}{_v4}{_v5}')
        if _v6 > 0:
            self._set_status_msg(f'✓ 已完成 {_v21} 张图片全维度质检（色彩 {_v2:.1f} 分，人物 {_v11:.1f} 分；⚠️ 已跳过 {_v6} 张损坏/无法读取图片：{_v16}）')
        else:
            self._set_status_msg(f'✓ 已完成 {_v21} 张图片全维度质检（结果已写入 .grade.json）：整组色彩 {_v2:.1f} 分，人物连贯 {_v11:.1f} 分')

    def auto_rate_by_qa_score(self, high_threshold: float=85.0) -> int:
        _v7 = [_v2 for _v2, _v4 in enumerate(self.items) if isinstance(_v4['record'].qa_report, dict) and (not _v4['record'].rejected)]
        if not _v7:
            self._set_status_msg('请先点击「🔍 整组质检打分」生成得分后再执行自动打星')
            return 0
        _v0 = self._snapshot_indices(_v7)
        _v1 = 0
        for _v3 in _v7:
            _v6: cg.ImageGradeRecord = self.items[_v3]['record']
            _v5 = float(_v6.qa_report.get('overall_score', 0.0))
            if _v5 >= high_threshold:
                _v6.rating = 5
                _v1 += 1
            elif _v5 >= 75.0:
                _v6.rating = 4
            elif _v5 >= 65.0:
                _v6.rating = 3
            elif _v5 >= 55.0:
                _v6.rating = 2
            else:
                _v6.rating = 1
            self._persist_sidecar_quiet(self.items[_v3]['path'], _v6)
        self._push_undo_snapshot(_v0)
        self._rebuild_filmstrip_view()
        self._set_status_msg(f'⭐ 已按质检得分完成 {len(_v7)} 张图打星（5★ 精选 {_v1} 张）')
        return len(_v7)

    def filter_and_select_color_outliers(self) -> int:
        self.filter_combo.set_value('qa_color_outlier')
        self._rebuild_filmstrip_view()
        self.filmstrip.selectAll()
        _v0 = len(self._visible_indices)
        if _v0 > 0:
            self._set_status_msg(f'🎨 已筛出并全选 {_v0} 张跳色图，可直接点右侧「统一多图亮度」或「选择性同步」校色')
        else:
            self._set_status_msg('当前灯箱未发现 ΔE2000≥8 的跳色图片（或尚未运行整组质检）')
        return _v0

    def reject_low_qa_outliers(self, min_overall_score: float=58.0) -> int:
        _v5: list[int] = []
        for _v1, _v2 in enumerate(self.items):
            _v3: cg.ImageGradeRecord = _v2['record']
            _v4 = _v3.qa_report
            if not isinstance(_v4, dict) or _v3.rejected:
                continue
            if bool(_v4.get('identity_outlier')) or bool(_v4.get('proportion_outlier')) or float(_v4.get('overall_score', 100.0)) < float(min_overall_score):
                _v5.append(_v1)
        if not _v5:
            self._set_status_msg('未发现需要淘汰的人物变脸或严重比例失调低分废片')
            return 0
        _v0 = self._snapshot_indices(_v5)
        for _v1 in _v5:
            _v3 = self.items[_v1]['record']
            _v3.rejected = True
            self._persist_sidecar_quiet(self.items[_v1]['path'], _v3)
        self._push_undo_snapshot(_v0)
        self._rebuild_filmstrip_view()
        self._set_status_msg(f'🗑 已一键淘汰 {len(_v5)} 张变脸/低分废片（标记 [X]，可按 Ctrl+Z 撤销）')
        return len(_v5)

    def approve_gate_and_upload_drive(self) -> int:
        if not self.items:
            self._set_status_msg('当前灯箱暂无图片可放行')
            return 0
        _v23 = self.selected_item_indices()
        if len(_v23) >= 2:
            _v1 = _v23
        else:
            _v1 = list(range(len(self.items)))
        _v31: list[str] = []
        for _v9 in _v1:
            if not 0 <= _v9 < len(self.items):
                continue
            _v5 = self.items[_v9]
            _v19: cg.ImageGradeRecord = _v5['record']
            if _v19.rejected:
                continue
            _v14 = str(_v5.get('path') or '')
            if _v14 and Path(_v14).is_file():
                _v31.append(_v14)
        if not _v31:
            self._set_status_msg('未找到未淘汰的有效图片（被标记 [X] 的废片不会放行上传）')
            return 0
        _v22 = {str(Path(_v13).resolve()) for _v13 in _v31}
        _v0 = 0
        _v16 = False
        _v34 = list(_v31)
        if self.ctx is not None:
            _v10 = getattr(self.ctx, 'ledger', None)
            _v4 = getattr(self.ctx, 'engine', None)
            _v11: list[str] = []
            if _v10 is not None:
                for _v28 in _v10.all():
                    if _v28.state != 'MANUAL_REVIEW':
                        continue
                    _v29 = [*_v28.all_raw_paths(), *(_v28.split_paths or []), *(_v28.approved_paths or [])]
                    if _v28.final_path:
                        _v29.append(_v28.final_path)
                    _v30 = {str(Path(_v7).resolve()) for _v7 in _v29 if _v7}
                    if _v30 & _v22:
                        _v11.append(_v28.task_id)
            _v8: set[str] = set()
            try:
                from flow_studio.services.viral_pipeline import ViralPipelineOrchestrator
                _v12 = ViralPipelineOrchestrator(self.ctx)
                for _v17 in _v12.list_all()[-20:]:
                    if _v17.get('status') not in ('gate_holding', 'running'):
                        continue
                    _v27: list[str] = []
                    for _v24 in _v17.get('slots') or []:
                        if _v24.get('status') not in ('gate_holding', 'circuit_broken'):
                            continue
                        _v25 = [_v24.get('active_image') or '', _v24.get('upscaled_image') or '', _v24.get('healed_image') or '', _v24.get('raw_image') or '']
                        _v26 = {str(Path(_v35).resolve()) for _v35 in _v25 if _v35}
                        if _v26 & _v22 and _v24.get('task_id'):
                            _v27.append(str(_v24['task_id']))
                    _v18 = str(_v17.get('id') or _v17.get('pipeline_id') or '')
                    if _v27 and _v18:
                        _v33 = _v12.approve_gate(_v18, task_ids=_v27, actor='color_studio_gate')
                        _v8.update(_v27)
                        _v0 += len(_v27)
                        _v2 = [_v7 for _v7 in _v33.get('delivered_files') or [] if Path(_v7).is_file()]
                        if _v2:
                            _v34 = _v2
                        if _v33.get('drive_links'):
                            _v16 = True
            except Exception as _v6:
                cg.logger.warning('灯箱放行联动爆款流水线异常：%s', _v6)
            _v20 = [_v32 for _v32 in _v11 if _v32 not in _v8]
            if _v20 and _v4 is not None:
                _v21 = _v4.approve_manual_review(_v20, actor='color_studio_gate')
                _v0 += len(_v21.get('approved') or [])
        _v3 = ''
        if not _v16 and callable(self.on_upload_drive):
            _v3 = str(self.on_upload_drive(_v34) or '')
        elif _v16:
            _v3 = '流水线已完成 Drive 直传并写回台账'
        if callable(self.on_gallery_refresh):
            self.on_gallery_refresh()
        _v15 = [f'✅ 已放行 {len(_v31)} 张图片']
        if _v0:
            _v15.append(f'解除待复核任务 {_v0} 条')
        if _v3:
            _v15.append(_v3)
        self._set_status_msg(' · '.join(_v15))
        return len(_v31)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._preview_worker.ensure_running()
        if 0 <= self._current_index < len(self.items) and self.canvas._graded_pix is None:
            self._schedule_preview_render(immediate=True, reset_view=True)

    def closeEvent(self, event) -> None:
        if self._is_exporting():
            if QGuiApplication.platformName() == 'offscreen':
                self.stop_batch_export()
                if self._export_worker is not None:
                    self._export_worker.wait(2000)
            else:
                _v0 = QMessageBox.question(self, '导出正在进行', '后台仍在批量导出调色成片，关闭窗口将终止未完成导出。确定关闭吗？')
                if _v0 != QMessageBox.StandardButton.Yes:
                    event.ignore()
                    return
                self.stop_batch_export()
                if self._export_worker is not None:
                    self._export_worker.wait(3000)
        if self._qa_worker is not None and self._qa_worker.isRunning():
            self._qa_worker.request_cancel()
            self._qa_worker.wait(1500)
        if self._thumb_worker is not None and self._thumb_worker.isRunning():
            self._thumb_worker.request_cancel()
            self._thumb_worker.wait(800)
        for _v1 in (self._brighten_worker, self._match_worker, self._tone_worker):
            if _v1 is not None and _v1.isRunning():
                _v1.wait(1000)
        if self._large_preview_win is not None:
            self._large_preview_win.shutdown_worker()
            self._large_preview_win.close()
        self._preview_worker.shutdown()
        self._preview_worker.wait(1500)
        super().closeEvent(event)
