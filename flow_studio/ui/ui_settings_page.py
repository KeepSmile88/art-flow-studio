#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import qtawesome as qta
from PySide6.QtWidgets import QCheckBox, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget
from flow_studio.ui.edge_hide import set_always_on_top
from flow_studio.ui.settings_schema import SETTINGS_SCHEMA, split_schema_by_tier
from flow_studio.ui.ui_drop import enable_drop
from flow_studio.ui.ui_widgets import WideComboBox, safe_emit
DEFAULT_FONT_LABEL = '（跟随系统默认）'

class SettingsPageMixin:

    def _build_settings_tab(self) -> QWidget:
        _v26 = QWidget()
        self.settings_tab_widget = _v26
        from flow_studio.ui.ui_widgets import button_row, page_layout, settings_label_width
        _v17 = ['字体', '字号', '预览', '排除目录', '已装版本', 'GPU 状态', '性能', '对齐/VAD']
        _v17 += [_v16 for _v1, _v15 in SETTINGS_SCHEMA for _v2, _v3, _v16, _v0 in _v15]
        self._settings_label_w = settings_label_width(_v17)
        self._settings_grids = []
        self._basic_setting_boxes: list[QGroupBox] = []
        self._advanced_setting_boxes: list[QGroupBox] = []
        self._setting_widgets: dict[str, QWidget] = {}
        _v19 = page_layout(_v26)
        _v25 = QHBoxLayout()
        _v25.setContentsMargins(0, 0, 0, 0)
        _v25.setSpacing(12)
        _v25.addWidget(QLabel('基础设置：所有选项均自带开箱即用的最佳默认设置，改动即时自动保存到 config.toml。'), stretch=1)
        _v24 = bool(self.ctx.config.get('ui.show_advanced_settings', False))
        self.show_advanced_settings_check = QCheckBox('显示高级设置')
        self.show_advanced_settings_check.setToolTip('展开/收起并发线程、浏览器底层、代理、CLI 路径、WhisperX 与日志等专业参数（均已内置最佳默认值，日常无需修改）')
        self.show_advanced_settings_check.setChecked(_v24)
        self.show_advanced_settings_check.toggled.connect(lambda v: self.set_advanced_settings_visible(bool(v)))
        _v25.addWidget(self.show_advanced_settings_check)
        _v19.addLayout(_v25)
        _v23 = QScrollArea()
        _v23.setWidgetResizable(True)
        _v14 = QWidget()
        _v18 = QVBoxLayout(_v14)
        _v18.setContentsMargins(0, 0, 0, 0)
        _v18.setSpacing(8)
        _v10 = self._build_font_group()
        self._basic_setting_boxes.append(_v10)
        _v18.addWidget(_v10)
        _v22 = QPushButton('恢复全部设置默认')
        _v22.setToolTip('把基础与高级全部设置一键恢复出厂默认（账号/任务数据不受影响）')
        _v22.clicked.connect(lambda *_: self._restore_settings_defaults())
        from flow_studio.ui.ui_config_port import export_config_dialog, import_config_dialog
        _v9 = QPushButton('导出全部配置')
        _v9.setToolTip('分节导出全量配置预设包（敏感默认剔除）')
        _v9.clicked.connect(lambda *_: export_config_dialog(self.ctx, self))
        _v13 = QPushButton('导入配置')
        _v13.setToolTip('导入预设包：先预览差异，确认后应用')
        _v13.clicked.connect(lambda *_: import_config_dialog(self.ctx, self))
        _v20 = QGroupBox('配置备份与分享')
        _v21 = QVBoxLayout(_v20)
        _v21.addLayout(button_row([_v9, _v13, _v22], align_left=False))
        self._basic_setting_boxes.append(_v20)
        _v18.addWidget(_v20)
        _v7, _v6 = split_schema_by_tier()
        for _v12, _v15 in _v7:
            _v8 = self._build_schema_group_box(_v12, _v15)
            self._basic_setting_boxes.append(_v8)
            _v18.addWidget(_v8)
        self.advanced_settings_container = QWidget()
        _v5 = QVBoxLayout(self.advanced_settings_container)
        _v5.setContentsMargins(0, 0, 0, 0)
        _v5.setSpacing(8)
        _v4 = QLabel('⚙️ 高级设置（专业底层参数，均已内置最佳默认值，非必要无需修改）：')
        _v5.addWidget(_v4)
        _v11 = self._build_gallery_group()
        _v27 = self._build_whisperx_group()
        self._advanced_setting_boxes.extend([_v11, _v27])
        _v5.addWidget(_v11)
        _v5.addWidget(_v27)
        for _v12, _v15 in _v6:
            _v8 = self._build_schema_group_box(_v12, _v15)
            self._advanced_setting_boxes.append(_v8)
            _v5.addWidget(_v8)
        self.advanced_settings_container.setVisible(_v24)
        _v18.addWidget(self.advanced_settings_container)
        _v18.addStretch()
        _v23.setWidget(_v14)
        _v19.addWidget(_v23, stretch=1)
        return _v26

    def _build_schema_group_box(self, group_name: str, items: list) -> QGroupBox:
        from PySide6.QtWidgets import QGridLayout, QSizePolicy
        from flow_studio.ui.ui_widgets import SETTINGS_COLUMN_SPACING, SETTINGS_MARGINS, WrapLabel
        _v0 = QGroupBox(group_name)
        _v5 = QGridLayout(_v0)
        _v5.setHorizontalSpacing(SETTINGS_COLUMN_SPACING)
        _v5.setVerticalSpacing(6)
        _v5.setContentsMargins(*SETTINGS_MARGINS)
        _v5.setColumnMinimumWidth(0, self._settings_label_w)
        _v5.setColumnMinimumWidth(2, self._settings_label_w)
        _v5.setColumnStretch(1, 1)
        _v5.setColumnStretch(3, 1)
        self._settings_grids.append(_v5)
        _v14 = _v1 = 0
        for _v9, _v8, _v11, _v4 in items:
            _v15 = self._setting_widget(_v9, _v8, _v4)
            if _v9 in ('select', 'number'):
                _v15.setMaximumWidth(360)
                _v15.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            _v3 = self._default_value(_v8, None)
            _v2 = f'；默认值：{_v3}' if _v3 not in (None, '') else ''
            _v15.setToolTip(f'{_v11}（改动即时保存到 config.toml{_v2}）')
            _v10 = WrapLabel(_v11)
            _v10.setFixedWidth(self._settings_label_w)
            if _v9 in ('text', 'path'):
                if _v1:
                    _v14 += 1
                    _v1 = 0
                _v5.addWidget(_v10, _v14, 0)
                _v5.addWidget(_v15, _v14, 1, 1, 3)
                _v14 += 1
            else:
                _v5.addWidget(_v10, _v14, _v1 * 2)
                _v6 = QWidget()
                _v7 = QHBoxLayout(_v6)
                _v7.setContentsMargins(0, 0, 0, 0)
                _v7.setSpacing(0)
                _v7.addWidget(_v15, stretch=100)
                _v7.addStretch(1)
                _v6._setting_widget = _v15
                _v5.addWidget(_v6, _v14, _v1 * 2 + 1)
                _v1 += 1
                if _v1 == 2:
                    _v1 = 0
                    _v14 += 1
        self._settings_grid_rows = _v14 + (1 if _v1 else 0)
        if group_name in ('代理', '代理（高级）'):
            _v13 = QPushButton(qta.icon('fa5s.plug'), '测试连通性')
            _v13.setToolTip('按当前代理配置测试连通性；失败默认阻止直连防 IP 泄漏')
            _v13.setMaximumWidth(140)
            _v13.clicked.connect(lambda *_: self._test_proxy())
            self.proxy_test_btn = _v13
            _v12 = QHBoxLayout()
            _v12.addStretch()
            _v12.addWidget(_v13)
            _v5.addLayout(_v12, self._settings_grid_rows, 0, 1, 4)
        return _v0

    def set_advanced_settings_visible(self, visible: bool, *, save: bool=True) -> None:
        _v2 = bool(visible)
        if 'advanced_settings_container' in self.__dict__:
            self.advanced_settings_container.setVisible(_v2)
        if 'show_advanced_settings_check' in self.__dict__:
            _v0 = self.show_advanced_settings_check
            if _v0.isChecked() != _v2:
                _v0.blockSignals(True)
                _v0.setChecked(_v2)
                _v0.blockSignals(False)
        if save:
            self.ctx.config.set('ui.show_advanced_settings', _v2)
        _v1 = getattr(self, 'output_panel', None)
        if _v1 is not None and hasattr(_v1, 'set_advanced_output_visible'):
            _v1.set_advanced_output_visible(_v2, save=False)

    def _build_font_group(self) -> QGroupBox:
        from PySide6.QtGui import QFontDatabase
        _v0 = QGroupBox('字体与主题（实时生效）')
        from flow_studio.ui.ui_widgets import compact_width, form_layout
        _v5 = form_layout(_v0, self._settings_label_w)
        _v4 = QFontDatabase.families()
        _v1 = [f for f in _v4 if any((k in f for k in ('Microsoft YaHei', 'Microsoft JhengHei', 'YaHei', 'PingFang', 'Noto Sans CJK', 'Source Han', 'SimSun', 'SimHei')))]
        _v7 = _v1 + [f for f in _v4 if f not in _v1]
        self.font_family_combo = WideComboBox()
        self.font_family_combo.setEditable(True)
        self.font_family_combo.addItem(DEFAULT_FONT_LABEL, '')
        for _v3 in _v7:
            self.font_family_combo.addItem(_v3, _v3)
        self.font_family_combo.setToolTip('选择界面字体（中文字体排在前面），改完立即生效')
        compact_width(self.font_family_combo, 320)
        _v2 = str(getattr(self, 'font_family', '') or '')
        if not _v2 or _v2 == DEFAULT_FONT_LABEL:
            self.font_family_combo.setCurrentIndex(0)
        else:
            _v6 = self.font_family_combo.findText(_v2)
            if _v6 >= 0:
                self.font_family_combo.setCurrentIndex(_v6)
            else:
                self.font_family_combo.setCurrentText(_v2)

        def _on_font_text_changed(fam: str) -> None:
            _v0 = '' if fam in ('', DEFAULT_FONT_LABEL) else fam
            self.apply_font(family=_v0)
        self.font_family_combo.currentTextChanged.connect(_on_font_text_changed)
        _v5.addRow('字体', self.font_family_combo)
        from flow_studio.ui.ui_widgets import LabeledSlider
        self.font_size_slider = LabeledSlider('字号', 8, 20, int(self.ctx.config.get('ui.font_size', 10) or 10), 10, unit='pt', width=160, show_category=False)
        self.font_size_slider.setToolTip('拖动实时调整全局字号（双击恢复默认 10pt）')
        self.font_size_label = self.font_size_slider.value_label
        self.font_size_slider.valueChanged.connect(lambda v: self.apply_font(points=v))
        _v5.addRow('字号', self.font_size_slider)
        self.font_preview_label = QLabel('批量刷图 Prompt 1234567890 AaBbCc 祷告女子')
        self.font_preview_label.setToolTip('字体/字号/主题实时预览')
        _v5.addRow('预览', self.font_preview_label)
        from flow_studio.ui.ui_widgets import align_form_labels
        align_form_labels(_v5)
        return _v0

    def _build_gallery_group(self) -> QGroupBox:
        from flow_studio.services.output_gallery import parse_exclude_dirs
        from flow_studio.ui.ui_widgets import align_form_labels, form_layout
        _v0 = QGroupBox('产出图库（全局输出目录图片）')
        _v1 = form_layout(_v0, self._settings_label_w)
        self.gallery_exclude_edit = QLineEdit(', '.join(parse_exclude_dirs(self.ctx.config.get('gallery.exclude_dirs', None))))
        self.gallery_exclude_edit.setPlaceholderText('如：废弃, 不合格（任意层级同名目录不显示）')
        self.gallery_exclude_edit.setToolTip('排除目录：逗号分隔，递归任意层级同名目录下的图片不在产出图库显示；改动即时保存')
        self.gallery_exclude_edit.editingFinished.connect(self._save_gallery_excludes)
        _v1.addRow('排除目录', self.gallery_exclude_edit)
        _v2 = QPushButton('打开产出图库…')
        _v2.setToolTip('递归查看全局输出目录全部图片，按日期分类统计')
        _v2.clicked.connect(lambda: self.open_gallery_window())
        _v1.addRow('', _v2)
        align_form_labels(_v1)
        return _v0

    def _save_gallery_excludes(self) -> None:
        from flow_studio.services.output_gallery import parse_exclude_dirs
        _v0 = parse_exclude_dirs(self.gallery_exclude_edit.text())
        self.ctx.config.set('gallery.exclude_dirs', _v0)
        self.gallery_exclude_edit.setText(', '.join(_v0))
        _v1 = getattr(self, '_gallery_window', None)
        if _v1 is not None:
            _v1.refresh()

    def _build_whisperx_group(self) -> QGroupBox:
        from flow_studio.ui.ui_widgets import LabeledComboBox, WrapLabel, align_form_labels, form_layout
        _v1 = QGroupBox('WhisperX 转写（可选依赖，提取 Reel 文案）')
        _v3 = form_layout(_v1, self._settings_label_w)
        self.whisperx_settings_label = WrapLabel('')
        _v3.addRow('已装版本', self.whisperx_settings_label)
        from PySide6.QtCore import Qt as _Qt
        self.whisperx_gpu_label = WrapLabel('GPU 探测中…')
        self.whisperx_gpu_label.setTextInteractionFlags(_Qt.TextInteractionFlag.TextSelectableByMouse)
        self.whisperx_gpu_label.setMinimumWidth(0)
        self.cuda_cmd_copy_btn = QPushButton('复制 CUDA 版安装命令')
        self.cuda_cmd_copy_btn.setToolTip('复制在程序 venv 里安装 CUDA 版 torch 的命令，粘贴到终端执行后重启程序')
        self.cuda_cmd_copy_btn.setVisible(False)
        self.cuda_cmd_copy_btn.clicked.connect(self._copy_cuda_cmd)
        _v4 = QWidget()
        _v5 = QVBoxLayout(_v4)
        _v5.setContentsMargins(0, 0, 0, 0)
        _v5.setSpacing(6)
        _v5.addWidget(self.whisperx_gpu_label)
        self.cuda_cmd_copy_btn.setMaximumWidth(240)
        _v5.addWidget(self.cuda_cmd_copy_btn, alignment=_Qt.AlignmentFlag.AlignLeft)
        _v3.addRow('GPU 状态', _v4)
        cfg = self.ctx.config

        def combo(key, category, options, default):
            _v2 = LabeledComboBox([(_v0, _v1) for _v1, _v0 in options], category=category, tooltip=f'{category}（改动即时保存，与转录窗同源）')
            _v2.set_value(str(cfg.get(key, default) or default))
            _v2.changed.connect(lambda v, k=key: cfg.set(k, v))
            return _v2
        self.transcribe_device_combo = combo('downloader.transcribe_device', '设备', [('auto', '自动（有 CUDA 用 GPU）'), ('cuda', 'CUDA（GPU）'), ('cpu', 'CPU')], 'auto')
        self.transcribe_compute_combo = combo('downloader.transcribe_compute_type', '精度', [('auto', '自动（GPU float16 / CPU int8）'), ('float16', 'float16'), ('int8_float16', 'int8_float16 省显存'), ('int8', 'int8'), ('float32', 'float32')], 'auto')
        self.transcribe_batch_spin = QSpinBox()
        self.transcribe_batch_spin.setRange(0, 64)
        self.transcribe_batch_spin.setValue(int(cfg.get('downloader.transcribe_batch_size', 0) or 0))
        self.transcribe_batch_spin.setToolTip('0=按显存自适应（3060 12G + medium 自动 16，OOM 自动减半重试）')
        self.transcribe_batch_spin.valueChanged.connect(lambda v: cfg.set('downloader.transcribe_batch_size', int(v)))
        _v7 = QHBoxLayout()
        _v7.setSpacing(8)
        _v7.addWidget(self.transcribe_device_combo)
        _v7.addWidget(self.transcribe_compute_combo)
        _v7.addWidget(QLabel('batch（0自动）'))
        _v7.addWidget(self.transcribe_batch_spin)
        _v7.addStretch()
        _v3.addRow('性能', _v7)
        self.transcribe_align_check = QCheckBox('词级时间戳对齐（关=快速模式，srt 段级时间戳）')
        self.transcribe_align_check.setChecked(bool(cfg.get('downloader.transcribe_align', True)))
        self.transcribe_align_check.toggled.connect(lambda v: cfg.set('downloader.transcribe_align', bool(v)))
        self.transcribe_vad_combo = combo('downloader.transcribe_vad', 'VAD', [('silero', 'silero（快）'), ('pyannote', 'pyannote（切分更细）')], 'silero')
        _v0 = QHBoxLayout()
        _v0.setSpacing(8)
        _v0.addWidget(self.transcribe_align_check)
        _v0.addWidget(self.transcribe_vad_combo)
        _v0.addStretch()
        _v3.addRow('对齐/VAD', _v0)
        _v6 = QPushButton('一键安装 WhisperX')
        _v6.setToolTip('子进程 pip install 锁定版本，进度看采集页日志，失败可重试，装完自动检测')
        _v6.clicked.connect(lambda: (self.tabs.setCurrentWidget(self.download_panel), self.download_panel.install_whisperx_ui()))
        _v8 = QPushButton('检查更新')
        _v8.clicked.connect(lambda: self.download_panel._check_whisperx_update())
        _v2 = QHBoxLayout()
        _v2.addStretch()
        _v2.addWidget(_v8)
        _v2.addWidget(_v6)
        _v3.addRow('', _v2)
        align_form_labels(_v3)
        self.refresh_whisperx_group()
        return _v1

    def refresh_whisperx_group(self, refresh: bool=False) -> None:
        from flow_studio.services.transcriber import PINNED_VERSION, whisperx_status
        if 'whisperx_settings_label' not in self.__dict__:
            return
        _v3 = whisperx_status(refresh=refresh)
        _v4 = _v3['version']
        if _v3['installed'] and _v4 and (not _v3.get('version_ok', True)):
            self.whisperx_settings_label.setText(f'{_v4}，与锁定 {PINNED_VERSION} 不符，点重装拉回组合')
        elif _v3['installed']:
            self.whisperx_settings_label.setText(f"{_v4 or '已安装'}（锁定 {PINNED_VERSION}）")
        else:
            self.whisperx_settings_label.setText(f'未安装（锁定 {PINNED_VERSION}，防依赖冲突）')
        _v0 = self.ctx.config
        for _v5, _v2, _v1 in ((self.transcribe_device_combo, 'downloader.transcribe_device', 'auto'), (self.transcribe_compute_combo, 'downloader.transcribe_compute_type', 'auto'), (self.transcribe_vad_combo, 'downloader.transcribe_vad', 'silero')):
            _v5.set_value(str(_v0.get(_v2, _v1) or _v1))
        self.transcribe_batch_spin.setValue(int(_v0.get('downloader.transcribe_batch_size', 0) or 0))
        self.transcribe_align_check.setChecked(bool(_v0.get('downloader.transcribe_align', True)))
        self._probe_gpu_async(refresh=refresh)

    def _probe_gpu_async(self, refresh: bool=False) -> None:
        if getattr(self, '_probing_whisperx_gpu', False):
            return
        self._probing_whisperx_gpu = True
        import threading
        from PySide6.QtCore import QObject, Signal

        class _ProbeSignals(QObject):
            done = Signal(str)
        signals = _ProbeSignals(self)
        self._gpu_probe_signals = signals
        signals.done.connect(self._set_gpu_status_text)

        def run():
            from flow_studio.services.transcriber import probe_gpu
            try:
                _v1 = probe_gpu(refresh=refresh).get('status_text', '')
            except Exception as _v0:
                _v1 = f'GPU 探测失败：{_v0}'
            finally:
                self._probing_whisperx_gpu = False
            from flow_studio.ui.ui_widgets import safe_emit
            safe_emit(signals.done, _v1)
        threading.Thread(target=run, daemon=True, name='whisperx-gpu-probe').start()
    _refresh_whisperx_status = refresh_whisperx_group

    def _set_gpu_status_text(self, text: str) -> None:
        self._probing_whisperx_gpu = False
        self.whisperx_gpu_label.setText(text)
        from flow_studio.services.transcriber import CUDA_TORCH_CMD
        self.cuda_cmd_copy_btn.setVisible(CUDA_TORCH_CMD.split()[0] in text or 'CPU 版' in text)

    def _copy_cuda_cmd(self) -> None:
        from flow_studio.services.transcriber import CUDA_TORCH_CMD
        from flow_studio.ui.ui_widgets import copy_text
        copy_text(CUDA_TORCH_CMD)
        self.cuda_cmd_copy_btn.setText('已复制 ✓')
        from PySide6.QtCore import QTimer
        QTimer.singleShot(2000, self, lambda: self.cuda_cmd_copy_btn.setText('复制 CUDA 版安装命令'))

    @staticmethod
    def _button_row_widget(buttons) -> QWidget:
        from flow_studio.ui.ui_widgets import button_row
        _v0 = QWidget()
        _v0.setLayout(button_row(buttons))
        return _v0
    _EXTRA_DEFAULTS = {'ui.font_family': '', 'ui.font_size': 10, 'ui.show_advanced_settings': False, 'gallery.exclude_dirs': ['废弃', '不合格'], 'gallery.always_on_top': False, 'downloader.transcribe_device': 'auto', 'downloader.transcribe_compute_type': 'auto', 'downloader.transcribe_batch_size': 0, 'downloader.transcribe_align': True, 'downloader.transcribe_vad': 'silero'}

    def _restore_settings_defaults(self) -> None:
        from flow_studio.ui.ui_interaction import confirm_danger
        if not confirm_danger(self, '恢复默认设置', '设置页全部选项将恢复出厂默认（主题/冷却/代理等），账号与任务数据不受影响。', confirm_text='确认恢复'):
            return
        import tomlkit
        from flow_studio.common.config_manager import DEFAULT_CONFIG
        defaults = tomlkit.parse(DEFAULT_CONFIG).unwrap()

        def default_of(key):
            _v0 = defaults
            for _v1 in key.split('.'):
                if not isinstance(_v0, dict) or _v1 not in _v0:
                    return self._EXTRA_DEFAULTS.get(key)
                _v0 = _v0[_v1]
            return _v0
        _v9 = [_v8 for _v1, _v6 in SETTINGS_SCHEMA for _v2, _v8, _v3, _v0 in _v6]
        _v9 += [_v7 for _v7 in self._EXTRA_DEFAULTS if _v7 not in _v9]
        _v13 = {}
        for _v8 in _v9:
            _v12 = default_of(_v8)
            if _v12 is None or isinstance(_v12, dict):
                continue
            _v13[_v8] = _v12
        _v11 = getattr(self.ctx.config, 'set_many', None)
        if callable(_v11):
            _v10 = _v11(_v13)
        else:
            for _v8, _v12 in _v13.items():
                self.ctx.config.set(_v8, _v12)
            _v10 = len(_v13)
        _v4 = ''
        if not _v13.get('general.autostart', False):
            from flow_studio.ui.ui_interaction import set_autostart
            if not set_autostart(False):
                _v4 = '（开机自启清理失败，见系统权限）'
        _v5 = getattr(self.ctx, 'extension_bridge', None)
        if _v5 is not None and 'extension.enabled' in _v13:
            _v5.enabled = bool(_v13['extension.enabled'])
        self._refill_settings_widgets(_v13)
        self.statusBar().showMessage(f'已恢复 {_v10} 项默认设置{_v4}', 5000)

    def _current_settings_values(self) -> dict:
        _v2 = self.ctx.config
        _v11: dict = {}
        for _v0, _v6 in SETTINGS_SCHEMA:
            for _v8, _v7, _v1, _v3 in _v6:
                if _v8 == 'switch':
                    _v4 = bool(self._default_value(_v7, False))
                elif _v8 == 'number':
                    _v4 = int(self._default_value(_v7, _v3[0]))
                elif _v8 == 'select':
                    _v5 = _v3[0]
                    _v9 = _v5 if isinstance(_v5, str) else _v5[0]
                    _v4 = str(self._default_value(_v7, _v9))
                else:
                    _v4 = str(self._default_value(_v7, ''))
                _v10 = _v2.get(_v7, _v4)
                _v11[_v7] = _v4 if _v10 is None else _v10
        for _v7, _v4 in self._EXTRA_DEFAULTS.items():
            _v10 = _v2.get(_v7, _v4)
            _v11[_v7] = _v4 if _v10 is None else _v10
        return _v11

    def _refill_settings_widgets(self, values: dict | None=None) -> None:
        from PySide6.QtWidgets import QCheckBox, QLineEdit, QSpinBox
        if values is None:
            values = self._current_settings_values()
        for _v11, _v16 in self.__dict__.get('_setting_widgets', {}).items():
            if _v11 not in values:
                continue
            _v15 = values[_v11]
            _v16.blockSignals(True)
            try:
                if isinstance(_v16, QCheckBox):
                    _v16.setChecked(bool(_v15))
                elif isinstance(_v16, QSpinBox):
                    _v16.setValue(int(_v15))
                elif hasattr(_v16, 'set_value'):
                    _v16.set_value(str(_v15))
                elif hasattr(_v16, 'findData'):
                    _v10 = _v16.findData(_v15)
                    if _v10 >= 0:
                        _v16.setCurrentIndex(_v10)
                elif isinstance(_v16, QLineEdit):
                    _v16.setText(str(_v15))
                else:
                    _v4 = getattr(_v16, '_path_edit', None) or getattr(_v16, '_proxy_edit', None)
                    if _v4 is not None:
                        _v4.setText(str(_v15))
            finally:
                _v16.blockSignals(False)
        if 'gallery_exclude_edit' in self.__dict__:
            from flow_studio.services.output_gallery import parse_exclude_dirs
            self.gallery_exclude_edit.setText(', '.join(parse_exclude_dirs(values.get('gallery.exclude_dirs'))))
        _v13 = str(values.get('ui.font_family', '') or '')
        _v2 = '' if _v13 == DEFAULT_FONT_LABEL else _v13
        if 'font_family_combo' in self.__dict__:
            self.font_family_combo.blockSignals(True)
            if not _v2:
                self.font_family_combo.setCurrentIndex(0)
            else:
                _v10 = self.font_family_combo.findText(_v2)
                if _v10 >= 0:
                    self.font_family_combo.setCurrentIndex(_v10)
                else:
                    self.font_family_combo.setCurrentText(_v2)
            self.font_family_combo.blockSignals(False)
        _v5 = int(values.get('ui.font_size', 10) or 10)
        if 'font_size_slider' in self.__dict__:
            self.font_size_slider.blockSignals(True)
            try:
                self.font_size_slider.setValue(_v5)
            finally:
                self.font_size_slider.blockSignals(False)
        if 'general.theme' in values:
            self.apply_theme(values['general.theme'])
        self.font_family = _v2
        self.apply_font(family=_v2, points=_v5)
        if hasattr(self, 'edge_hide'):
            self.edge_hide.set_enabled(bool(values.get('general.main_edge_hide', True)))
            self.edge_hide.set_reduce_motion(bool(values.get('ui.reduce_motion', False)))
        set_always_on_top(self, bool(values.get('general.main_always_on_top', False)))
        for _v1, _v11 in (('_top_action', 'general.main_always_on_top'), ('_edge_action', 'general.main_edge_hide')):
            _v0 = getattr(self, _v1, None)
            if _v0 is not None and _v11 in values:
                _v0.setChecked(bool(values[_v11]))
        _v12 = getattr(self.ctx, 'mini_window', None)
        if _v12 is not None:
            if hasattr(_v12, 'edge_hide'):
                _v12.edge_hide.set_enabled(bool(values.get('general.mini_edge_hide', True)))
            set_always_on_top(_v12, bool(values.get('general.mini_always_on_top', False)))
        if 'logging.level' in values:
            from flow_studio.common import app_logging
            app_logging.set_level(str(values['logging.level']))
        _v9 = getattr(self, '_gallery_window', None)
        if _v9 is not None and hasattr(_v9, 'set_pinned'):
            _v9.set_pinned(bool(values.get('gallery.always_on_top', False)))
        if 'general.frame_always_on_top' in values:
            _v7 = bool(values['general.frame_always_on_top'])
            _v8 = getattr(self, '_frame_extract_window', None)
            if _v8 is not None:
                _v8.apply_always_on_top(_v7)
            _v6 = getattr(self, '_frame_top_action', None)
            if _v6 is not None:
                _v6.setChecked(_v7)
        if 'ui.show_advanced_settings' in values:
            self.set_advanced_settings_visible(bool(values['ui.show_advanced_settings']), save=False)
        if hasattr(self, 'refresh_whisperx_group'):
            self.refresh_whisperx_group()
        _v3 = getattr(self, 'download_panel', None)
        if _v3 is not None and hasattr(_v3, 'sync_from_config'):
            _v3.sync_from_config()
        _v14 = getattr(self.ctx, 'sync_pool_cooldown_config', None)
        if callable(_v14):
            _v14()

    def _test_proxy(self) -> None:
        from flow_studio.common.proxy_util import ProxyError, ProxyResolver, mask_proxy
        _v1 = ProxyResolver(self.ctx.config.get)
        try:
            url = _v1.for_account('test')
        except ProxyError as _v0:
            QMessageBox.warning(self, '代理', str(_v0))
            return
        if not url:
            QMessageBox.information(self, '代理', '当前无代理（直连）')
            return
        proxy_sig = self._proxy_result

        def run():
            from flow_studio.common.proxy_util import test_proxy
            _v0, _v1 = test_proxy(url)
            safe_emit(proxy_sig, _v0, _v1, mask_proxy(url))
        import threading
        threading.Thread(target=run, daemon=True).start()

    def _set_setting_live(self, key, value) -> None:
        self.ctx.config.set(key, value)
        if key.startswith('platforms.') and (key.endswith('.daily_limit') or key.endswith('.plan')):
            _v1 = key.split('.')
            if len(_v1) == 3:
                from flow_studio.core.account_pool import sync_platform_daily_limit_from_config
                _v4 = sync_platform_daily_limit_from_config(getattr(self.ctx, 'pool', None), self.ctx.config.get, _v1[1])
                if _v4:
                    _v0 = getattr(self.ctx, 'engine', None)
                    if _v0 is not None:
                        _v0.kick()
                    self.statusBar().showMessage(f'已热同步 {_v1[1]} 账号额度（{len(_v4)} 个账号）', 4000)
        if key in ('pool.default_cooldown_seconds', 'pool.default_cooldown_minutes', 'pool.fail_cooldown_minutes', 'pool.rate_limit_base_minutes', 'pool.rate_limit_max_minutes'):
            _v3 = getattr(self.ctx, 'sync_pool_cooldown_config', None)
            if callable(_v3):
                _v3()
        if key.startswith('scheduler.') or key.endswith('.workers') or key == 'pool.max_active_per_ip':
            _v0 = getattr(self.ctx, 'engine', None)
            if _v0 is not None:
                _v0.kick()
                _v2 = _v0.concurrency_snapshot()
                self.statusBar().showMessage(f"调度已生效：运行中 {_v2['inflight']}/有效上限 {_v2['global_cap']}（最大线程 {_v2['max_threads']} · 同IP {_v2['max_active_per_ip']}）· 排队 {len(_v2['queue'])}", 5000)

    def _setting_switch_widget(self, key) -> QWidget:
        cfg = self.ctx.config
        _v2 = QCheckBox()
        _v0 = bool(self._default_value(key, False))
        _v1 = cfg.get(key, _v0)
        if key == 'general.frame_always_on_top' and cfg.get(key, None) is None:
            _v1 = cfg.get('general.mini_always_on_top', _v0)
        _v2.setChecked(bool(_v1))
        if key == 'extension.enabled':

            def _extension(v, k=key):
                cfg.set(k, bool(v))
                _v0 = getattr(self.ctx, 'extension_bridge', None)
                if _v0 is not None:
                    _v0.enabled = bool(v)
            _v2.toggled.connect(_extension)
        elif key == 'general.autostart':

            def _autostart(v, k=key):
                from flow_studio.ui.ui_interaction import set_autostart
                _v0 = set_autostart(bool(v))
                cfg.set(k, bool(v) and _v0)
                if not _v0:
                    self.statusBar().showMessage('开机自启设置失败（系统权限）', 4000)
            _v2.toggled.connect(_autostart)
        elif key == 'ui.reduce_motion':

            def _motion(v, k=key):
                cfg.set(k, bool(v))
                self.edge_hide.set_reduce_motion(bool(v))
                _v0 = getattr(self.ctx, 'mini_window', None)
                if _v0 is not None:
                    _v0.edge_hide.set_reduce_motion(bool(v))
            _v2.toggled.connect(_motion)
        elif key in ('general.main_edge_hide', 'general.main_always_on_top', 'general.mini_edge_hide', 'general.mini_always_on_top', 'general.frame_always_on_top'):

            def _live(v, k=key):
                cfg.set(k, bool(v))
                _v2 = getattr(self.ctx, 'mini_window', None)
                if k == 'general.main_edge_hide':
                    self.edge_hide.set_enabled(bool(v))
                    _v0 = getattr(self, '_edge_action', None)
                    if _v0 is not None:
                        _v0.setChecked(bool(v))
                elif k == 'general.main_always_on_top':
                    set_always_on_top(self, bool(v))
                    _v0 = getattr(self, '_top_action', None)
                    if _v0 is not None:
                        _v0.setChecked(bool(v))
                elif k == 'general.mini_edge_hide':
                    if _v2 is not None:
                        _v2.edge_hide.set_enabled(bool(v))
                elif k == 'general.mini_always_on_top':
                    if _v2 is not None:
                        set_always_on_top(_v2, bool(v))
                else:
                    _v1 = getattr(self, '_frame_extract_window', None)
                    if _v1 is not None:
                        _v1.apply_always_on_top(bool(v))
                    _v0 = getattr(self, '_frame_top_action', None)
                    if _v0 is not None:
                        _v0.setChecked(bool(v))
            _v2.toggled.connect(_live)
        else:
            _v2.toggled.connect(lambda v, k=key: cfg.set(k, bool(v)))
        return _v2

    def _setting_number_widget(self, key, extra) -> QWidget:
        _v0 = self.ctx.config
        _v3 = QSpinBox()
        _v3.setMinimumWidth(120)
        _v3.setRange(*extra)
        _v1 = self._factory_default(key, extra[0])
        _v3.setValue(int(_v0.get(key, _v1)))
        _v3.valueChanged.connect(lambda v, k=key: self._set_setting_live(k, int(v)))
        from flow_studio.ui.ui_widgets import enable_spin_reset
        _v2 = '秒' if key.endswith(('_sec', '_seconds')) else '分钟' if key.endswith('_min') else '个' if 'count' in key or 'workers' in key else ''
        enable_spin_reset(_v3, self._factory_default(key, extra[0]), _v2)
        return _v3

    @classmethod
    def _default_value(cls, key: str, fallback=None):
        _v0 = getattr(SettingsPageMixin, '_factory_defaults_cache', None)
        if _v0 is None:
            import tomlkit
            from flow_studio.common.config_manager import DEFAULT_CONFIG
            _v0 = tomlkit.parse(DEFAULT_CONFIG).unwrap()
            SettingsPageMixin._factory_defaults_cache = _v0
        _v1 = _v0
        for _v2 in str(key).split('.'):
            if not isinstance(_v1, dict) or _v2 not in _v1:
                return cls._EXTRA_DEFAULTS.get(key, fallback)
            _v1 = _v1[_v2]
        return fallback if isinstance(_v1, dict) else _v1

    @staticmethod
    def _factory_default(key, fallback):
        _v0 = SettingsPageMixin._default_value(key, fallback)
        return int(_v0) if isinstance(_v0, (int, float)) and (not isinstance(_v0, bool)) else fallback

    def _setting_select_widget(self, key, extra) -> QWidget:
        cfg = self.ctx.config
        _v5 = [(_v2, _v2) if isinstance(_v2, str) else _v2 for _v2 in extra]
        _v1 = str(self._default_value(key, _v5[0][0]))
        if len(_v5) <= 6 and key != 'general.theme':
            from flow_studio.ui.ui_widgets import LabeledComboBox
            _v6 = LabeledComboBox([(str(_v4), _v7) for _v7, _v4 in _v5])
            _v6.set_value(str(cfg.get(key, _v1)))
            if key == 'logging.level':

                def _seg_level(v, k=key):
                    cfg.set(k, v)
                    from flow_studio.common import app_logging
                    app_logging.set_level(str(v))
                _v6.changed.connect(_seg_level)
            else:
                _v6.changed.connect(lambda v, k=key: self._set_setting_live(k, v))
            return _v6
        w = WideComboBox()
        for _v7, _v4 in _v5:
            w.addItem(_v4, _v7)
        _v0 = str(cfg.get(key, _v1))
        _v3 = w.findData(_v0)
        if _v3 >= 0:
            w.setCurrentIndex(_v3)
        if key == 'logging.level':

            def _set_level():
                cfg.set(key, w.currentData())
                from flow_studio.common import app_logging
                app_logging.set_level(str(w.currentData()))
            w.currentIndexChanged.connect(lambda: _set_level())
        elif key == 'general.theme':
            self._settings_theme_combo = w
            w.currentIndexChanged.connect(lambda: self.apply_theme(w.currentData()))
        else:
            w.currentIndexChanged.connect(lambda: cfg.set(key, w.currentData()))
        return w

    def _setting_path_widget(self, key) -> QWidget:
        cfg = self.ctx.config
        from PySide6.QtWidgets import QFileDialog
        is_browser_exe = key == 'browser.attach_chrome_path'
        _v0 = QWidget()
        _v4 = QHBoxLayout(_v0)
        _v4.setContentsMargins(0, 0, 0, 0)
        _v1 = str(self._default_value(key, '') or '')
        edit = QLineEdit(str(cfg.get(key, _v1) or ''))
        edit.setClearButtonEnabled(True)
        edit.setPlaceholderText('留空 = 自动探测已装 Chrome（macOS 支持拖入或选择 .app）' if is_browser_exe else '留空 = bin/ 目录 → 系统 PATH 自动查找')
        edit.setToolTip('可把可执行程序（或 macOS .app 应用包）直接拖到这里填路径')
        from flow_studio.ui.ui_interaction import apply_path_validation
        apply_path_validation(edit)
        edit.textChanged.connect(lambda _t, e=edit: apply_path_validation(e))

        def _commit_path(raw_text: str, e=edit, k=key) -> None:
            _v0 = str(raw_text or '').strip()
            if is_browser_exe and _v0:
                from flow_studio.core.attach import resolve_browser_executable
                _v0 = resolve_browser_executable(_v0)
                if _v0 != e.text():
                    e.setText(_v0)
            cfg.set(k, _v0)
        edit.editingFinished.connect(lambda e=edit: _commit_path(e.text()))
        _v4.addWidget(edit, stretch=1)
        _v3 = QPushButton(qta.icon('fa5s.folder-open'), '选择')
        _v3.setToolTip('从文件管理器选择可执行程序（macOS 可直接选 .app）')

        def _pick(_checked=False):
            import sys as _sys
            if is_browser_exe and _sys.platform == 'darwin':
                _v0 = QFileDialog.getExistingDirectory(self, '选择浏览器 .app 应用包（如 /Applications/Google Chrome.app）', '/Applications')
                if not _v0:
                    _v0, _ = QFileDialog.getOpenFileName(self, '选择浏览器可执行文件', '/Applications')
            else:
                _v0, _ = QFileDialog.getOpenFileName(self, '选择可执行文件')
            if _v0:
                _commit_path(_v0)
                if edit.text() != cfg.get(key, ''):
                    edit.setText(str(cfg.get(key, '')))
        _v3.clicked.connect(_pick)
        _v4.addWidget(_v3)

        def _dropped(paths, _text, _event):
            _commit_path(paths[0])
            if edit.text() != cfg.get(key, ''):
                edit.setText(str(cfg.get(key, '')))
        _v2 = {'file', 'dir'} if is_browser_exe else {'file'}
        enable_drop(edit, _v2, _dropped, hint='松开填入路径', on_reject=lambda msg: QMessageBox.warning(self, '拖拽', msg))
        _v0._path_edit = edit
        return _v0

    def _setting_dir_widget(self, key) -> QWidget:
        cfg = self.ctx.config
        from PySide6.QtWidgets import QFileDialog
        _v0 = QWidget()
        _v4 = QHBoxLayout(_v0)
        _v4.setContentsMargins(0, 0, 0, 0)
        _v1 = str(self._default_value(key, '') or '')
        _v2 = QLineEdit(str(cfg.get(key, _v1) or ''))
        _v2.setClearButtonEnabled(True)
        _v2.setPlaceholderText('留空 = 自动探测本机默认目录（可填自定义 User Data 或配置档目录）')
        _v2.setToolTip('可把文件夹直接拖到这里填路径')
        from flow_studio.ui.ui_interaction import apply_path_validation
        apply_path_validation(_v2)
        _v2.textChanged.connect(lambda _t, e=_v2: apply_path_validation(e))
        _v2.editingFinished.connect(lambda k=key, e=_v2: cfg.set(k, e.text().strip()))
        _v4.addWidget(_v2, stretch=1)
        _v3 = QPushButton(qta.icon('fa5s.folder-open'), '选择目录')
        _v3.setToolTip('从文件管理器选择自定义目录')

        def _pick_dir(_checked=False, e=_v2, k=key):
            _v0 = QFileDialog.getExistingDirectory(self, '选择目录', e.text().strip() or '')
            if _v0:
                e.setText(_v0)
                cfg.set(k, _v0)
        _v3.clicked.connect(_pick_dir)
        _v4.addWidget(_v3)

        def _dropped_dir(paths, _text, _event, e=_v2, k=key):
            e.setText(paths[0])
            cfg.set(k, paths[0])
        enable_drop(_v2, {'dir'}, _dropped_dir, hint='松开填入目录', on_reject=lambda msg: QMessageBox.warning(self, '拖拽', msg))
        _v0._path_edit = _v2
        return _v0

    def _setting_text_widget(self, key) -> QWidget:
        cfg = self.ctx.config
        _v1 = str(self._default_value(key, '') or '')
        _v4 = QLineEdit(str(cfg.get(key, _v1)))
        _v4.editingFinished.connect(lambda k=key, e=_v4: cfg.set(k, e.text().strip()))
        if key == 'proxy.url':
            _v0 = QWidget()
            _v3 = QHBoxLayout(_v0)
            _v3.setContentsMargins(0, 0, 0, 0)
            _v3.addWidget(_v4, stretch=1)
            _v2 = QPushButton(qta.icon('fa5s.paste'), '粘贴解析')
            _v2.setToolTip('从剪贴板粘贴代理并自动解析（host:port / host:port:账号:密码 / 完整 URL）')

            def _paste_proxy(_checked=False, e=_v4):
                from flow_studio.ui.ui_interaction import clipboard_text, parse_proxy_clipboard, show_error
                try:
                    _v1 = parse_proxy_clipboard(clipboard_text())
                except ValueError as _v0:
                    show_error(self, '代理粘贴解析失败', str(_v0), '复制代理地址后重试，或手动填写')
                    return
                e.setText(_v1)
                cfg.set('proxy.url', _v1)
                self.statusBar().showMessage('代理已粘贴解析并保存', 3000)
            _v2.clicked.connect(_paste_proxy)
            _v3.addWidget(_v2)
            _v0._proxy_edit = _v4
            return _v0
        return _v4

    def _setting_widget(self, kind, key, extra) -> QWidget:
        if kind == 'switch':
            _v0 = self._setting_switch_widget(key)
        elif kind == 'number':
            _v0 = self._setting_number_widget(key, extra)
        elif kind == 'select':
            _v0 = self._setting_select_widget(key, extra)
        elif kind == 'path':
            _v0 = self._setting_path_widget(key)
        elif kind == 'dir':
            _v0 = self._setting_dir_widget(key)
        else:
            _v0 = self._setting_text_widget(key)
        if not hasattr(self, '_setting_widgets'):
            self._setting_widgets = {}
        self._setting_widgets[key] = _v0
        return _v0
