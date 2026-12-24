#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import atexit
import hashlib
import logging
import shutil
import tempfile
import threading
import time
from collections import deque
from dataclasses import replace
from pathlib import Path
import qtawesome as qta
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImageReader, QPixmap
from PySide6.QtWidgets import QAbstractSlider, QAbstractSpinBox, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QProgressBar, QPushButton, QSlider, QSpinBox, QStackedWidget, QTextBrowser, QVBoxLayout, QWidget
from flow_studio.services import frame_extractor as fe
from flow_studio.ui.edge_hide import set_always_on_top
from flow_studio.ui.ui_gallery import PanZoomView
from flow_studio.ui.ui_widgets import LabeledComboBox, LabeledSlider, LoadingOverlay, PersistentSplitter, WrapLabel, button_row, copy_text, form_layout, safe_emit, style_button
from flow_studio.ui.ui_zoom import CtrlWheelZoom, clamp_zoom, zoom_after
_log = logging.getLogger('flow_studio.ui_frame_extract')
_THUMB_DECODE = (288, 180)
_RENDER_SYNC_MAX = 240
_RENDER_BUDGET_SEC = 0.01
_log = logging.getLogger('flow_studio.ui_frame_extract')
_THUMB_WORKERS = 4
_THUMB_INFLIGHT = 24
_ICON_CACHE_MAX = 800
ALWAYS_ON_TOP_KEY = 'general.frame_always_on_top'
_TEMP_ROOTS: set[str] = set()
_TEMP_LOCK = threading.Lock()
_TEMP_ATEXIT_REGISTERED = False

def _cleanup_registered_temp() -> None:
    with _TEMP_LOCK:
        _v1 = list(_TEMP_ROOTS)
        _TEMP_ROOTS.clear()
    for _v0 in _v1:
        shutil.rmtree(_v0, ignore_errors=True)

def _register_temp_root(root: Path) -> None:
    global _TEMP_ATEXIT_REGISTERED
    with _TEMP_LOCK:
        _TEMP_ROOTS.add(str(root))
        if not _TEMP_ATEXIT_REGISTERED:
            atexit.register(_cleanup_registered_temp)
            _TEMP_ATEXIT_REGISTERED = True

def _unregister_temp_root(root: Path) -> None:
    with _TEMP_LOCK:
        _TEMP_ROOTS.discard(str(root))

def make_extractor(ctx=None) -> fe.FrameExtractor:
    if ctx is None:
        return fe.FrameExtractor()
    return fe.FrameExtractor(configured=str(ctx.config.get('downloader.ffmpeg_path', '') or ''), bin_dir=ctx.dirs.bin_dir, history_path=ctx.dirs.data_dir / 'frame_history.json')

