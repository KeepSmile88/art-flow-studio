#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import logging
import os
import threading
import time
from pathlib import Path
import qtawesome as qta
from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QImageReader, QPixmap
from PySide6.QtWidgets import QAbstractSpinBox, QCheckBox, QFileDialog, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QProgressBar, QPushButton, QSizePolicy, QSlider, QSpinBox, QTextBrowser, QVBoxLayout, QWidget
from flow_studio.common.app_meta import APP_SHORT_NAME, app_icon
from flow_studio.core import local_upscaler as lu
from flow_studio.ui.edge_hide import set_always_on_top
from flow_studio.ui.ui_drop import enable_drop
from flow_studio.ui.ui_gallery import PanZoomView
from flow_studio.ui.ui_widgets import LabeledComboBox, PersistentSplitter, WindowStateSaver, copy_text, form_layout, keep_button_text_visible, restore_window_geometry, style_button
_log = logging.getLogger('flow_studio.ui_local_upscaler')
ALWAYS_ON_TOP_KEY = 'general.upscaler_always_on_top'
RESOLUTION_PRESETS: list[tuple[str, tuple[int, int, float, bool]]] = [*((label, (w, h, sf, keep_native)) for label, w, h, sf, keep_native in lu.COMMON_RESOLUTION_PRESETS), ('自定义精确像素（手动输入宽 × 高）', (0, 0, 0.0, False))]

def resolve_models_dir(ctx=None) -> Path:
    if ctx is not None:
        _v1 = str(ctx.config.get('upscaler.models_dir', '') or '').strip()
        if _v1:
            return Path(_v1).expanduser().resolve()
        _v0 = Path(getattr(ctx, 'root', ctx.dirs.data_dir.parent))
        _v3 = (_v0 / 'models' / 'upscale').resolve()
        _v2 = (ctx.dirs.data_dir / 'models' / 'upscale').resolve()
        if not _v3.is_dir() and _v2.is_dir():
            return _v2
        return _v3
    return lu.default_models_dir()

def _resolve_download_proxies(ctx) -> dict | None:
    if ctx is None:
        return None
    try:
        _v0 = str(ctx.config.get('proxy.mode', 'none') or 'none').strip().lower()
        _v1 = str(ctx.config.get('proxy.url', '') or '').strip()
        if _v0 == 'global' and _v1:
            return {'http': _v1, 'https': _v1}
    except Exception:
        _log.debug('读取超分模型下载代理配置忽略异常', exc_info=True)
    return None

class ModelDownloadWorker(QThread):
    download_progress = Signal(int, int)
    log_message = Signal(str)
    download_finished = Signal(bool, str, str)

    def __init__(self, model_name: str, models_dir: Path, proxies: dict | None=None, parent=None) -> None:
        super().__init__(parent)
        self.model_name = model_name
        self.models_dir = models_dir
        self.proxies = proxies
        self.cancel_event = threading.Event()

    def request_cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            _v2 = lu.ensure_model_downloaded(self.model_name, models_dir=self.models_dir, on_status=self.log_message.emit, on_progress=self.download_progress.emit, cancel_event=self.cancel_event, proxies=self.proxies)
            self.download_finished.emit(True, str(_v2), '')
        except lu.UpscalerCancelledError:
            self.log_message.emit(f'⏹ 已取消模型下载：{self.model_name}')
            self.download_finished.emit(False, '', '已取消')
        except Exception as _v1:
            _v0 = str(_v1)
            _log.warning('后台按需下载超分模型失败 %s：%s', self.model_name, _v0, exc_info=True)
            self.log_message.emit(f'✗ 模型下载失败（{self.model_name}）：{_v0}')
            self.download_finished.emit(False, '', _v0)

class UpscaleBatchWorker(QThread):
    batch_started = Signal(int)
    download_progress = Signal(int, int)
    item_started = Signal(int, int, str)
    item_finished = Signal(int, int, int, object, str)
    log_message = Signal(str)
    batch_finished = Signal(dict)

    def __init__(self, items: list[tuple[int, str]], output_dir: str, config: lu.UpscaleConfig, proxies: dict | None=None, parent=None) -> None:
        super().__init__(parent)
        self._items = list(items)
        self._output_dir = str(output_dir or '').strip()
        self._config = config
        self._proxies = proxies
        self.cancel_event = threading.Event()

    def request_cancel(self) -> None:
        self.cancel_event.set()

    def _precheck_and_download_preset_if_needed(self) -> None:
        _v6 = self._config.model_path.strip()
        if not _v6 or self._config.backend == 'opencv' or (not self._config.auto_download):
            return
        if _v6.lower() == lu.DUAL_FLAGSHIP_MODEL_TOKEN or self._config.dual_model_fusion:
            _v5 = [lu.PORTRAIT_SCENE_MODEL, lu.ARCHITECTURE_SCENE_MODEL]
        elif _v6 in lu.UPSCALE_MODEL_PRESETS:
            _v5 = [_v6]
        else:
            return
        _v1 = lu.default_models_dir(self._config.models_dir or None)
        _v4 = [_v2 for _v2 in _v5 if not (_v1 / _v2).is_file()]
        if not _v4:
            return
        _v0 = lu.check_spandrel_dependencies()
        if not _v0['ready'] and self._config.backend == 'auto':
            return
        for _v3 in _v4:
            lu.ensure_model_downloaded(_v3, models_dir=_v1, on_status=self.log_message.emit, on_progress=self.download_progress.emit, cancel_event=self.cancel_event, proxies=self._proxies)

    def run(self) -> None:
        _v7 = lu.get_upscaler()
        _v28 = len(self._items)
        self.batch_started.emit(_v28)
        _v24 = 0
        _v10 = 0
        _v1 = False
        _v27 = time.monotonic()
        try:
            self._precheck_and_download_preset_if_needed()
        except lu.UpscalerCancelledError:
            _v1 = True
        except Exception as _v9:
            if self._config.backend == 'spandrel':
                _v8 = str(_v9)
                self.log_message.emit(f'✗ 模型准备失败，批次终止：{_v8}')
                for _v23, (_v17, _v0) in enumerate(self._items, start=1):
                    _v10 += 1
                    self.item_finished.emit(_v17, _v23, _v28, None, _v8)
                self.batch_finished.emit({'total': _v28, 'succeeded': 0, 'failed': _v10, 'cancelled': False, 'elapsed_sec': round(time.monotonic() - _v27, 2)})
                return
            self.log_message.emit(f'⚠ 预置模型自动下载未就绪（{_v9}），将在 auto 模式下平滑降级离线高频增强')
        for _v23, (_v17, _v21) in enumerate(self._items, start=1):
            if _v1 or self.cancel_event.is_set():
                _v1 = True
                break
            _v15 = Path(_v21).name
            self.item_started.emit(_v17, _v23, _v21)
            self.log_message.emit(f'[{_v23}/{_v28}] 正在超分放大：{_v15} …')
            try:
                _v16 = _v7.upscale_file(_v21, output_dir=self._output_dir or None, config=self._config, cancel_event=self.cancel_event, on_status=self.log_message.emit, on_download_progress=self.download_progress.emit)
                _v24 += 1
                _v26, _v20 = _v16.src_size
                _v13, _v12 = _v16.final_size
                _v4, _v5 = _v16.crop_pixels
                _v3 = f'，微裁切 ({_v4}px, {_v5}px)' if _v4 or _v5 else '，零裁切'
                _v14 = 'LAB原图锁色' if _v16.color_locked else '模型原色'
                if getattr(_v16, 'portrait_refined', False):
                    _v6 = int(round(getattr(_v16, 'effective_skin_strength', 0.0) * 100))
                    _v14 += f'+缎面净颜({_v6}%·{_v16.detected_faces}脸)'
                _v11 = int(getattr(_v16, 'face_enhanced_count', 0) or 0)
                if _v11 > 0:
                    _v14 += f'+五官点睛({_v11}脸)'
                _v19 = getattr(_v16, 'auto_model_scene', '') or ''
                if _v19 == 'dual_portrait_fused':
                    _v18 = '[💎双模融合:人像] '
                elif _v19 == 'dual_scene_ultrasharp':
                    _v18 = '[💎双模智能:场景直通] '
                elif _v19:
                    _v18 = f"[智能选模:{('人像' if _v19 == 'portrait' else '场景')}] "
                else:
                    _v18 = ''
                self.log_message.emit(f'[{_v23}/{_v28}] ✓ 完成 {_v15}：{_v26}×{_v20} → {_v13}×{_v12}（{_v16.backend_used} · {_v18}{_v16.model_name} / {_v14}{_v3}，耗时 {_v16.elapsed_sec:.2f}s）' + (f'\n  ⚠ {_v16.warning}' if _v16.warning else ''))
                self.item_finished.emit(_v17, _v23, _v28, _v16, '')
            except lu.UpscalerCancelledError:
                _v1 = True
                self.log_message.emit(f'[{_v23}/{_v28}] ⏹ 已停止：{_v15}')
                self.item_finished.emit(_v17, _v23, _v28, None, '已停止')
                break
            except Exception as _v9:
                _v10 += 1
                _v8 = str(_v9)
                _log.warning('后台超分失败 %s：%s', _v21, _v8, exc_info=True)
                self.log_message.emit(f'[{_v23}/{_v28}] ✗ 失败 {_v15}：{_v8}')
                self.item_finished.emit(_v17, _v23, _v28, None, _v8)
        _v2 = round(time.monotonic() - _v27, 2)
        _v25 = {'total': _v28, 'succeeded': _v24, 'failed': _v10, 'cancelled': _v1, 'elapsed_sec': _v2}
        _v22 = '已停止' if _v1 else '全部完成'
        self.log_message.emit(f'—— 批次{_v22}：成功 {_v24}/{_v28} 张，失败 {_v10} 张，总耗时 {_v2:.2f}s ——')
        self.batch_finished.emit(_v25)