class FramePreviewDialog(QDialog):

    def __init__(self, frames: list[str], index: int, parent=None):
        super().__init__(parent)
        self._frames = frames
        self._index = min(max(index, 0), max(len(frames) - 1, 0))
        self._init_ui()

    def _init_ui(self):
        self.setWindowTitle('帧预览')
        self.resize(880, 620)
        _v3 = QVBoxLayout(self)
        self.large_view = PanZoomView()
        self.large_view.nav_prev.connect(lambda: self._step(-1))
        self.large_view.nav_next.connect(lambda: self._step(1))
        _v3.addWidget(self.large_view, stretch=1)
        self.path_label = QLabel('')
        self.path_label.setWordWrap(True)
        _v3.addWidget(self.path_label)
        _v5 = style_button(QPushButton('上一张'))
        _v5.clicked.connect(lambda: self._step(-1))
        _v4 = style_button(QPushButton('下一张'))
        _v4.clicked.connect(lambda: self._step(1))
        self.prev_btn, self.next_btn = (_v5, _v4)
        _v2 = style_button(QPushButton('打开文件夹'))
        _v2.clicked.connect(self._open_folder)
        _v1 = style_button(QPushButton('复制路径'))
        _v1.clicked.connect(lambda: copy_text(self._frames[self._index]))
        _v0 = QPushButton('关闭')
        _v0.clicked.connect(self.accept)
        _v3.addLayout(button_row([_v5, _v4, _v2, _v1, _v0]))
        self._show()

    def _step(self, delta: int) -> bool:
        _v0 = self._index + delta
        if not 0 <= _v0 < len(self._frames):
            self._sync_nav()
            return False
        self._index = _v0
        self._show(preserve_zoom=True)
        return True

    def _sync_nav(self) -> None:
        _v4 = len(self._frames)
        _v1 = _v4 > 0 and self._index > 0
        _v0 = _v4 > 0 and self._index < _v4 - 1
        _v3 = '上一张（←）' if _v1 else '已是第一张' if _v4 else '暂无帧'
        _v2 = '下一张（→）' if _v0 else '已是最后一张' if _v4 else '暂无帧'
        self.large_view.set_nav_state(_v1, _v0, _v3, _v2)
        self.prev_btn.setEnabled(_v1)
        self.prev_btn.setToolTip(_v3)
        self.next_btn.setEnabled(_v0)
        self.next_btn.setToolTip(_v2)

    def _show(self, preserve_zoom: bool=False) -> None:
        if not self._frames:
            self.large_view.clear_image()
            self.path_label.setText('暂无帧')
            self._sync_nav()
            return
        _v0 = self._frames[self._index]
        _v1 = QPixmap(_v0)
        if not _v1.isNull():
            self.large_view.set_pixmap(_v1, preserve_mode=preserve_zoom)
        self._sync_nav()
        self.path_label.setText(f'第 {self._index + 1}/{len(self._frames)} 帧：{_v0}')

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right) and (not isinstance(self.focusWidget(), (QLineEdit, QComboBox, QAbstractSpinBox, QAbstractSlider))):
            self._step(-1 if event.key() == Qt.Key.Key_Left else 1)
            event.accept()
            return
        super().keyPressEvent(event)

    def _open_folder(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        _v0 = str(Path(self._frames[self._index]).parent)
        QDesktopServices.openUrl(QUrl.fromLocalFile(_v0))

class FrameExtractWindow(QDialog):
    _line_sig = Signal(object)
    _scene_sig = Signal()
    _done_sig = Signal(object)
    _file_sig = Signal(object)
    _thumb_done_sig = Signal(object)
    always_on_top_changed = Signal(bool)

    def __init__(self, ctx=None, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._init_state()
        _register_temp_root(self._temp_root)
        self._init_ui()

    def _init_state(self):
        self.files: list[dict] = []
        self._busy = False
        self._extractor: fe.FrameExtractor | None = None
        self._thumb_frames: list[str] = []
        self._checked: set[str] = set()
        self._saved: set[str] = set()
        self._large_index, self._zoom = (0, 1.0)
        self._splitter_sizes = None
        self._render_gen = 0
        self._render_pending: list[str] = []
        self._render_next = 0
        self._icon_cache: dict[str, QIcon] = {}
        self._thumb_failed: set[str] = set()
        self._thumb_queue: deque[str] = deque()
        self._thumb_queued: set[str] = set()
        self._thumb_inflight: set[str] = set()
        self._thumb_pool = None
        self._items_by_path: dict[str, list[QListWidgetItem]] = {}
        self._temp_root = Path(tempfile.mkdtemp(prefix='flow_frames_'))
        self._close_pending = False
        self._force_close = False
        self._thumb_gen = 0
        self._queue_gen = 0
        self._temp_lock = threading.Lock()
        self._pending_cleanup: list[Path] = []
        self._always_on_top = False

    def _init_ui(self):
        _v0 = self.ctx.config if self.ctx is not None else None
        self._thumb_zoom = clamp_zoom(float(_v0.get('frames.thumb_zoom', 1.0)) if _v0 else 1.0)
        self._config_collapsed = bool(_v0.get('frames.config_collapsed', False)) if _v0 else False
        self.setWindowTitle('视频抽帧（关键帧/分镜）')
        self.setWindowFlags(Qt.WindowType.Window)
        self.resize(860, 720)
        self._always_on_top = self._initial_always_on_top(_v0)
        set_always_on_top(self, self._always_on_top)
        _v3 = QVBoxLayout(self)
        self.pin_btn = style_button(QPushButton(qta.icon('fa5s.thumbtack'), '置顶'))
        self.pin_btn.setCheckable(True)
        self.pin_btn.setChecked(self._always_on_top)
        self.pin_btn.setToolTip('抽帧窗口始终显示在其他窗口前面；再点取消置顶（主窗「视图」菜单同开关，状态自动保存）')
        self.pin_btn.toggled.connect(self.apply_always_on_top)
        self.collapse_btn = style_button(QPushButton('折叠配置 ▲'))
        self.collapse_btn.setToolTip('折叠全部配置项，查看区占满窗口；再点展开')
        self.collapse_btn.clicked.connect(self._toggle_collapse)
        _v3.addLayout(button_row([QLabel('把本地视频拖进来，或点「添加视频」批量选择；抽帧先放临时目录直接查看，勾选后另存，未另存关闭即删除。'), self.pin_btn, self.collapse_btn]))
        _v1 = QWidget()
        _v2 = QVBoxLayout(_v1)
        _v2.setContentsMargins(0, 0, 0, 0)
        self.file_list = QListWidget()
        self.file_list.setToolTip('拖拽视频文件到这里加入队列')
        self.file_list.setMaximumHeight(96)
        self.file_list.currentRowChanged.connect(self._show_selected)
        from flow_studio.ui.ui_drop import enable_drop
        enable_drop(self.file_list, {'file'}, lambda paths, _t, _e: self.add_files(paths), extensions=fe.VIDEO_EXTS, hint='松开加入抽帧队列', on_reject=lambda msg: QMessageBox.warning(self, '拖拽', msg), viewport=True)
        _v2.addWidget(self.file_list)
        _v2.addLayout(self._queue_row())
        _v2.addWidget(self._params_host())
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        _v2.addWidget(self.progress)
        _v2.addLayout(self._action_row())
        self.ffmpeg_label = WrapLabel('')
        self.ffmpeg_label.setWordWrap(True)
        _v2.addWidget(self.ffmpeg_label)
        self.scene_label = WrapLabel('')
        self.scene_label.setWordWrap(True)
        self.scene_install_btn = style_button(QPushButton('一键安装 PySceneDetect'))
        self.scene_install_btn.setToolTip('场景变化检测优先 PySceneDetect（分镜更稳）；锁定 scenedetect[opencv] 版本防库冲突；未装自动回退 ffmpeg 场景检测')
        self.scene_install_btn.clicked.connect(lambda: self._install_scenedetect())
        _v4 = QHBoxLayout()
        _v4.setContentsMargins(0, 0, 0, 0)
        _v4.addWidget(self.scene_label, stretch=1)
        _v4.addWidget(self.scene_install_btn)
        _v2.addLayout(_v4)
        self.config_host = _v1
        _v5 = QWidget()
        _v6 = QVBoxLayout(_v5)
        _v6.setContentsMargins(0, 0, 0, 0)
        _v6.addLayout(self._view_toolbar())
        self.view_stack = QStackedWidget()
        self.thumb_list = QListWidget()
        self.thumb_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.thumb_list.setIconSize(QSize(160, 100))
        self.thumb_list.setGridSize(QSize(178, 138))
        self.thumb_list.setWordWrap(True)
        self.thumb_list.setMinimumHeight(150)
        self.thumb_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.thumb_list.setMovement(QListWidget.Movement.Static)
        self.thumb_list.setUniformItemSizes(True)
        self.thumb_list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.thumb_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.thumb_list.itemClicked.connect(self._preview)
        self.thumb_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.thumb_list.customContextMenuRequested.connect(self._thumb_menu)
        self.thumb_list.itemChanged.connect(self._on_item_checked)
        self.view_stack.addWidget(self.thumb_list)
        self.view_stack.addWidget(self._large_host())
        _v6.addWidget(self.view_stack, stretch=1)
        self.loading_overlay = LoadingOverlay(self.view_stack)
        self.loading_label = self.loading_overlay.label
        self.loading_bar = self.loading_overlay.bar
        self._render_timer = QTimer(self)
        self._render_timer.setInterval(0)
        self._render_timer.timeout.connect(self._render_tick)
        self.log_browser = QTextBrowser()
        self.log_browser.setMaximumHeight(72)
        self.log_browser.setPlaceholderText('抽帧进度与结果日志')
        _v6.addWidget(self.log_browser)
        if self.ctx is not None:
            self.splitter = PersistentSplitter(self.ctx.config, 'frames.splitter_sizes', [380, 340])
        else:
            from PySide6.QtWidgets import QSplitter
            self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.setChildrenCollapsible(True)
        self.splitter.addWidget(_v1)
        self.splitter.addWidget(_v5)
        if isinstance(self.splitter, PersistentSplitter):
            self.splitter.finish()
        else:
            self.splitter.setSizes([380, 340])
        _v3.addWidget(self.splitter, stretch=1)
        self._thumb_wheel = CtrlWheelZoom(lambda steps: self.set_thumb_zoom(zoom_after(self._thumb_zoom, steps)), self)
        self.thumb_list.viewport().installEventFilter(self._thumb_wheel)
        self._apply_thumb_zoom()
        if self._config_collapsed:
            self._set_collapsed(True)
        self._line_sig.connect(self._on_line)
        self._scene_sig.connect(lambda: self._refresh_scene(refresh=True))
        self._done_sig.connect(self._on_queue_done)
        self._file_sig.connect(self._on_file_status)
        self._thumb_done_sig.connect(self._on_thumb_done)
        self._load_params()
        self._refresh_ffmpeg()
        if self.ctx is not None:
            from flow_studio.ui.edge_hide import EdgeHide
            _v0 = self.ctx.config
            self.edge_hide = EdgeHide(self, enabled=bool(_v0.get('general.mini_edge_hide', True)))

    @staticmethod
    def _initial_always_on_top(cfg) -> bool:
        if cfg is None:
            return False
        _v0 = cfg.get(ALWAYS_ON_TOP_KEY, None)
        if _v0 is None:
            _v0 = bool(cfg.get('general.mini_always_on_top', False))
            cfg.set(ALWAYS_ON_TOP_KEY, _v0)
        return bool(_v0)

    @property
    def always_on_top(self) -> bool:
        return self._always_on_top

    def apply_always_on_top(self, on: bool) -> None:
        on = bool(on)
        self._always_on_top = on
        _v0 = getattr(self, 'pin_btn', None)
        if _v0 is not None and _v0.isChecked() != on:
            _v0.blockSignals(True)
            _v0.setChecked(on)
            _v0.blockSignals(False)
        set_always_on_top(self, on)
        if self.ctx is not None:
            self.ctx.config.set(ALWAYS_ON_TOP_KEY, on)
        self.always_on_top_changed.emit(on)

    def _view_toolbar(self):
        self.grid_btn = style_button(QPushButton('网格缩略图'))
        self.grid_btn.clicked.connect(lambda *_: self._set_view(0))
        self.large_btn = style_button(QPushButton('单张大图'))
        self.large_btn.clicked.connect(lambda *_: self._set_view(1))
        self.prefilter_btn = style_button(QPushButton('✨ 智能预过滤'))
        self.prefilter_btn.setToolTip('纯本地毫秒级三级预过滤漏斗：自动淘汰模糊/黑屏帧、无人像空镜与连拍重复帧，仅精准勾选最清晰的 Top 精选人物关键帧')
        self.prefilter_btn.clicked.connect(lambda *_: self.run_smart_prefilter())
        self.check_all_btn = style_button(QPushButton('全选'))
        self.check_all_btn.clicked.connect(lambda *_: self._check_all())
        self.save_checked_btn = style_button(QPushButton('勾选另存'), 'primary')
        self.save_checked_btn.clicked.connect(lambda *_: self._save_selected(checked_only=True))
        self.save_all_btn = style_button(QPushButton('全部另存'))
        self.save_all_btn.clicked.connect(lambda *_: self._save_selected(checked_only=False))
        self.view_label = QLabel('抽帧结果（临时目录，勾选另存）')
        self.thumb_zoom_slider = LabeledSlider('缩放', 60, 180, round(self._thumb_zoom * 100), 100, unit='%')
        self.thumb_zoom_slider.setToolTip('缩略图缩放（双击恢复 100%，也可 Ctrl+滚轮）')
        self.thumb_zoom_slider.valueChanged.connect(lambda v: self.set_thumb_zoom(v / 100.0, True))
        return button_row([self.view_label, self.grid_btn, self.large_btn, self.prefilter_btn, self.check_all_btn, self.save_checked_btn, self.save_all_btn, self.thumb_zoom_slider])

    def _toggle_collapse(self) -> None:
        self._set_collapsed(not self._config_collapsed)

    def _set_collapsed(self, collapsed: bool) -> None:
        self._config_collapsed = collapsed
        _v1 = max(sum(self.splitter.sizes()), self.height(), 200)
        if collapsed:
            _v0 = self.splitter.sizes()
            if _v0 and _v0[0] > 0:
                self._splitter_sizes = _v0
            self.splitter.setSizes([0, _v1])
            self.collapse_btn.setText('展开配置 ▼')
        else:
            self.splitter.setSizes(self._splitter_sizes or [380, max(_v1 - 380, 200)])
            self.collapse_btn.setText('折叠配置 ▲')
        if self.ctx is not None:
            self.ctx.config.set('frames.config_collapsed', collapsed)

    def set_thumb_zoom(self, zoom: float, from_slider: bool=False) -> None:
        self._thumb_zoom = clamp_zoom(zoom)
        if not from_slider:
            self.thumb_zoom_slider.blockSignals(True)
            self.thumb_zoom_slider.setValue(round(self._thumb_zoom * 100))
            self.thumb_zoom_slider.blockSignals(False)
        if self.ctx is not None:
            self.ctx.config.set('frames.thumb_zoom', self._thumb_zoom)
        self._apply_thumb_zoom()

    def _apply_thumb_zoom(self) -> None:
        _v1 = round(160 * self._thumb_zoom)
        _v0 = round(100 * self._thumb_zoom)
        self.thumb_list.setIconSize(QSize(_v1, _v0))
        self.thumb_list.setGridSize(QSize(_v1 + 18, _v0 + 38))

    def _large_host(self):
        _v1 = QWidget()
        _v2 = QVBoxLayout(_v1)
        _v2.setContentsMargins(0, 0, 0, 0)
        self.large_view = PanZoomView()
        self.large_view.zoom_changed.connect(self._on_large_zoom_changed)
        self.large_view.nav_prev.connect(lambda: self._step_large(-1))
        self.large_view.nav_next.connect(lambda: self._step_large(1))
        _v2.addWidget(self.large_view, stretch=1)
        self.large_info = QLabel('')
        _v2.addWidget(self.large_info)
        _v4 = style_button(QPushButton('上一张'))
        _v4.clicked.connect(lambda: self._step_large(-1))
        _v3 = style_button(QPushButton('下一张'))
        _v3.clicked.connect(lambda: self._step_large(1))
        self.large_prev_btn, self.large_next_btn = (_v4, _v3)
        self.large_check = QCheckBox('勾选此帧')
        self.large_check.toggled.connect(self._on_large_checked)
        _v7 = style_button(QPushButton('缩小'))
        _v7.clicked.connect(lambda: self._set_zoom(self._zoom / 1.25))
        _v5 = style_button(QPushButton('适应窗口'))
        _v5.clicked.connect(self._zoom_fit)
        _v6 = style_button(QPushButton('放大'))
        _v6.clicked.connect(lambda: self._set_zoom(self._zoom * 1.25))
        self.zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self.zoom_slider.setRange(10, 400)
        self.zoom_slider.setValue(100)
        self.zoom_slider.setFixedWidth(140)
        self.zoom_slider.setToolTip('大图缩放（也可 Ctrl+滚轮以光标为中心缩放、左键拖拽平移、双击适应窗口/100%）')
        self.zoom_slider.valueChanged.connect(lambda v: self._set_zoom(v / 100, from_slider=True))
        _v0 = QLabel('←/→ 切换 · 拖拽平移 · Ctrl+滚轮缩放 · 双击适应/100%')
        _v2.addLayout(button_row([_v4, _v3, self.large_check, _v7, _v5, _v6, self.zoom_slider, _v0]))
        return _v1

    def _set_view(self, index: int) -> None:
        self.view_stack.setCurrentIndex(index)
        if index == 1:
            self._show_large()

    def _step_large(self, delta: int) -> bool:
        if not self._thumb_frames:
            return False
        _v0 = self._large_index + delta
        if not 0 <= _v0 < len(self._thumb_frames):
            self._sync_large_nav()
            return False
        self._large_index = _v0
        self._show_large(preserve_zoom=True)
        return True

    def _sync_large_nav(self) -> None:
        _v4 = len(self._thumb_frames)
        _v1 = _v4 > 0 and self._large_index > 0
        _v0 = _v4 > 0 and self._large_index < _v4 - 1
        _v3 = '上一张（←）' if _v1 else '已是第一张' if _v4 else '暂无帧'
        _v2 = '下一张（→）' if _v0 else '已是最后一张' if _v4 else '暂无帧'
        self.large_view.set_nav_state(_v1, _v0, _v3, _v2)
        self.large_prev_btn.setEnabled(_v1)
        self.large_prev_btn.setToolTip(_v3)
        self.large_next_btn.setEnabled(_v0)
        self.large_next_btn.setToolTip(_v2)

    def keyPressEvent(self, event):
        if self.view_stack.currentIndex() == 1 and event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right) and (not isinstance(self.focusWidget(), (QLineEdit, QComboBox, QAbstractSpinBox, QAbstractSlider))):
            self._step_large(-1 if event.key() == Qt.Key.Key_Left else 1)
            event.accept()
            return
        super().keyPressEvent(event)

    def _current_frame(self) -> str:
        if 0 <= self._large_index < len(self._thumb_frames):
            return self._thumb_frames[self._large_index]
        return ''

    def _show_large(self, preserve_zoom: bool=False) -> None:
        _v1 = self._current_frame()
        if not _v1:
            self.large_view.clear_image()
            self.large_info.setText('暂无帧')
            self._sync_large_nav()
            self.large_check.blockSignals(True)
            self.large_check.setChecked(False)
            self.large_check.blockSignals(False)
            return
        _v2 = QPixmap(_v1)
        if not _v2.isNull():
            self.large_view.set_pixmap(_v2, preserve_mode=preserve_zoom)
        self._sync_large_nav()
        _v3 = '（已另存）' if _v1 in self._saved else ''
        _v0 = f'{_v2.width()}×{_v2.height()} · ' if not _v2.isNull() else ''
        self._large_info_base = f'第 {self._large_index + 1}/{len(self._thumb_frames)} 帧 {Path(_v1).name}{_v3} · {_v0}'
        self._refresh_large_info()
        self.large_check.blockSignals(True)
        self.large_check.setChecked(_v1 in self._checked)
        self.large_check.blockSignals(False)

    def _refresh_large_info(self) -> None:
        _v0 = getattr(self, '_large_info_base', '')
        if _v0:
            self.large_info.setText(f'{_v0}缩放 {self._zoom * 100:.0f}%')

    def _on_large_zoom_changed(self, zoom: float) -> None:
        self._zoom = round(float(zoom), 6)
        self.zoom_slider.blockSignals(True)
        self.zoom_slider.setValue(round(zoom * 100))
        self.zoom_slider.blockSignals(False)
        self._refresh_large_info()

    def _set_zoom(self, zoom: float, from_slider: bool=False):
        self._zoom = min(max(zoom, 0.1), 4.0)
        if self.view_stack.currentIndex() == 1:
            self.large_view.set_zoom(self._zoom)
            self._on_large_zoom_changed(self._zoom)
        elif not from_slider:
            self._on_large_zoom_changed(self._zoom)

    def _zoom_fit(self) -> None:
        if self._current_frame():
            self.large_view.fit()

    def _on_large_checked(self, checked: bool) -> None:
        _v0 = self._current_frame()
        if _v0:
            self._set_checked(_v0, checked)

    def _set_checked(self, path: str, checked: bool) -> None:
        if checked:
            self._checked.add(path)
        else:
            self._checked.discard(path)
        for _v0 in range(self.thumb_list.count()):
            _v1 = self.thumb_list.item(_v0)
            if _v1.data(Qt.ItemDataRole.UserRole) == path:
                self.thumb_list.blockSignals(True)
                _v1.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
                self.thumb_list.blockSignals(False)

    def _on_item_checked(self, item) -> None:
        _v0 = item.data(Qt.ItemDataRole.UserRole)
        if _v0 and _v0 in set(self._all_frames()):
            if item.checkState() == Qt.CheckState.Checked:
                self._checked.add(_v0)
            else:
                self._checked.discard(_v0)

    def _check_all(self) -> None:
        for _v0 in self._thumb_frames:
            self._set_checked(_v0, True)

    def run_smart_prefilter(self, max_keep: int=10) -> None:
        frames = [_v0 for _v0 in self._thumb_frames if Path(_v0).is_file()]
        if not frames:
            self.view_label.setText('暂无可预过滤的抽帧图片')
            return
        from flow_studio.ui.ui_widgets import run_in_background
        self.prefilter_btn.setEnabled(False)
        self.view_label.setText(f'正在智能预过滤 {len(frames)} 帧…')

        def _work():
            from flow_studio.core import frame_prefilter as fp
            _v0 = fp.PrefilterConfig(require_human_subject=True, max_keep=max(1, int(max_keep)), export_subject_crops=False, export_contact_sheet=False)
            _v2 = fp.prefilter_and_select_frames(frames, config=_v0)
            if _v2.kept_count == 0 and _v2.total_input > 0:
                _v1 = fp.PrefilterConfig(blur_laplacian_threshold=20.0, require_human_subject=False, max_keep=max(1, int(max_keep)), export_subject_crops=False, export_contact_sheet=False)
                _v2 = fp.prefilter_and_select_frames(frames, config=_v1)
            return _v2

        def _done(res) -> None:
            self.prefilter_btn.setEnabled(True)
            _v4 = {str(Path(_v2).resolve()) for _v2 in res.selected_frames}
            for _v3 in self._thumb_frames:
                _v0 = str(Path(_v3).resolve()) in _v4
                self._set_checked(_v3, _v0)
            _v1 = f'✨ 预过滤完成：共 {res.total_input} 帧 → 自动勾选 {res.kept_count} 张精选帧（淘汰模糊/黑屏 {res.rejected_blur_or_blank}、空镜 {res.rejected_no_subject}、相似重复 {res.rejected_duplicate}）'
            self.view_label.setText(_v1)
            self.log_browser.append(_v1)

        def _fail(exc: Exception) -> None:
            self.prefilter_btn.setEnabled(True)
            _log.warning('智能预过滤执行异常：%s', exc)
            self.view_label.setText(f'预过滤失败：{exc}')
        run_in_background(_work, _done, _fail, parent=self)

    def _all_frames(self) -> list[str]:
        _v1: list[str] = []
        for _v0 in self.files:
            _v1.extend(_v0['frames'])
        return _v1

    def _unsaved_frames(self) -> list[str]:
        return [_v0 for _v0 in self._all_frames() if _v0 not in self._saved and Path(_v0).is_file()]

    def _save_selected(self, checked_only: bool) -> list[str]:
        if checked_only:
            _v4 = [_v2 for _v2 in self._all_frames() if _v2 in self._checked]
            if not _v4:
                QMessageBox.information(self, '勾选另存', '先勾选要另存的帧')
                return []
        else:
            _v4 = self._all_frames()
            if not _v4:
                QMessageBox.information(self, '全部另存', '暂无抽帧结果')
                return []
        _v0 = self.out_dir_edit.text().strip()
        if not _v0:
            _v0 = QFileDialog.getExistingDirectory(self, '选择另存目标目录')
            if not _v0:
                return []
            self.out_dir_edit.setText(_v0)
        _v3 = fe.save_frames(_v4, _v0)
        _v1 = [_v2 for _v2 in _v4 if Path(_v2).is_file()]
        self._saved.update(_v1[:len(_v3)])
        self.log_browser.append(f'已另存 {len(_v3)} 帧到 {_v0}（同名防覆盖）')
        if self.view_stack.currentIndex() == 1:
            self._show_large()
        return _v3

    def _ensure_temp_root(self) -> Path:
        with self._temp_lock:
            if not self._temp_root.is_dir() or self._temp_root in self._pending_cleanup:
                if self._temp_root not in self._pending_cleanup:
                    _unregister_temp_root(self._temp_root)
                self._temp_root = Path(tempfile.mkdtemp(prefix='flow_frames_'))
                _register_temp_root(self._temp_root)
            return self._temp_root

    def _temp_dir_for(self, video: str, root: Path | None=None) -> Path:
        _v0 = hashlib.sha256(str(Path(video).resolve()).encode()).hexdigest()[:8]
        return (root or self._ensure_temp_root()) / f'{Path(video).stem}_{_v0}'

    def _cleanup_temp(self) -> None:
        with self._temp_lock:
            _v0 = self._temp_root
        shutil.rmtree(_v0, ignore_errors=True)
        if _v0.exists():
            if _v0 not in self._pending_cleanup:
                self._pending_cleanup.append(_v0)
            QTimer.singleShot(500, self, self._retry_pending_cleanup)
        else:
            _unregister_temp_root(_v0)

    def _retry_pending_cleanup(self) -> None:
        _v0 = []
        for _v1 in self._pending_cleanup:
            shutil.rmtree(_v1, ignore_errors=True)
            if _v1.exists():
                _v0.append(_v1)
            else:
                _unregister_temp_root(_v1)
        self._pending_cleanup = _v0
        if _v0:
            QTimer.singleShot(1000, self, self._retry_pending_cleanup)

    def _reset_after_close(self) -> None:
        for _v0 in self.files:
            _v0['frames'] = []
            _v0['out_dir'] = ''
            _v0['status'] = '排队'
        self._checked.clear()
        self._saved.clear()
        self._icon_cache.clear()
        self._thumb_failed.clear()
        self._thumb_gen += 1
        self._thumb_queue.clear()
        self._thumb_queued.clear()
        self._show_thumbs([])
        self._refresh_list()
    _CLOSE_WATCHDOG_MS = 15000

    def closeEvent(self, event) -> None:
        if self._busy and (not self._force_close):
            if self._close_pending:
                self._force_close = True
            else:
                self._close_pending = True
                self._cancel()
                self.log_browser.append('正在取消抽帧，完成后自动关闭窗口…（再次点关闭可强制关窗）')
                QTimer.singleShot(self._CLOSE_WATCHDOG_MS, self, self._close_watchdog)
                event.ignore()
                return
        if self._force_close:
            self._queue_gen += 1
            self._busy = False
            self._close_pending = False
            self._force_close = False
            self.cancel_btn.setEnabled(False)
            self.progress.hide()
        else:
            _v4 = self._unsaved_frames()
            if _v4:
                _v0 = QMessageBox(self)
                _v0.setWindowTitle('未另存的抽帧')
                _v0.setText(f'还有 {len(_v4)} 帧未另存，关闭窗口将删除临时目录中的抽帧结果。')
                _v3 = _v0.addButton('全部另存后关闭', QMessageBox.ButtonRole.AcceptRole)
                _v0.addButton('直接删除关闭', QMessageBox.ButtonRole.DestructiveRole)
                _v1 = _v0.addButton('取消', QMessageBox.ButtonRole.RejectRole)
                _v0.exec()
                _v2 = _v0.clickedButton()
                if _v2 is _v1:
                    event.ignore()
                    return
                if _v2 is _v3 and (not self._save_selected(checked_only=False)):
                    event.ignore()
                    return
        self._render_timer.stop()
        self._set_loading(False)
        self._thumb_queue.clear()
        self._thumb_queued.clear()
        self._cleanup_temp()
        self._reset_after_close()
        super().closeEvent(event)

    def _close_watchdog(self) -> None:
        if self._busy and self._close_pending:
            self._log_close_force()
            self._force_close = True
            self.close()

    def _log_close_force(self) -> None:
        _log.warning('抽帧取消超时，强制关窗')
        self.log_browser.append('取消超时，强制关闭窗口（后台抽帧将自行结束，临时文件稍后清理）')

    def _queue_row(self):
        _v0 = style_button(QPushButton('添加视频…'))
        _v0.clicked.connect(self._pick_files)
        _v2 = style_button(QPushButton('移除选中'))
        _v2.clicked.connect(self._remove_selected)
        _v1 = style_button(QPushButton('清空队列'))
        _v1.clicked.connect(self._clear)
        self.clear_history_btn = style_button(QPushButton('清空抽帧历史'))
        self.clear_history_btn.setToolTip('清空判重台账后可重新抽帧（产物文件不删）')
        self.clear_history_btn.clicked.connect(self._clear_history)
        self.force_check = QCheckBox('强制重抽（忽略历史判重）')
        return button_row([_v0, _v2, _v1, self.clear_history_btn, self.force_check])

    def _params_host(self):
        _v2 = QWidget()
        _v1 = form_layout(_v2)
        self.mode_combo = LabeledComboBox(fe.MODE_LABELS, category='抽帧方式', tooltip='间隔/fps 适合均匀采样，场景检测适合分镜')
        self.mode_combo.changed.connect(self._sync_mode_fields)
        _v1.addRow('抽帧方式', self.mode_combo)
        self.interval_spin = self._double_spin(0.05, 3600, 1.0, ' 秒')
        _v1.addRow('间隔', self.interval_spin)
        self.fps_spin = self._double_spin(0.01, 60, 1.0, ' 帧/秒')
        _v1.addRow('帧率', self.fps_spin)
        self.count_spin = QSpinBox()
        self.count_spin.setRange(1, 10000)
        self.count_spin.setValue(12)
        self.count_spin.setSuffix(' 帧')
        _v1.addRow('总帧数', self.count_spin)
        self.scene_spin = self._double_spin(0.05, 0.95, 0.4, '')
        self.scene_spin.setToolTip('越小越灵敏（帧越多）')
        _v1.addRow('场景阈值', self.scene_spin)
        _v6 = QWidget()
        _v7 = QHBoxLayout(_v6)
        _v7.setContentsMargins(0, 0, 0, 0)
        self.start_spin = self._double_spin(0, 86400, 0, ' 秒')
        self.end_spin = self._double_spin(0, 86400, 0, ' 秒')
        self.end_spin.setToolTip('0 = 到片尾')
        _v7.addWidget(QLabel('起'))
        _v7.addWidget(self.start_spin)
        _v7.addWidget(QLabel('止（0=片尾）'))
        _v7.addWidget(self.end_spin)
        _v7.addStretch()
        _v1.addRow('时间范围', _v6)
        _v0 = QWidget()
        _v7 = QHBoxLayout(_v0)
        _v7.setContentsMargins(0, 0, 0, 0)
        self.fmt_combo = LabeledComboBox(fe.FORMAT_OPTIONS, category='格式')
        self.quality_spin = QSpinBox()
        self.quality_spin.setRange(50, 100)
        self.quality_spin.setValue(90)
        self.quality_spin.setPrefix('JPG 质量 ')
        self.scale_combo = LabeledComboBox(fe.SCALE_OPTIONS, category='分辨率')
        _v7.addWidget(self.fmt_combo)
        _v7.addWidget(self.quality_spin)
        _v7.addWidget(self.scale_combo)
        _v7.addStretch()
        _v1.addRow('输出', _v0)
        self.naming_edit = QLineEdit('{name}_frame_{seq:04d}')
        self.naming_edit.setToolTip('{name}=视频名，{seq:04d}=序号；无序号自动补')
        _v1.addRow('命名模板', self.naming_edit)
        _v4 = QWidget()
        _v7 = QHBoxLayout(_v4)
        _v7.setContentsMargins(0, 0, 0, 0)
        self.out_dir_edit = QLineEdit()
        self.out_dir_edit.setPlaceholderText('另存目标目录（留空另存时弹窗选择）')
        _v5 = style_button(QPushButton('选择…'))
        _v5.clicked.connect(self._pick_out_dir)
        _v3 = style_button(QPushButton('打开文件夹'))
        _v3.clicked.connect(self._open_out_dir)
        _v7.addWidget(self.out_dir_edit, stretch=1)
        _v7.addWidget(_v5)
        _v7.addWidget(_v3)
        _v1.addRow('另存目录', _v4)
        _v8 = QWidget()
        _v7 = QHBoxLayout(_v8)
        _v7.setContentsMargins(0, 0, 0, 0)
        self.sheet_check = QCheckBox('生成分镜拼图 contact sheet')
        self.sheet_cols = QSpinBox()
        self.sheet_cols.setRange(1, 12)
        self.sheet_cols.setValue(4)
        self.sheet_cols.setPrefix('每行 ')
        self.sheet_cols.setSuffix(' 张')
        _v7.addWidget(self.sheet_check)
        _v7.addWidget(self.sheet_cols)
        _v7.addStretch()
        _v1.addRow('拼图', _v8)
        return _v2

    @staticmethod
    def _double_spin(low, high, value, suffix):
        _v0 = QDoubleSpinBox()
        _v0.setRange(low, high)
        _v0.setValue(value)
        _v0.setDecimals(2)
        _v0.setSuffix(suffix)
        return _v0

    def _action_row(self):
        self.start_btn = style_button(QPushButton('开始抽帧队列'), 'primary')
        self.start_btn.clicked.connect(self._start)
        self.cancel_btn = style_button(QPushButton('取消'))
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel)
        _v0 = style_button(QPushButton('重新检测 ffmpeg'))
        _v0.clicked.connect(lambda: self._refresh_ffmpeg())
        return button_row([self.start_btn, self.cancel_btn, _v0])

    def _cfg(self, key, default):
        if self.ctx is None:
            return default
        return self.ctx.config.get(f'frames.{key}', default)

    def _load_params(self) -> None:
        self.mode_combo.set_value(str(self._cfg('mode', 'interval')))
        self.interval_spin.setValue(float(self._cfg('interval_sec', 1.0)))
        self.fps_spin.setValue(float(self._cfg('fps', 1.0)))
        self.count_spin.setValue(int(self._cfg('count', 12)))
        self.scene_spin.setValue(float(self._cfg('scene_threshold', 0.4)))
        self.fmt_combo.set_value(str(self._cfg('fmt', 'jpg')))
        self.quality_spin.setValue(int(self._cfg('quality', 90)))
        self.scale_combo.set_value(int(self._cfg('scale_width', 0)))
        self.naming_edit.setText(str(self._cfg('naming', '{name}_frame_{seq:04d}')))
        self.sheet_check.setChecked(bool(self._cfg('contact_sheet', False)))
        self.sheet_cols.setValue(int(self._cfg('contact_cols', 4)))
        self._sync_mode_fields()

    def _save_params(self, params: fe.FrameParams) -> None:
        if self.ctx is None:
            return
        _v0 = self.ctx.config
        for _v1 in ('mode', 'interval_sec', 'fps', 'count', 'scene_threshold', 'fmt', 'quality', 'scale_width', 'naming', 'contact_sheet', 'contact_cols'):
            _v0.set(f'frames.{_v1}', getattr(params, _v1))

    def params(self) -> fe.FrameParams:
        return fe.FrameParams(mode=self.mode_combo.value(), interval_sec=self.interval_spin.value(), fps=self.fps_spin.value(), count=self.count_spin.value(), scene_threshold=self.scene_spin.value(), start_sec=self.start_spin.value(), end_sec=self.end_spin.value(), fmt=self.fmt_combo.value(), quality=self.quality_spin.value(), scale_width=int(self.scale_combo.value()), naming=self.naming_edit.text().strip(), out_dir='', contact_sheet=self.sheet_check.isChecked(), contact_cols=self.sheet_cols.value()).validate()

    def _sync_mode_fields(self, *_args) -> None:
        _v0 = self.mode_combo.value()
        self.interval_spin.setEnabled(_v0 == 'interval')
        self.fps_spin.setEnabled(_v0 == 'fps')
        self.count_spin.setEnabled(_v0 == 'count')
        self.scene_spin.setEnabled(_v0 == 'scene')

    def _refresh_ffmpeg(self) -> None:
        _v0 = make_extractor(self.ctx).ffmpeg_status()
        self.ffmpeg_label.setText(f"ffmpeg：{_v0['path']}" if _v0['ok'] else _v0['hint'])
        self.start_btn.setEnabled(_v0['ok'] and (not self._busy))
        self._refresh_scene()

    def _refresh_scene(self, refresh: bool=False) -> None:
        from flow_studio.services import scene_detector as sd
        _v1 = sd.scenedetect_status(refresh=refresh)
        if _v1['installed'] and (not _v1.get('version_ok', True)):
            self.scene_label.setText(f"场景检测：PySceneDetect {_v1['version']}，与锁定 {_v1.get('pinned_version', '')} 不符，点重装拉回")
            self.scene_install_btn.setEnabled(not getattr(self, '_scene_installing', False))
            self.scene_install_btn.setText('重装 PySceneDetect')
        elif _v1['installed']:
            _v0 = _v1.get('conflicts') or []
            self.scene_label.setText(f"场景检测：PySceneDetect {_v1['version']}（优先，分镜更稳）" + (f"；⚠ {'；'.join(_v0)}" if _v0 else ''))
            self.scene_install_btn.setEnabled(False)
            self.scene_install_btn.setText('PySceneDetect 已安装')
        else:
            self.scene_label.setText('场景检测：PySceneDetect 未安装，自动回退 ffmpeg')
            self.scene_install_btn.setEnabled(not getattr(self, '_scene_installing', False))
            self.scene_install_btn.setText('一键安装 PySceneDetect')

    def _install_scenedetect(self) -> None:
        if getattr(self, '_scene_installing', False):
            return
        self._scene_installing = True
        self.scene_install_btn.setEnabled(False)
        self.scene_install_btn.setText('安装中…')
        line_sig, scene_sig = (self._line_sig, self._scene_sig)

        def run():
            from flow_studio.services import scene_detector as sd
            _v0 = sd.install_scenedetect(on_line=lambda ln: safe_emit(line_sig, ln))
            if _v0.get('ok'):
                safe_emit(line_sig, f"PySceneDetect {_v0['version']} 安装完成，场景检测优先使用")
            else:
                safe_emit(line_sig, f"PySceneDetect 安装失败：{_v0.get('error', '')}（场景检测仍可回退 ffmpeg）")
            self._scene_installing = False
            safe_emit(scene_sig)
        threading.Thread(target=run, daemon=True, name='scenedetect-install').start()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._ensure_temp_root()
        self._refresh_ffmpeg()

    def add_files(self, paths) -> int:
        if self._close_pending:
            self._close_pending = False
            self.log_browser.append('已追加新视频，取消待关闭状态')
        _v0 = 0
        _v2 = {_v1['path'] for _v1 in self.files}
        for _v4 in paths:
            _v3 = Path(_v4)
            if str(_v3) in _v2 or _v3.suffix.lower() not in fe.VIDEO_EXTS:
                continue
            self.files.append({'path': str(_v3), 'status': '排队', 'frames': [], 'out_dir': ''})
            _v2.add(str(_v3))
            _v0 += 1
        self._refresh_list()
        return _v0

    def _refresh_list(self) -> None:
        _v1 = self.file_list.currentRow()
        self.file_list.clear()
        for _v0 in self.files:
            _v2 = f"（{len(_v0['frames'])} 帧）" if _v0['frames'] else ''
            self.file_list.addItem(f"[{_v0['status']}] {Path(_v0['path']).name}{_v2}")
        if 0 <= _v1 < len(self.files):
            self.file_list.setCurrentRow(_v1)

    def _pick_files(self) -> None:
        _v0 = ' '.join((f'*{e}' for e in sorted(fe.VIDEO_EXTS)))
        _v1, _ = QFileDialog.getOpenFileNames(self, '选择视频文件', '', f'视频 ({_v0})')
        if _v1:
            self.add_files(_v1)

    def _prune_checked(self) -> None:
        _v0 = set(self._all_frames())
        self._checked &= _v0
        self._saved &= _v0

    def _remove_selected(self) -> None:
        _v0 = self.file_list.currentRow()
        if 0 <= _v0 < len(self.files) and (not self._busy):
            self.files.pop(_v0)
            self._prune_checked()
            self._refresh_list()
            _v0 = min(_v0, len(self.files) - 1)
            if _v0 >= 0:
                self.file_list.setCurrentRow(_v0)
                self._show_thumbs(self.files[_v0]['frames'])
            else:
                self._show_thumbs([])

    def _clear(self) -> None:
        if not self._busy:
            self.files.clear()
            self._prune_checked()
            self._show_thumbs([])
            self._refresh_list()

    def _pick_out_dir(self) -> None:
        _v0 = QFileDialog.getExistingDirectory(self, '选择输出目录')
        if _v0:
            self.out_dir_edit.setText(_v0)

    def _open_out_dir(self) -> None:
        _v1 = self.out_dir_edit.text().strip()
        if not _v1 and self.files:
            _v0 = max(self.file_list.currentRow(), 0)
            _v1 = self.files[_v0].get('out_dir', '')
        if not _v1:
            QMessageBox.information(self, '打开文件夹', '暂无输出目录：先抽帧，或手动选择输出目录')
            return
        Path(_v1).mkdir(parents=True, exist_ok=True)
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(_v1))

    def _clear_history(self) -> None:
        _v0 = QMessageBox.question(self, '清空抽帧历史', '清空抽帧历史判重台账？\n清后同视频同参数可重新抽帧，产物文件不删。')
        if _v0 != QMessageBox.StandardButton.Yes:
            return
        try:
            _v2 = make_extractor(self.ctx).clear_history()
        except OSError as _v1:
            QMessageBox.warning(self, '清空抽帧历史', f'历史台账被占用，清空失败（台账未动）：{_v1}')
            return
        self.log_browser.append(f'已清空抽帧历史 {_v2} 条，可重新抽帧')

    def _start(self) -> None:
        if self._busy:
            return
        if not self.files:
            QMessageBox.information(self, '视频抽帧', '先拖入或添加本地视频文件')
            return
        try:
            params = self.params()
        except ValueError as _v0:
            QMessageBox.warning(self, '参数不合法', str(_v0))
            return
        self._save_params(params)
        self._busy = True
        self.start_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.progress.show()
        paths = [_v1['path'] for _v1 in self.files]
        force = self.force_check.isChecked()
        extractor = make_extractor(self.ctx)
        extractor.begin_run()
        self._extractor = extractor
        self._queue_gen += 1
        queue_gen = self._queue_gen
        line_sig, done_sig, file_sig = (self._line_sig, self._done_sig, self._file_sig)
        temp_root = self._ensure_temp_root()

        def run():
            try:

                def on_file(path, status, result):
                    _v1 = {'path': path, 'status': status, 'gen': queue_gen}
                    if result:
                        _v0 = list(result.get('frames', []))
                        if result.get('contact_sheet'):
                            _v0.append(result['contact_sheet'])
                        _v1['frames'] = _v0
                        _v1['out_dir'] = result.get('out_dir', '')
                        if status == '完成':
                            safe_emit(line_sig, (queue_gen, f"{Path(path).name}：抽出 {result.get('count', 0)} 帧 -> {result.get('out_dir', '')}" + (f"；拼图 {result['contact_sheet']}" if result.get('contact_sheet') else '') + (f"；{result['note']}" if result.get('note') else '')))
                        elif status == '跳过':
                            safe_emit(line_sig, (queue_gen, f'{Path(path).name}：已抽过同参数，跳过（强制重抽或清空历史可重抽）'))
                        elif status == '失败':
                            safe_emit(line_sig, (queue_gen, f"{Path(path).name} 失败：{result.get('error', '')}"))
                    safe_emit(file_sig, _v1)
                for _v1 in paths:
                    if queue_gen != self._queue_gen:
                        break
                    if extractor._cancel.is_set():
                        break
                    on_file(_v1, '开始', None)
                    try:
                        _v2 = extractor.extract(_v1, replace(params, out_dir=str(self._temp_dir_for(_v1, temp_root))), force=force, on_progress=lambda ln: safe_emit(line_sig, (queue_gen, ln)))
                    except Exception as _v0:
                        _log.debug('抽帧线程异常 %s', _v1, exc_info=True)
                        _v2 = {'ok': False, 'error': f'抽帧异常：{_v0}'}
                    _v4 = '跳过' if _v2.get('skipped') else '完成' if _v2.get('ok') else '失败'
                    on_file(_v1, _v4, _v2)
            finally:
                if queue_gen != self._queue_gen:
                    with self._temp_lock:
                        _v3 = temp_root != self._temp_root
                    if _v3:
                        shutil.rmtree(temp_root, ignore_errors=True)
                        _unregister_temp_root(temp_root)
                safe_emit(done_sig, {'ok': True, 'gen': queue_gen})
        threading.Thread(target=run, daemon=True, name='frame-extract').start()

    def _cancel(self) -> None:
        if self._extractor is not None:
            self._extractor.cancel()
            self.log_browser.append('正在取消…')

    def _on_line(self, payload) -> None:
        if isinstance(payload, tuple) and len(payload) == 2:
            _v0, _v1 = payload
            if _v0 != self._queue_gen:
                return
            self.log_browser.append(str(_v1))
        else:
            self.log_browser.append(str(payload))

    def _on_file_status(self, update: dict) -> None:
        if update.get('gen') not in (None, self._queue_gen):
            return
        for _v0 in self.files:
            if _v0['path'] == update.get('path'):
                _v0['status'] = update.get('status', _v0['status'])
                if update.get('frames'):
                    _v0['frames'] = update['frames']
                if update.get('out_dir'):
                    _v0['out_dir'] = update['out_dir']
                break
        self._refresh_list()
        _v1 = self.file_list.currentRow()
        if 0 <= _v1 < len(self.files) and self.files[_v1]['path'] == update.get('path'):
            self._show_thumbs(self.files[_v1]['frames'])

    def _on_queue_done(self, _result) -> None:
        if isinstance(_result, dict) and _result.get('gen') not in (None, self._queue_gen):
            return
        self._busy = False
        if self._close_pending:
            self._close_pending = False
            self.cancel_btn.setEnabled(False)
            self.progress.hide()
            self.close()
            self._refresh_ffmpeg()
            self._refresh_list()
            return
        self.cancel_btn.setEnabled(False)
        self.progress.hide()
        self._refresh_ffmpeg()
        self._refresh_list()
        for _v1, _v0 in enumerate(self.files):
            if _v0['frames']:
                self.file_list.setCurrentRow(_v1)
                self._show_thumbs(_v0['frames'])
                break

    def _show_selected(self, row: int) -> None:
        if 0 <= row < len(self.files):
            self._show_thumbs(self.files[row]['frames'])

    @property
    def is_loading(self) -> bool:
        return self.loading_overlay.is_loading

    def _set_loading(self, on: bool, text: str='', done: int | None=None, total: int | None=None) -> None:
        self.loading_overlay.set_loading(on, text, done, total)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'loading_overlay'):
            self.loading_overlay.cover()

    def _show_thumbs(self, frames: list[str]) -> None:
        self._render_gen += 1
        self._thumb_gen += 1
        _v0 = self._render_gen
        self._render_timer.stop()
        self._thumb_frames = list(frames)
        self._large_index = min(self._large_index, max(len(frames) - 1, 0))
        self.thumb_list.clear()
        self._items_by_path = {}
        self._thumb_queue.clear()
        self._thumb_queued.clear()
        _v1 = len(frames)
        if _v1 <= _RENDER_SYNC_MAX:
            self._add_thumb_items(frames, 0)
            self._set_loading(False)
        else:
            self._render_pending = list(frames)
            self._render_next = 0
            self._render_gen_pending = _v0
            self._set_loading(True, '正在生成帧列表', 0, _v1)
            self._render_timer.start()
        if self.view_stack.currentIndex() == 1:
            self._show_large()
        else:
            self._sync_large_nav()

    def _render_tick(self) -> None:
        if getattr(self, '_render_gen_pending', None) != self._render_gen:
            self._render_timer.stop()
            return
        _v1 = time.monotonic() + _RENDER_BUDGET_SEC
        _v2 = len(self._render_pending)
        while self._render_next < _v2 and time.monotonic() < _v1:
            _v0 = self._render_pending[self._render_next:self._render_next + 60]
            self._add_thumb_items(_v0, self._render_next)
            self._render_next += len(_v0)
        self._set_loading(True, '正在生成帧列表', self._render_next, _v2)
        if self._render_next >= _v2:
            self._render_timer.stop()
            self._render_pending = []
            self._set_loading(False)

    def _add_thumb_items(self, frames: list[str], start: int) -> None:
        for _v2, _v3 in enumerate(frames):
            _v1 = QListWidgetItem(f'#{start + _v2 + 1} {Path(_v3).name}')
            _v1.setData(Qt.ItemDataRole.UserRole, _v3)
            _v1.setToolTip(_v3)
            _v1.setFlags(_v1.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            _v1.setCheckState(Qt.CheckState.Checked if _v3 in self._checked else Qt.CheckState.Unchecked)
            _v0 = self._icon_cache.get(_v3)
            _v1.setIcon(_v0 or self._placeholder_icon())
            if _v0 is None:
                self._queue_thumb(_v3)
            self.thumb_list.addItem(_v1)
            self._items_by_path.setdefault(_v3, []).append(_v1)
    _placeholder: QIcon | None = None

    @classmethod
    def _placeholder_icon(cls) -> QIcon:
        if cls._placeholder is None:
            _v0 = QPixmap(*_THUMB_DECODE)
            _v0.fill(QColor(232, 232, 232))
            cls._placeholder = QIcon(_v0)
        return cls._placeholder

    def _queue_thumb(self, path: str) -> None:
        if path in self._thumb_queued or path in self._thumb_inflight or path in self._thumb_failed:
            return
        self._thumb_queue.append((path, self._thumb_gen))
        self._thumb_queued.add(path)
        self._pump_thumbs()

    def _pump_thumbs(self) -> None:
        while self._thumb_queue and len(self._thumb_inflight) < _THUMB_WORKERS:
            _v1, _v0 = self._thumb_queue.popleft()
            if _v0 != self._thumb_gen:
                self._thumb_queued.discard(_v1)
                continue
            self._thumb_queued.discard(_v1)
            if _v1 in self._icon_cache:
                continue
            self._thumb_inflight.add(_v1)
            done = self._thumb_done_sig

            def run(p=_v1, g=_v0):
                try:
                    _v1 = self._decode_thumb(p)
                except Exception as _v0:
                    _log.debug('帧缩略图解码失败 %s：%s', p, _v0)
                    _v1 = None
                safe_emit(done, (p, _v1, g))
            threading.Thread(target=run, daemon=True, name='frame-thumb').start()

    @staticmethod
    def _decode_thumb(path: str):
        _v1 = QImageReader(path)
        _v2 = _v1.size()
        if _v2.isValid() and (_v2.width() > _THUMB_DECODE[0] or _v2.height() > _THUMB_DECODE[1]):
            _v1.setScaledSize(_v2.scaled(*_THUMB_DECODE, Qt.AspectRatioMode.KeepAspectRatio))
        _v0 = _v1.read()
        return None if _v0.isNull() else _v0

    def _on_thumb_done(self, payload) -> None:
        _v5, _v3 = (payload[0], payload[1])
        _v1 = payload[2] if len(payload) > 2 else self._thumb_gen
        self._thumb_inflight.discard(_v5)
        if _v1 != self._thumb_gen:
            if _v5 in self._thumb_frames and _v5 not in self._icon_cache and (_v5 not in self._thumb_failed):
                self._queue_thumb(_v5)
            self._pump_thumbs()
            return
        if _v3 is None:
            self._thumb_failed.add(_v5)
        else:
            _v2 = QIcon(QPixmap.fromImage(_v3))
            self._icon_cache[_v5] = _v2
            while len(self._icon_cache) > _ICON_CACHE_MAX:
                self._icon_cache.pop(next(iter(self._icon_cache)))
            for _v4 in self._items_by_path.get(_v5, []):
                try:
                    _v4.setIcon(_v2)
                except RuntimeError as _v0:
                    _log.debug('帧条目已销毁，跳过图标更新：%s', _v0)
        self._pump_thumbs()

    def _preview(self, item: QListWidgetItem) -> None:
        _v0 = item.data(Qt.ItemDataRole.UserRole)
        if _v0 in self._thumb_frames:
            self._large_index = self._thumb_frames.index(_v0)
            self._set_view(1)

    def _thumb_menu(self, pos) -> None:
        item = self.thumb_list.itemAt(pos)
        if item is None:
            return
        path = item.data(Qt.ItemDataRole.UserRole)
        _v0 = QMenu(self)
        _v0.addAction('放大预览', lambda: self._preview(item))
        _v0.addAction('打开文件夹', self._open_thumb_folder)
        _v0.addAction('复制路径', lambda: copy_text(path))
        _v0.exec(self.thumb_list.viewport().mapToGlobal(pos))

    def _open_thumb_folder(self) -> None:
        if not self._thumb_frames:
            return
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        _v0 = str(Path(self._thumb_frames[0]).parent)
        QDesktopServices.openUrl(QUrl.fromLocalFile(_v0))