class VramUnloadWorker(QThread):
    unload_finished = Signal(dict)

    def __init__(self, *, defer_if_busy: bool=True, parent=None) -> None:
        super().__init__(parent)
        self._defer_if_busy = defer_if_busy

    def run(self) -> None:
        try:
            _v1 = lu.unload_model(defer_if_busy=self._defer_if_busy)
        except Exception as _v0:
            _log.debug('后台释放显存忽略异常：%s', _v0, exc_info=True)
            _v1 = {'unloaded': False, 'deferred': False, 'previous_model': '', 'cuda_cache_cleared': False, 'error': str(_v0)}
        self.unload_finished.emit(_v1)

class _ElidedPreviewLabel(QLabel):

    def __init__(self, text: str='', parent=None, *, extra_tip: str='') -> None:
        super().__init__(parent)
        self._raw_text, self._copy_target = ('', '')
        self.setWordWrap(False)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.set_info(text, extra_tip=extra_tip)

    def full_text(self) -> str:
        return self._raw_text

    def set_info(self, text: str, *, full_path: str='', extra_tip: str='') -> None:
        self._raw_text = str(text or '')
        self._copy_target = str(full_path or '')
        _v0 = [self._raw_text] if self._raw_text else []
        if full_path:
            _v0.append(f'完整路径：{full_path}（双击标签可复制路径）')
        if extra_tip:
            _v0.append(extra_tip)
        self.setToolTip('\n'.join(_v0))
        self._refresh_elided()

    def _refresh_elided(self) -> None:
        _v0 = self.width()
        if _v0 <= 24:
            super().setText(self._raw_text)
            return
        _v1 = self.fontMetrics().elidedText(self._raw_text, Qt.TextElideMode.ElideMiddle, max(24, _v0 - 6))
        super().setText(_v1)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._refresh_elided()

    def mouseDoubleClickEvent(self, event) -> None:
        _v0 = self._copy_target or self._raw_text
        if _v0:
            copy_text(_v0)
        super().mouseDoubleClickEvent(event)

class LocalUpscalerWindow(QWidget):
    always_on_top_changed = Signal(bool)

    def __init__(self, ctx=None, parent=None, *, on_gallery_refresh=None, on_set_reference=None, on_send_color_studio=None):
        super().__init__(parent)
        self.ctx = ctx
        self.on_gallery_refresh = on_gallery_refresh
        self.on_set_reference = on_set_reference
        self.on_send_color_studio = on_send_color_studio
        self.files: list[dict] = []
        self._worker: QThread | None = None
        self._showing_original: bool = False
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
        self._catalog_by_name: dict[str, dict] = {}
        self._unload_worker: QThread | None = None
        self._unload_after_batch: bool = False
        self.setWindowTitle(f'{APP_SHORT_NAME} · 本地无损 2K 超分放大（原图色彩物理锁死）')
        _v0 = app_icon()
        if not _v0.isNull():
            self.setWindowIcon(_v0)
        self.resize(1180, 780)
        self.setMinimumSize(880, 600)
        _v2 = QVBoxLayout(self)
        _v2.addLayout(self._build_top_bar())
        if ctx is not None:
            _v3 = PersistentSplitter(ctx.config, 'upscaler.splitter_sizes', [510, 650], orientation=Qt.Orientation.Horizontal)
            _v3.addWidget(self._build_left_panel())
            _v3.addWidget(self._build_right_panel())
            _v3.finish()
        else:
            from PySide6.QtWidgets import QSplitter
            _v3 = QSplitter(Qt.Orientation.Horizontal)
            _v3.addWidget(self._build_left_panel())
            _v3.addWidget(self._build_right_panel())
            _v3.setSizes([510, 650])
        self.main_splitter = _v3
        _v2.addWidget(_v3, stretch=1)
        enable_drop(self, kinds={'dir', 'file'}, on_drop=self._handle_dropped_paths, extensions=set(lu.SUPPORTED_IMAGE_EXTS), hint='松开鼠标将图片或文件夹加入本地无损超分队列', on_reject=self._append_log)
        _v1 = bool(self._cfg_get(ALWAYS_ON_TOP_KEY, False))
        self.apply_always_on_top(_v1, persist=False)
        if ctx is not None:
            restore_window_geometry(self, ctx.config, 'upscaler')
            self._window_saver = WindowStateSaver(self, ctx.config, 'upscaler')
        self.refresh_env_status()
        self._sync_preset_from_state()

    def _build_top_bar(self) -> QHBoxLayout:
        _v0 = QHBoxLayout()
        self.env_badge = QLabel('正在检测本地超分引擎环境…')
        self.env_badge.setMinimumWidth(0)
        self.env_badge.setToolTip('显示当前 PyTorch/CUDA/spandrel/huggingface_hub 依赖与模型状态')
        _v0.addWidget(self.env_badge, stretch=1)
        self.guide_btn = style_button(QPushButton('复制 AI 依赖安装命令'))
        self.guide_btn.setToolTip('复制带 -c constraints.txt 锁死 torch==2.8.0 与 huggingface-hub==0.36.2 的安全安装命令')
        keep_button_text_visible(self.guide_btn)
        self.guide_btn.clicked.connect(lambda *_: self._copy_install_cmd())
        _v0.addWidget(self.guide_btn)
        self.unload_btn = style_button(QPushButton('释放显存'))
        self.unload_btn.setToolTip('立即卸载缓存的超分模型并清空 CUDA 显存缓存')
        keep_button_text_visible(self.unload_btn)
        self.unload_btn.clicked.connect(lambda *_: self._unload_vram())
        _v0.addWidget(self.unload_btn)
        self.pin_btn = style_button(QPushButton('置顶'))
        self.pin_btn.setCheckable(True)
        try:
            self.pin_btn.setIcon(qta.icon('fa5s.thumbtack'))
        except Exception:
            _log.debug('加载置顶图标忽略异常', exc_info=True)
        self.pin_btn.setToolTip('本地超分窗口始终置顶显示（与主窗口视图菜单同步持久化）')
        keep_button_text_visible(self.pin_btn)
        self.pin_btn.toggled.connect(self._on_pin_toggled)
        _v0.addWidget(self.pin_btn)
        return _v0

    def _build_left_panel(self) -> QWidget:
        _v18 = QWidget()
        _v12 = QVBoxLayout(_v18)
        _v12.setContentsMargins(2, 2, 4, 2)
        _v19 = QGroupBox('超分规格、动态模型与原图色彩物理锁死')
        _v3 = form_layout(_v19)
        self.preset_combo = LabeledComboBox([(_v11, _v5) for _v5, (_v11, _v0) in enumerate(RESOLUTION_PRESETS)], tooltip='常用放大目标分辨率下拉列表（如 1536×2752 / 2160×3840 / 原图×2 / 原图×4），等比 Lanczos4 + 居中微裁切保证 0% 几何拉伸', category='目标分辨率')
        self.preset_combo.combo.setFixedWidth(276)
        self.preset_combo.changed.connect(self._on_preset_changed)
        _v3.addRow('常用分辨率', self.preset_combo)
        _v26 = QHBoxLayout()
        self.width_spin = QSpinBox()
        self.width_spin.setRange(16, 16384)
        self.width_spin.setSingleStep(8)
        self.width_spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.width_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.width_spin.setFixedWidth(88)
        self.width_spin.setValue(int(self._cfg_get('upscaler.target_width', 1536)))
        self.width_spin.setSuffix(' px')
        self.width_spin.setToolTip('精确输出目标宽度（像素，支持直接输入或方向键微调）')
        self.height_spin = QSpinBox()
        self.height_spin.setRange(16, 16384)
        self.height_spin.setSingleStep(8)
        self.height_spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.height_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.height_spin.setFixedWidth(88)
        self.height_spin.setValue(int(self._cfg_get('upscaler.target_height', 2752)))
        self.height_spin.setSuffix(' px')
        self.height_spin.setToolTip('精确输出目标高度（像素，支持直接输入或方向键微调）')
        self.swap_size_btn = style_button(QPushButton('⇄ 宽高互换'))
        self.swap_size_btn.setToolTip('一键互换目标宽度与高度（横竖构图快速切换）')
        keep_button_text_visible(self.swap_size_btn)
        self.swap_size_btn.clicked.connect(lambda *_: self._swap_target_wh())
        self.width_spin.valueChanged.connect(self._on_manual_size_edited)
        self.height_spin.valueChanged.connect(self._on_manual_size_edited)
        _v26.addWidget(QLabel('宽'))
        _v26.addWidget(self.width_spin)
        _v26.addWidget(QLabel('× 高'))
        _v26.addWidget(self.height_spin)
        _v26.addWidget(self.swap_size_btn)
        _v26.addStretch(1)
        _v3.addRow('精确像素', _v26)
        self.backend_combo = LabeledComboBox([('自动（有权重/可下载走 spandrel AI，缺省平滑降级离线增强）', 'auto'), ('强制 AI 模型（spandrel .safetensors / 按需自动下载）', 'spandrel'), ('离线高频增强（Lanczos4 + 双边滤波细节锐化）', 'opencv')], tooltip='选择超分推理后端', category='引擎')
        self.backend_combo.combo.setFixedWidth(276)
        self.backend_combo.set_value(str(self._cfg_get('upscaler.backend', 'auto')))
        self.backend_combo.changed.connect(lambda *_: self._cfg_set('upscaler.backend', self.backend_combo.currentData()))
        _v3.addRow('推理引擎', self.backend_combo)
        _v14 = QVBoxLayout()
        _v14.setSpacing(3)
        _v15 = QHBoxLayout()
        self.model_combo = LabeledComboBox([(f'★ {lu.DEFAULT_PRESET_MODEL}', lu.DEFAULT_PRESET_MODEL)], tooltip='内置 4 款极致画质 .safetensors 模型（缺失时点开始自动从 Hugging Face 懒下载），同时自动识别放入 models/upscale/ 的本地模型', category='权重')
        self.model_combo.changed.connect(self._on_model_selection_changed)
        self.download_model_btn = style_button(QPushButton('按需下载'))
        self.download_model_btn.setToolTip('后台异步下载当前选中的内置预置 .safetensors 模型至 models/upscale/（支持断点续传）')
        self.download_model_btn.clicked.connect(lambda *_: self.download_selected_model())
        self.refresh_models_btn = style_button(QPushButton('刷新'))
        self.refresh_models_btn.setToolTip('重新扫描 models/upscale/ 目录动态加载新增模型')
        self.refresh_models_btn.clicked.connect(lambda *_: self.refresh_env_status())
        self.open_models_btn = style_button(QPushButton('模型目录'))
        self.open_models_btn.setToolTip('打开本地 models/upscale/ 文件夹（手动放入 .safetensors 自动识别）')
        self.open_models_btn.clicked.connect(lambda *_: self._open_models_folder())
        _v15.addWidget(self.model_combo, stretch=1)
        _v15.addWidget(self.download_model_btn)
        _v15.addWidget(self.refresh_models_btn)
        _v15.addWidget(self.open_models_btn)
        _v14.addLayout(_v15)
        self.model_desc_label = QLabel('')
        self.model_desc_label.setWordWrap(True)
        self.model_desc_label.setToolTip('当前选中超分模型的架构特征与适用画质场景')
        _v14.addWidget(self.model_desc_label)
        _v3.addRow('模型权重', _v14)
        _v4 = QHBoxLayout()
        self.precision_combo = LabeledComboBox([('自动（NVIDIA GPU 默认启用 FP16 极速加速 · 推荐）', 'auto'), ('FP16 半精度（显存 <2GB · Tensor Core 2倍提速）', 'fp16'), ('FP32 全精度（单精度无压缩计算）', 'fp32')], tooltip='选择推理精度模式：NVIDIA GPU 默认启用 FP16 + cudnn.benchmark 提速 2 倍且无损', category='精度')
        _v9 = str(self._cfg_get('upscaler.precision', 'auto') or 'auto')
        self.precision_combo.set_value(_v9)
        self.precision_combo.changed.connect(lambda *_: self._cfg_set('upscaler.precision', self.precision_combo.currentData()))
        self.tile_combo = LabeledComboBox([('256 px（低显存 ≤2GB）', 256), ('512 px（均衡推荐 · 默认）', 512), ('768 px（大显存快速）', 768), ('1024 px（高显存极速）', 1024)], tooltip='分块推理尺寸（重叠区 32px 余弦平滑羽化无拼缝，防 CUDA OOM）', category='分块')
        self.tile_combo.set_value(int(self._cfg_get('upscaler.tile_size', 512)))
        _v4.addWidget(self.precision_combo, stretch=1)
        _v4.addWidget(self.tile_combo)
        _v3.addRow('精度与分块', _v4)
        _v16 = QHBoxLayout()
        self.color_lock_check = QCheckBox('原图色彩物理锁死（LAB 频率分离零色差）')
        self.color_lock_check.setChecked(bool(self._cfg_get('upscaler.lock_original_color', True)))
        self.color_lock_check.setToolTip('大尺度保边光影锁死 (sigma_L=28~36px) + 大尺度边缘引导色度对齐 (sigma_ab=24px)：100% 释放超分锐度且消除手指/深色衣物边缘色晕，确保白平衡与肤色零色差 (ΔE≤1.2)')
        self.format_combo = LabeledComboBox([('PNG 无损', 'png'), ('WebP 高清', 'webp'), ('JPG 高画质', 'jpg')], tooltip='放大成品保存格式（推荐 PNG 无损保留全部高频纹理）', category='格式')
        self.format_combo.set_value(str(self._cfg_get('upscaler.output_format', 'png')))
        _v16.addWidget(self.color_lock_check, stretch=1)
        _v16.addWidget(self.format_combo)
        _v3.addRow('色彩与格式', _v16)
        _v27 = QHBoxLayout()
        _v27.setSpacing(6)
        self.portrait_refine_check = QCheckBox('✨ 写实人像肤质精修（消油光+保真毛孔）')
        _v10 = bool(self._cfg_get('upscaler.portrait_skin_refine', True))
        self.portrait_refine_check.setChecked(_v10)
        self.portrait_refine_check.setToolTip('人脸+颈部空间门控 + 全分辨率 L* 精细结构豁免：精准挖空保护金丝眼镜框、细金项链、耳环、胡茬、睫毛眉毛与唇齿，仅在皮肤内削 1~1.8px 油刺并 100% 保留真皮细毛孔')
        _v24 = self._cfg_get('upscaler.portrait_refine_strength', 40)
        _v8 = int(round(float(_v24) * 100) if isinstance(_v24, float) and _v24 <= 1.0 else int(_v24))
        _v8 = max(0, min(100, _v8))
        self.portrait_strength_title = QLabel('精修强度')
        self.portrait_strength_slider = QSlider(Qt.Orientation.Horizontal)
        self.portrait_strength_slider.setRange(0, 100)
        self.portrait_strength_slider.setValue(_v8)
        self.portrait_strength_slider.setMinimumWidth(78)
        self.portrait_strength_slider.setToolTip('调节人像消油刺与肤色匀净强度（0%~100%：NMKD-Siax 默认推荐 40% 保真细毛孔，UltraSharp 高锐度模型自动补偿全额消油刺系数）')
        self.portrait_strength_label = QLabel(f'{_v8}%')
        self.portrait_strength_label.setFixedWidth(36)
        self.portrait_strength_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.portrait_strength_slider.setEnabled(_v10)
        self.portrait_strength_title.setEnabled(_v10)
        self.portrait_strength_label.setEnabled(_v10)
        self.portrait_refine_check.toggled.connect(self._on_portrait_refine_toggled)
        self.portrait_strength_slider.valueChanged.connect(self._on_portrait_strength_changed)
        _v27.addWidget(self.portrait_refine_check)
        _v27.addWidget(self.portrait_strength_title)
        _v27.addWidget(self.portrait_strength_slider, stretch=1)
        _v27.addWidget(self.portrait_strength_label)
        _v3.addRow('人像精修', _v27)
        self.fit_mode_combo = LabeledComboBox([('保持原图比例（比例不符时按等效 2K 像素量输出，零裁切）', lu.FIT_MODE_KEEP_ASPECT), ('强制裁切到目标宽高（比例不符时居中裁切，损失 >10% 告警）', lu.FIT_MODE_CROP)], tooltip='保持原图比例：原图与目标比例相近（裁切 ≤2%）时仍精确输出目标尺寸，否则保持原图宽高比按目标像素总量输出（如 3:4 → 约 1776×2368），完整保留构图', category='画幅')
        self.fit_mode_combo.combo.setFixedWidth(276)
        self.fit_mode_combo.set_value(str(self._cfg_get('upscaler.fit_mode', lu.FIT_MODE_KEEP_ASPECT) or lu.FIT_MODE_KEEP_ASPECT))
        self.fit_mode_combo.changed.connect(lambda *_: self._cfg_set('upscaler.fit_mode', self.fit_mode_combo.currentData()))
        _v3.addRow('画幅模式', self.fit_mode_combo)
        _v2 = QHBoxLayout()
        _v2.setSpacing(6)
        _v13 = (resolve_models_dir(self.ctx) / lu.FACE_RESTORE_MODEL).is_file()
        _v25 = self.ctx.config.get('upscaler.face_enhance', None) if self.ctx else None
        _v6 = bool(_v13) if _v25 is None else bool(_v25)
        self.face_enhance_check = QCheckBox('🧑 五官清澈点睛（GFPGAN 解剖分区零变脸）')
        self.face_enhance_check.setChecked(_v6)
        self.face_enhance_check.setToolTip('YuNet 对齐人脸 → GFPGANv1.4 解剖分区亮度融合（护眼镜框硬边，小脸自适应提权）：\n清亮眼白、锐化虹膜眼神光/睫毛与清晰齿缝，肤色、虹膜原色与骨相轮廓 100% 锁定底图零变脸')
        _v23 = self._cfg_get('upscaler.face_enhance_weight', 38)
        try:
            _v7 = int(round(float(_v23) * 100)) if float(_v23) <= 1.0 else int(_v23)
        except (TypeError, ValueError):
            _v7 = 38
        _v7 = max(0, min(int(lu.MAX_FACE_ENHANCE_WEIGHT * 100), _v7))
        self.face_weight_title = QLabel('融合权重')
        self.face_weight_slider = QSlider(Qt.Orientation.Horizontal)
        self.face_weight_slider.setRange(0, int(lu.MAX_FACE_ENHANCE_WEIGHT * 100))
        self.face_weight_slider.setValue(_v7)
        self.face_weight_slider.setMinimumWidth(78)
        self.face_weight_slider.setToolTip('人脸细节融合权重 0%~60%（默认 35%，过高可能改变五官神态）')
        self.face_weight_label = QLabel(f'{_v7}%')
        self.face_weight_label.setFixedWidth(36)
        self.face_weight_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        for _v28 in (self.face_weight_title, self.face_weight_slider, self.face_weight_label):
            _v28.setEnabled(_v6)
        self.face_enhance_check.toggled.connect(self._on_face_enhance_toggled)
        self.face_weight_slider.valueChanged.connect(self._on_face_weight_changed)
        _v2.addWidget(self.face_enhance_check)
        _v2.addWidget(self.face_weight_title)
        _v2.addWidget(self.face_weight_slider, stretch=1)
        _v2.addWidget(self.face_weight_label)
        _v3.addRow('人脸增强', _v2)
        _v17 = QHBoxLayout()
        self.out_dir_edit = QLineEdit(str(self._cfg_get('upscaler.output_dir', '') or ''))
        self.out_dir_edit.setPlaceholderText('留空默认输出至每张源图同级的 upscaled_2k/ 子目录')
        self.out_dir_edit.setToolTip('自定义放大成品统一保存目录（留空则在原图旁自动建 upscaled_2k 目录）')
        self.out_dir_edit.editingFinished.connect(lambda: self._cfg_set('upscaler.output_dir', self.out_dir_edit.text().strip()))
        self.pick_out_btn = style_button(QPushButton('选择…'))
        self.pick_out_btn.setToolTip('浏览并选择输出保存文件夹')
        self.pick_out_btn.clicked.connect(lambda *_: self._pick_output_dir())
        self.open_out_btn = style_button(QPushButton('打开'))
        self.open_out_btn.setToolTip('在系统文件管理器中打开输出目录')
        self.open_out_btn.clicked.connect(lambda *_: self._open_output_dir())
        _v17.addWidget(self.out_dir_edit, stretch=1)
        _v17.addWidget(self.pick_out_btn)
        _v17.addWidget(self.open_out_btn)
        _v3.addRow('输出目录', _v17)
        _v12.addWidget(_v19)
        _v22 = QGroupBox('待超分图片队列（支持直接拖入单张/多张切图或整个文件夹）')
        _v21 = QVBoxLayout(_v22)
        self.add_files_btn = style_button(QPushButton('添加图片…'))
        self.add_files_btn.setToolTip('选择一张或多张本地原图加入超分队列')
        self.add_files_btn.clicked.connect(lambda *_: self._pick_input_files())
        self.add_dir_btn = style_button(QPushButton('添加文件夹…'))
        self.add_dir_btn.setToolTip('递归扫描文件夹内所有支持格式的图片加入超分队列')
        self.add_dir_btn.clicked.connect(lambda *_: self._pick_input_folder())
        self.remove_sel_btn = style_button(QPushButton('移除选中'))
        self.remove_sel_btn.setToolTip('从当前待处理队列中移除选中的条目（不删除磁盘原文件）')
        self.remove_sel_btn.clicked.connect(lambda *_: self._remove_selected())
        self.clear_list_btn = style_button(QPushButton('清空队列'))
        self.clear_list_btn.setToolTip('清空当前队列全部条目')
        self.clear_list_btn.clicked.connect(lambda *_: self._clear_files())
        _v20 = QHBoxLayout()
        _v20.addWidget(self.add_files_btn)
        _v20.addWidget(self.add_dir_btn)
        _v20.addWidget(self.remove_sel_btn)
        _v20.addWidget(self.clear_list_btn)
        _v20.addStretch(1)
        _v21.addLayout(_v20)
        self.file_list = QListWidget()
        self.file_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.file_list.customContextMenuRequested.connect(self._show_list_context_menu)
        self.file_list.currentRowChanged.connect(self._on_current_row_changed)
        self.file_list.setToolTip('点击任一条目可在右侧大图检视区查看原图与放大成品对比')
        _v21.addWidget(self.file_list, stretch=1)
        _v1 = QHBoxLayout()
        self.start_btn = style_button(QPushButton('▶ 开始批量无损超分'), 'primary')
        self.start_btn.setToolTip('在后台异步线程按需准备模型并执行超分推理、精确尺寸对齐与 LAB 色彩物理锁死')
        self.start_btn.clicked.connect(lambda *_: self.start_batch())
        self.stop_btn = style_button(QPushButton('⏹ 停止'))
        self.stop_btn.setEnabled(False)
        self.stop_btn.setToolTip('立即发送中断信号优雅终止当前下载或推理批次')
        self.stop_btn.clicked.connect(lambda *_: self.stop_batch())
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setToolTip('当前模型按需下载或批量超分实时进度')
        _v1.addWidget(self.start_btn)
        _v1.addWidget(self.stop_btn)
        _v1.addWidget(self.progress_bar, stretch=1)
        _v21.addLayout(_v1)
        self.log_browser = QTextBrowser()
        self.log_browser.setMaximumHeight(120)
        self.log_browser.setPlaceholderText('模型下载进度、实时超分耗时、微裁切像素与色彩锁死日志…')
        _v21.addWidget(self.log_browser)
        _v12.addWidget(_v22, stretch=1)
        return _v18

    def _build_right_panel(self) -> QWidget:
        _v1 = QWidget()
        _v0 = QVBoxLayout(_v1)
        _v0.setContentsMargins(4, 2, 2, 2)
        _v0.setSpacing(6)
        _v2 = QHBoxLayout()
        _v2.setContentsMargins(2, 0, 0, 0)
        _v2.setSpacing(6)
        self.preview_info_label = _ElidedPreviewLabel('拖入或选择图片后可在此 100% 放大检视细节与原图色彩对比', extra_tip='显示当前预览图片的原始尺寸、成品尺寸与后端详情')
        _v2.addWidget(self.preview_info_label, stretch=1)
        self.compare_btn = style_button(QPushButton('当前：超分成品（点此切原图对比）'))
        self.compare_btn.setEnabled(False)
        self.compare_btn.setToolTip('保持当前缩放倍率与平移视野，原位瞬切对比超分放大成品与输入原图')
        keep_button_text_visible(self.compare_btn)
        self.compare_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.compare_btn.clicked.connect(lambda *_: self._toggle_compare_mode())
        _v2.addWidget(self.compare_btn)
        self.open_result_dir_btn = style_button(QPushButton('定位文件'))
        self.open_result_dir_btn.setToolTip('在系统文件管理器中打开当前预览图片所在目录')
        keep_button_text_visible(self.open_result_dir_btn)
        self.open_result_dir_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.open_result_dir_btn.clicked.connect(lambda *_: self._reveal_current_file())
        _v2.addWidget(self.open_result_dir_btn)
        _v0.addLayout(_v2)
        self.preview_view = PanZoomView()
        self.preview_view.setToolTip('左键拖拽平移、Ctrl+滚轮光标中心无级缩放、双击切换适应窗口/100%、左右边缘按钮切换上下张')
        self.preview_view.nav_prev.connect(lambda: self._step_row(-1))
        self.preview_view.nav_next.connect(lambda: self._step_row(1))
        _v0.addWidget(self.preview_view, stretch=1)
        self._sync_preview_nav()
        return _v1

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

    def refresh_env_status(self) -> dict:
        _v18 = resolve_models_dir(self.ctx)
        _v12 = lu.probe_upscaler_env(_v18)
        _v5: list[dict] = _v12.get('catalog') or []
        self._catalog_by_name = {_v3['name']: _v3 for _v3 in _v5}
        _v22 = str(self._cfg_get('upscaler.model_path', '') or '').strip()
        _v21 = str(self.model_combo.currentData() or '').strip() or _v22
        if not _v21:
            _v21 = lu.DEFAULT_PRESET_MODEL
        _v14: list[tuple[str, str]] = [('💎 人像旗舰双模融合（皮肤用 NMKD-Siax + 五官服饰用 UltraSharp）', lu.DUAL_FLAGSHIP_MODEL_TOKEN), ('🤖 智能自动选模（人像用 NMKD-Siax / 场景用 UltraSharp）', lu.AUTO_SCENE_MODEL_TOKEN), ('自动优选本地已装安全模型（无本地权重时智能处理）', '')]
        for _v10 in _v5:
            _v19 = _v10['name']
            _v24 = f"约 {int(round(_v10['size_mb']))} MB"
            _v26 = _v10.get('summary') or ''
            if _v10['installed']:
                _v20 = '★ ' if _v10.get('recommended') else '✓ '
                _v25 = '已就绪'
            else:
                _v20 = '★⬇ ' if _v10.get('recommended') else '⬇ '
                _v25 = '按需自动下载'
            if not _v10.get('safe_format', True):
                _v25 += ' · Pickle 需确认来源'
            _v9 = f'{_v20}{_v19}（{_v24} · {_v25} | {_v26}）'
            _v14.append((_v9, _v19))
        _v6 = self.model_combo.combo
        _v4 = self.model_combo.category
        _v6.blockSignals(True)
        _v6.clear()
        self.model_combo._labels = [_v28 for _v28, _v0 in _v14]
        self.model_combo._values = [_v7 for _v1, _v7 in _v14]
        for _v28, _v7 in _v14:
            _v23 = f'{_v4}：{_v28}' if _v4 else _v28
            _v6.addItem(_v23, _v7)
        _v6.blockSignals(False)
        _v27 = _v21
        if _v27 and self.model_combo.findData(_v27) < 0:
            _v2 = Path(_v27).name
            if self.model_combo.findData(_v2) >= 0:
                _v27 = _v2
            else:
                _v27 = lu.DEFAULT_PRESET_MODEL
        _v6.blockSignals(True)
        self.model_combo.set_value(_v27)
        _v6.blockSignals(False)
        self._refresh_selected_model_hint()
        _v8 = f"CUDA ({_v12['device_name']} {_v12['vram_gb']}GB)" if _v12['cuda_available'] else 'CPU'
        _v15 = lu.get_upscaler().loaded_model_name
        _v16 = f' · 驻留显存: {_v15}' if _v15 else ''
        _v13 = len(_v12['models'])
        if _v12['ready']:
            _v11 = '支持按需自动下载' if _v12.get('hf_hub_ready') else '缺 huggingface_hub 自动下载'
            self.env_badge.setText(f'✓ AI 超分就绪：{_v8} · 本地已就绪 {_v13} 个模型（{_v11}）{_v16}')
            self.guide_btn.setVisible(not bool(_v12.get('hf_hub_ready')))
        else:
            _v17 = ', '.join(_v12['missing'])
            self.env_badge.setText(f'ℹ 未装可选推理依赖 ({_v17})：当前自动使用离线 Lanczos4+双边高频增强（{_v8}）')
            self.guide_btn.setVisible(True)
        return _v12

    def _on_model_selection_changed(self, *_) -> None:
        _v0 = str(self.model_combo.currentData() or '').strip()
        self._cfg_set('upscaler.model_path', _v0)
        self._refresh_selected_model_hint()

    def _refresh_selected_model_hint(self) -> None:
        _v5 = str(self.model_combo.currentData() or '').strip()
        if _v5 == lu.DUAL_FLAGSHIP_MODEL_TOKEN:
            _v4 = bool((self._catalog_by_name.get(lu.PORTRAIT_SCENE_MODEL) or {}).get('installed'))
            _v7 = bool((self._catalog_by_name.get(lu.ARCHITECTURE_SCENE_MODEL) or {}).get('installed'))
            _v6 = '✓ 双旗舰模型本地均已就绪' if _v4 and _v7 else '⬇ 缺失模型将在点击开始时后台自动懒下载'
            self.model_desc_label.setText(f'{_v6} · 分区双模协同：面部与颈部皮肤采用 {lu.PORTRAIT_SCENE_MODEL} 呈现真实细腻真皮毛孔；眼睛睫毛、金丝镜框、珠宝项链、礼服刺绣与背景采用 {lu.ARCHITECTURE_SCENE_MODEL} 极致锐化（显存≥6GB 双缓存常驻，<6GB 串行防 OOM）。')
            self.download_model_btn.setEnabled(False)
            self.download_model_btn.setText('双模托管')
            return
        if _v5 == lu.AUTO_SCENE_MODEL_TOKEN:
            _v4 = bool((self._catalog_by_name.get(lu.PORTRAIT_SCENE_MODEL) or {}).get('installed'))
            _v7 = bool((self._catalog_by_name.get(lu.ARCHITECTURE_SCENE_MODEL) or {}).get('installed'))
            _v6 = '✓ 双主力模型本地均已就绪' if _v4 and _v7 else '⬇ 缺失模型将在放大时按图片场景自动懒下载'
            self.model_desc_label.setText(f'{_v6} · 智能路由：画面含明显人像（人脸宽占比 ≥12%）自动调用 {lu.PORTRAIT_SCENE_MODEL}（自然肤质）；无人脸/远景/建筑场景自动切换 {lu.ARCHITECTURE_SCENE_MODEL}（刺绣与建筑锐化）。')
            self.download_model_btn.setEnabled(False)
            self.download_model_btn.setText('智能托管')
            return
        if not _v5:
            self.model_desc_label.setText('特点：优先加载本地 models/upscale/ 目录下首个安全的 .safetensors 权重；若目录为空且处于自动引擎模式，则平滑使用离线高频锐化。')
            self.download_model_btn.setEnabled(False)
            self.download_model_btn.setText('已自动托管')
            return
        _v3 = self._catalog_by_name.get(_v5) or lu.UPSCALE_MODEL_PRESETS.get(_v5) or {}
        _v0 = _v3.get('description') or _v3.get('summary') or '用户自定义外部超分模型权重。'
        _v1 = bool(_v3.get('installed', False))
        _v2 = _v5 in lu.UPSCALE_MODEL_PRESETS
        if _v1:
            self.model_desc_label.setText(f'✓ 本地已就绪 · 特点：{_v0}')
            self.download_model_btn.setEnabled(False)
            self.download_model_btn.setText('✓ 已下载')
        elif _v2:
            self.model_desc_label.setText(f'⬇ 本地未缓存（点击「开始批量无损超分」或「按需下载」将自动拉取） · 特点：{_v0}')
            self.download_model_btn.setEnabled(not self._is_running())
            self.download_model_btn.setText('按需下载')
        else:
            self.model_desc_label.setText(f'特点：{_v0}')
            self.download_model_btn.setEnabled(False)
            self.download_model_btn.setText('本地权重')

    def _sync_preset_from_state(self) -> None:
        _v11 = self.width_spin.value()
        _v2 = self.height_spin.value()
        _v10 = float(self._cfg_get('upscaler.scale_factor', 0.0) or 0.0)
        _v4 = bool(self._cfg_get('upscaler.keep_native_scale', False))
        _v5 = len(RESOLUTION_PRESETS) - 1
        for _v3, (_v0, (_v9, _v6, _v8, _v7)) in enumerate(RESOLUTION_PRESETS[:-1]):
            if _v7 and _v4:
                _v5 = _v3
                break
            if not _v7 and (not _v4) and (_v8 > 0.0) and (abs(_v8 - _v10) < 0.001):
                _v5 = _v3
                break
            if not _v7 and (not _v4) and (_v8 == 0.0) and (_v10 == 0.0) and ((_v9, _v6) == (_v11, _v2)):
                _v5 = _v3
                break
        self.preset_combo.combo.blockSignals(True)
        self.preset_combo.set_value(_v5)
        self.preset_combo.combo.blockSignals(False)
        _v1 = not _v4 and _v10 <= 0.0
        self.width_spin.setEnabled(_v1)
        self.height_spin.setEnabled(_v1)
        self.swap_size_btn.setEnabled(_v1)

    def _on_preset_changed(self, *_) -> None:
        _v2 = int(self.preset_combo.currentData() or 0)
        if not 0 <= _v2 < len(RESOLUTION_PRESETS):
            return
        _v0, (_v5, _v4, _v6, _v3) = RESOLUTION_PRESETS[_v2]
        self._cfg_set('upscaler.keep_native_scale', _v3)
        self._cfg_set('upscaler.scale_factor', _v6)
        _v1 = not _v3 and _v6 <= 0.0
        self.width_spin.setEnabled(_v1)
        self.height_spin.setEnabled(_v1)
        self.swap_size_btn.setEnabled(_v1)
        if _v1 and _v5 > 0 and (_v4 > 0):
            self.width_spin.blockSignals(True)
            self.height_spin.blockSignals(True)
            self.width_spin.setValue(_v5)
            self.height_spin.setValue(_v4)
            self.width_spin.blockSignals(False)
            self.height_spin.blockSignals(False)
            self._cfg_set('upscaler.target_width', _v5)
            self._cfg_set('upscaler.target_height', _v4)

    def _on_manual_size_edited(self, *_) -> None:
        self._cfg_set('upscaler.keep_native_scale', False)
        self._cfg_set('upscaler.scale_factor', 0.0)
        self._cfg_set('upscaler.target_width', self.width_spin.value())
        self._cfg_set('upscaler.target_height', self.height_spin.value())
        self._sync_preset_from_state()

    def _swap_target_wh(self) -> None:
        _v1, _v0 = (self.width_spin.value(), self.height_spin.value())
        self.width_spin.setValue(_v0)
        self.height_spin.setValue(_v1)

    def _on_portrait_refine_toggled(self, checked: bool) -> None:
        _v0 = bool(checked)
        self.portrait_strength_slider.setEnabled(_v0)
        self.portrait_strength_title.setEnabled(_v0)
        self.portrait_strength_label.setEnabled(_v0)
        self._cfg_set('upscaler.portrait_skin_refine', _v0)

    def _on_portrait_strength_changed(self, value: int) -> None:
        _v0 = max(0, min(100, int(value)))
        self.portrait_strength_label.setText(f'{_v0}%')
        self._cfg_set('upscaler.portrait_refine_strength', _v0)

    def _on_face_enhance_toggled(self, on: bool) -> None:
        for _v0 in (self.face_weight_title, self.face_weight_slider, self.face_weight_label):
            _v0.setEnabled(bool(on))
        self._cfg_set('upscaler.face_enhance', bool(on))

    def _on_face_weight_changed(self, value: int) -> None:
        _v0 = max(0, min(int(lu.MAX_FACE_ENHANCE_WEIGHT * 100), int(value)))
        self.face_weight_label.setText(f'{_v0}%')
        self._cfg_set('upscaler.face_enhance_weight', _v0)

    def build_current_config(self) -> lu.UpscaleConfig:
        _v15 = int(self.preset_combo.currentData() or 0)
        _v16 = 0.0
        _v7 = False
        if 0 <= _v15 < len(RESOLUTION_PRESETS):
            _v1, _v0, _v16, _v7 = RESOLUTION_PRESETS[_v15][1]
        _v20 = self.width_spin.value()
        _v18 = self.height_spin.value()
        _v2 = str(self.backend_combo.currentData() or 'auto')
        _v9 = str(self.model_combo.currentData() or '').strip()
        _v14 = str(self.precision_combo.currentData() or 'auto')
        _v19 = int(self.tile_combo.currentData() or 512)
        _v8 = self.color_lock_check.isChecked()
        _v12 = self.portrait_refine_check.isChecked()
        _v11 = int(self.portrait_strength_slider.value())
        _v13 = round(_v11 / 100.0, 4)
        _v5 = str(self.fit_mode_combo.currentData() or lu.FIT_MODE_KEEP_ASPECT)
        _v3 = self.face_enhance_check.isChecked()
        _v4 = int(self.face_weight_slider.value())
        _v6 = str(self.format_combo.currentData() or 'png')
        _v10 = self.out_dir_edit.text().strip()
        _v17 = f'_x{int(_v16)}' if _v16 > 0 and float(_v16).is_integer() else '_4k' if not _v7 and _v16 == 0 and (max(_v20, _v18) >= 3840) else '_2k'
        self._cfg_set('upscaler.target_width', _v20)
        self._cfg_set('upscaler.target_height', _v18)
        self._cfg_set('upscaler.scale_factor', _v16)
        self._cfg_set('upscaler.keep_native_scale', _v7)
        self._cfg_set('upscaler.backend', _v2)
        self._cfg_set('upscaler.model_path', _v9)
        self._cfg_set('upscaler.precision', _v14)
        self._cfg_set('upscaler.fp16', _v14 != 'fp32')
        self._cfg_set('upscaler.tile_size', _v19)
        self._cfg_set('upscaler.lock_original_color', _v8)
        self._cfg_set('upscaler.portrait_skin_refine', _v12)
        self._cfg_set('upscaler.portrait_refine_strength', _v11)
        self._cfg_set('upscaler.fit_mode', _v5)
        self._cfg_set('upscaler.face_enhance', _v3)
        self._cfg_set('upscaler.face_enhance_weight', _v4)
        self._cfg_set('upscaler.output_format', _v6)
        self._cfg_set('upscaler.output_dir', _v10)
        return lu.UpscaleConfig(target_width=_v20, target_height=_v18, scale_factor=_v16, keep_native_scale=_v7, lock_original_color=_v8, skin_refinement=_v12, skin_refine_strength=_v13, auto_select_model=_v9 == lu.AUTO_SCENE_MODEL_TOKEN, dual_model_fusion=_v9 == lu.DUAL_FLAGSHIP_MODEL_TOKEN, portrait_skin_refine=_v12, portrait_refine_strength=_v13, fit_mode=_v5, face_enhance=_v3, face_enhance_weight=round(_v4 / 100.0, 4), backend=_v2, model_path=_v9, models_dir=str(resolve_models_dir(self.ctx)), auto_download=True, precision=_v14, tile_size=_v19, output_format=_v6, suffix=_v17).normalized()

    def add_files(self, paths) -> int:
        _v4 = {os.path.normcase(_v5['path']) for _v5 in self.files}
        _v2: list[Path] = []
        for _v8 in paths or []:
            if not _v8:
                continue
            _v7 = Path(str(_v8)).expanduser()
            if _v7.is_file() and _v7.suffix.lower() in lu.SUPPORTED_IMAGE_EXTS:
                _v2.append(_v7.resolve())
            elif _v7.is_dir():
                try:
                    for _v9 in sorted(_v7.rglob('*')):
                        if _v9.is_file() and _v9.suffix.lower() in lu.SUPPORTED_IMAGE_EXTS:
                            _v2.append(_v9.resolve())
                except OSError:
                    _log.debug('扫描拖入目录忽略异常：%s', _v7, exc_info=True)
        _v0 = 0
        for _v1 in _v2:
            _v6 = os.path.normcase(str(_v1))
            if _v6 in _v4:
                continue
            _v4.add(_v6)
            _v3 = {'path': str(_v1), 'status': '待处理', 'output_path': '', 'summary': ''}
            self.files.append(_v3)
            _v5 = QListWidgetItem(self._format_entry_text(_v3))
            self.file_list.addItem(_v5)
            _v0 += 1
        if _v0 and self.file_list.currentRow() < 0 and (self.file_list.count() > 0):
            self.file_list.setCurrentRow(0)
        self._sync_preview_nav()
        if _v0:
            self._append_log(f'已加入队列 {_v0} 张图片（当前共 {len(self.files)} 张）')
        return _v0

    def _handle_dropped_paths(self, paths: list[str], *_extra) -> None:
        self.add_files(paths)

    @staticmethod
    def _format_entry_text(entry: dict) -> str:
        _v1 = Path(entry['path']).name
        _v2 = entry.get('status') or '待处理'
        _v0 = f" · {entry['summary']}" if entry.get('summary') else ''
        return f'[{_v2}] {_v1}{_v0}'

    def _refresh_row_text(self, row: int) -> None:
        if 0 <= row < len(self.files) and row < self.file_list.count():
            self.file_list.item(row).setText(self._format_entry_text(self.files[row]))

    def _pick_input_files(self) -> None:
        _v0, _ = QFileDialog.getOpenFileNames(self, '选择要无损超分放大的图片', '', '图片文件 (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)')
        if _v0:
            self.add_files(_v0)

    def _pick_input_folder(self) -> None:
        _v0 = QFileDialog.getExistingDirectory(self, '选择包含原图的文件夹')
        if _v0:
            self.add_files([_v0])

    def _remove_selected(self) -> None:
        if self._is_running():
            QMessageBox.information(self, '任务运行中', '请先停止当前任务再移除条目。')
            return
        _v0 = self.file_list.currentRow()
        if not 0 <= _v0 < len(self.files):
            return
        self.files.pop(_v0)
        self.file_list.takeItem(_v0)
        if self.files:
            self.file_list.setCurrentRow(min(_v0, len(self.files) - 1))
        else:
            self._update_preview(-1)
        self._sync_preview_nav()

    def _clear_files(self) -> None:
        if self._is_running():
            QMessageBox.information(self, '任务运行中', '请先停止当前任务再清空队列。')
            return
        self.files.clear()
        self.file_list.clear()
        self.progress_bar.setValue(0)
        self._update_preview(-1)
        self._sync_preview_nav()

    def _pick_output_dir(self) -> None:
        _v0 = QFileDialog.getExistingDirectory(self, '选择超分输出目录', self.out_dir_edit.text().strip())
        if _v0:
            self.out_dir_edit.setText(_v0)
            self._cfg_set('upscaler.output_dir', _v0)

    def _open_output_dir(self) -> None:
        _v3 = self.out_dir_edit.text().strip()
        if not _v3:
            _v2 = self.file_list.currentRow()
            if 0 <= _v2 < len(self.files):
                _v0 = self.files[_v2].get('output_path')
                _v3 = str(Path(_v0).parent if _v0 else Path(self.files[_v2]['path']).parent / 'upscaled_2k')
        if not _v3:
            QMessageBox.information(self, '打开输出目录', '尚未设置自定义目录且队列为空。')
            return
        _v1 = Path(_v3).expanduser()
        _v1.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(_v1)))

    def _open_models_folder(self) -> None:
        _v0 = resolve_models_dir(self.ctx)
        _v0.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(_v0)))

    def _copy_install_cmd(self) -> None:
        _v1 = lu.build_install_guidance()
        _v0 = _v1.splitlines()[-1].strip()
        copy_text(_v0)
        QMessageBox.information(self, '已复制安全安装命令', f'{_v1}\n\n（命令已复制到剪贴板，安装完成后点「刷新」即可按需下载或加载 .safetensors 模型）')

    def _unload_vram(self) -> bool:
        if self._unload_worker is not None and self._unload_worker.isRunning():
            return False
        if self._is_running():
            self._unload_after_batch = True
            self._append_log('⏳ 后台任务运行中，已预约在当前批次完成后自动卸载模型并释放显存（界面零阻塞）')
            _v0 = VramUnloadWorker(defer_if_busy=True, parent=self)
            self._unload_worker = _v0
            _v0.start()
            return True
        self.unload_btn.setEnabled(False)
        _v0 = VramUnloadWorker(defer_if_busy=True, parent=self)
        _v0.unload_finished.connect(self._on_vram_unload_finished)
        self._unload_worker = _v0
        _v0.start()
        return True

    def _on_vram_unload_finished(self, info: dict) -> None:
        self.unload_btn.setEnabled(True)
        self.refresh_env_status()
        if info.get('deferred'):
            _v0 = f"⏳ 模型 {info.get('previous_model') or ''} 正在推理中，已预约完成后立即释放显存"
        elif info.get('unloaded'):
            _v0 = f"已卸载模型 {info.get('previous_model')} 并释放显存缓存"
        else:
            _v0 = '当前无驻留模型（已后台同步清理缓存）'
        self._append_log(_v0)

    def _is_running(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def _set_busy_controls(self, busy: bool) -> None:
        self.start_btn.setEnabled(not busy)
        self.stop_btn.setEnabled(busy)
        self.model_combo.setEnabled(not busy)
        self.unload_btn.setEnabled(not busy)
        self.unload_btn.setToolTip('后台任务运行中已禁用显存释放，请等待完成或停止后再释放' if busy else '后台异步卸载已缓存的超分模型并清空 CUDA 显存缓存')
        if busy:
            self.download_model_btn.setEnabled(False)
        else:
            self._refresh_selected_model_hint()

    def download_selected_model(self) -> bool:
        if self._is_running():
            return False
        _v1 = str(self.model_combo.currentData() or '').strip()
        if _v1 not in lu.UPSCALE_MODEL_PRESETS:
            return False
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self._set_busy_controls(True)
        _v0 = ModelDownloadWorker(_v1, models_dir=resolve_models_dir(self.ctx), proxies=_resolve_download_proxies(self.ctx), parent=self)
        _v0.download_progress.connect(self._on_worker_download_progress)
        _v0.log_message.connect(self._append_log)
        _v0.download_finished.connect(self._on_model_download_finished)
        self._worker = _v0
        _v0.start()
        return True

    def _on_worker_download_progress(self, done_bytes: int, total_bytes: int) -> None:
        if total_bytes > 0:
            _v0 = max(0, min(100, int(done_bytes * 100 // total_bytes)))
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(_v0)
        else:
            self.progress_bar.setRange(0, 0)

    def _on_model_download_finished(self, ok: bool, _saved_path: str, _err: str) -> None:
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100 if ok else 0)
        self._set_busy_controls(False)
        self.refresh_env_status()

    def start_batch(self) -> bool:
        if self._is_running():
            return False
        if not self.files:
            QMessageBox.information(self, '本地无损超分放大', '请先添加或拖入要放大的图片。')
            return False
        try:
            _v0 = self.build_current_config()
        except ValueError as _v1:
            QMessageBox.warning(self, '参数错误', str(_v1))
            return False
        _v4 = [(_v2, _v3['path']) for _v2, _v3 in enumerate(self.files) if _v3.get('status') != '已完成']
        if not _v4:
            _v4 = [(_v2, _v3['path']) for _v2, _v3 in enumerate(self.files)]
        self._batch_total = max(1, len(_v4))
        self.progress_bar.setRange(0, self._batch_total)
        self.progress_bar.setValue(0)
        self._set_busy_controls(True)
        _v5 = UpscaleBatchWorker(_v4, output_dir=self.out_dir_edit.text().strip(), config=_v0, proxies=_resolve_download_proxies(self.ctx), parent=self)
        _v5.download_progress.connect(self._on_worker_download_progress)
        _v5.item_started.connect(self._on_worker_item_started)
        _v5.item_finished.connect(self._on_worker_item_finished)
        _v5.log_message.connect(self._append_log)
        _v5.batch_finished.connect(self._on_worker_batch_finished)
        self._worker = _v5
        _v5.start()
        return True

    def stop_batch(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self.stop_btn.setEnabled(False)
            self._append_log('正在请求停止当前后台任务…')
            _v0 = getattr(self._worker, 'request_cancel', None)
            if callable(_v0):
                _v0()

    def _on_worker_item_started(self, row_idx: int, step: int, _src: str) -> None:
        _v0 = getattr(self, '_batch_total', 1)
        self.progress_bar.setRange(0, max(1, _v0))
        self.progress_bar.setValue(max(0, step - 1))
        if 0 <= row_idx < len(self.files):
            self.files[row_idx]['status'] = '放大中…'
            self._refresh_row_text(row_idx)

    def _on_worker_item_finished(self, row_idx: int, step: int, total: int, result_obj, err_msg: str) -> None:
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(step)
        if not 0 <= row_idx < len(self.files):
            return
        _v0 = self.files[row_idx]
        if result_obj is not None:
            _v4, _v3 = result_obj.src_size
            _v2, _v1 = result_obj.final_size
            _v0['status'] = '已完成'
            _v0['output_path'] = result_obj.output_path
            _v0['result'] = result_obj
            _v0['summary'] = f'{_v4}×{_v3} → {_v2}×{_v1} ({result_obj.elapsed_sec:.1f}s)'
        else:
            _v0['status'] = '已停止' if err_msg == '已停止' else '失败'
            _v0['summary'] = err_msg[:80]
        self._refresh_row_text(row_idx)
        if self.file_list.currentRow() == row_idx:
            self._showing_original = False
            self._update_preview(row_idx, preserve_zoom=True)

    def _on_worker_batch_finished(self, summary: dict) -> None:
        self._set_busy_controls(False)
        _v0 = self._unload_after_batch
        self._unload_after_batch = False
        if _v0:
            if self._unload_worker is not None and self._unload_worker.isRunning():
                self._unload_worker.wait(500)
            self._unload_vram()
        else:
            self.refresh_env_status()
        if summary.get('succeeded', 0) > 0 and callable(self.on_gallery_refresh):
            try:
                self.on_gallery_refresh()
            except Exception:
                _log.debug('联动刷新产出图库忽略异常', exc_info=True)

    def _append_log(self, text: str) -> None:
        self.log_browser.append(str(text))

    def _on_current_row_changed(self, row: int) -> None:
        self._showing_original = False
        self._update_preview(row, preserve_zoom=False)
        self._sync_preview_nav()

    def _step_row(self, delta: int) -> None:
        _v0 = self.file_list.currentRow() + delta
        if 0 <= _v0 < len(self.files):
            self.file_list.setCurrentRow(_v0)
        else:
            self._sync_preview_nav()

    def _sync_preview_nav(self) -> None:
        _v5 = len(self.files)
        _v2 = self.file_list.currentRow()
        _v1 = _v5 > 0 and _v2 > 0
        _v0 = _v5 > 0 and 0 <= _v2 < _v5 - 1
        _v4 = '上一张（←）' if _v1 else '已是第一张' if _v5 else '队列为空'
        _v3 = '下一张（→）' if _v0 else '已是最后一张' if _v5 else '队列为空'
        self.preview_view.set_nav_state(_v1, _v0, prev_tip=_v4, next_tip=_v3)

    def _toggle_compare_mode(self) -> None:
        _v0 = self.file_list.currentRow()
        if not 0 <= _v0 < len(self.files):
            return
        if not self.files[_v0].get('output_path'):
            return
        self._showing_original = not self._showing_original
        self._update_preview(_v0, preserve_zoom=True)

    def _load_preview_pixmap(self, path: str, *, preserve_zoom: bool) -> tuple[int, int] | None:
        if not path or not Path(path).is_file():
            self.preview_view.clear_image()
            return None
        _v1 = QImageReader(str(path))
        _v1.setAutoTransform(True)
        _v0 = _v1.read()
        if _v0.isNull():
            self.preview_view.clear_image()
            return None
        self.preview_view.set_pixmap(QPixmap.fromImage(_v0), preserve_mode=preserve_zoom)
        return (_v0.width(), _v0.height())

    def _update_preview(self, row: int, *, preserve_zoom: bool=False) -> None:
        if not 0 <= row < len(self.files):
            self.preview_view.clear_image()
            self.compare_btn.setEnabled(False)
            self.preview_info_label.set_info('拖入或选择图片后可在此 100% 放大检视细节与原图色彩对比')
            return
        _v5 = self.files[row]
        _v7 = str(_v5.get('output_path') or '')
        _v6 = bool(_v7 and Path(_v7).is_file())
        self.compare_btn.setEnabled(_v6)
        if _v6 and (not self._showing_original):
            _v4 = _v7
            self.compare_btn.setText('当前：超分成品（点此切原图对比）')
            keep_button_text_visible(self.compare_btn)
            _v3 = self._load_preview_pixmap(_v4, preserve_zoom=preserve_zoom)
            _v8: lu.UpscaleResult | None = _v5.get('result')
            if _v8 is not None:
                _v0, _v1 = _v8.crop_pixels
                _v9 = f'+人像精修({_v8.detected_faces}脸)' if getattr(_v8, 'portrait_refined', False) else ''
                _v10 = f"【超分放大成品】{Path(_v7).name} · {_v8.src_size[0]}×{_v8.src_size[1]} → {_v8.final_size[0]}×{_v8.final_size[1]} · {('LAB色彩锁死' if _v8.color_locked else '未锁色')}{_v9} · {_v8.backend_used}"
                self.preview_info_label.set_info(_v10, full_path=_v7, extra_tip=f'居中微裁切：({_v0}px, {_v1}px)')
            else:
                _v2 = f' · {_v3[0]}×{_v3[1]}' if _v3 else ''
                self.preview_info_label.set_info(f'【超分放大成品】{Path(_v7).name}{_v2}', full_path=_v7)
        else:
            _v4 = _v5['path']
            if _v6:
                self.compare_btn.setText('当前：输入原图（点此切回超分成品）')
            else:
                self.compare_btn.setText('当前：输入原图（放大后可对比）')
            keep_button_text_visible(self.compare_btn)
            _v3 = self._load_preview_pixmap(_v4, preserve_zoom=preserve_zoom)
            _v2 = f' · {_v3[0]}×{_v3[1]}' if _v3 else ''
            self.preview_info_label.set_info(f'【输入原图】{Path(_v4).name}{_v2}', full_path=_v4)

    def _reveal_current_file(self) -> None:
        _v2 = self.file_list.currentRow()
        if not 0 <= _v2 < len(self.files):
            return
        _v0 = self.files[_v2]
        _v3 = _v0.get('output_path') or _v0['path']
        _v1 = Path(_v3).parent
        if _v1.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(_v1)))

    def _show_list_context_menu(self, pos) -> None:
        _v1 = self.file_list.itemAt(pos)
        if _v1 is None:
            return
        _v3 = self.file_list.row(_v1)
        if not 0 <= _v3 < len(self.files):
            return
        entry = self.files[_v3]
        out_path = str(entry.get('output_path') or '')
        _v0 = bool(out_path and Path(out_path).is_file())
        active_path = out_path if _v0 else entry['path']
        _v2 = QMenu(self)
        _v2.addAction('打开所在文件夹', lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(active_path).parent))))
        _v2.addAction('复制源图路径', lambda: copy_text(entry['path']))
        if _v0:
            _v2.addAction('复制放大成品路径', lambda: copy_text(out_path))
        if callable(self.on_set_reference):
            _v2.addAction('将此图设为批量刷图参考图', lambda: self.on_set_reference([active_path]))
        if callable(self.on_send_color_studio):
            _v2.addAction('送入专业批量调色工作台…', lambda: self.on_send_color_studio([active_path]))
        _v2.addSeparator()
        _v2.addAction('从列表中移除', self._remove_selected)
        _v2.exec(self.file_list.mapToGlobal(pos))

    def closeEvent(self, event) -> None:
        if self._is_running():
            if QGuiApplication.platformName() == 'offscreen':
                self.stop_batch()
                if self._worker is not None:
                    self._worker.wait(2000)
            else:
                _v0 = QMessageBox.question(self, '任务正在运行', '当前仍有模型下载或图片超分在后台执行，关闭窗口将停止未完成任务。确定停止并关闭吗？')
                if _v0 != QMessageBox.StandardButton.Yes:
                    event.ignore()
                    return
                self.stop_batch()
                if self._worker is not None:
                    self._worker.wait(3000)
        if self._unload_worker is not None and self._unload_worker.isRunning():
            self._unload_worker.wait(1500)
        super().closeEvent(event)
