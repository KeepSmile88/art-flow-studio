#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import json
import qtawesome as qta
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QFileDialog, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QVBoxLayout, QWidget
from flow_studio.common import output_naming
from flow_studio.platforms import registered_platforms
from flow_studio.ui.ui_drop import enable_drop
from flow_studio.ui.ui_widgets import FlowLayout, PasswordLineEdit, WideComboBox, token_field_row

def _wrap_label(text: str) -> QLabel:
    _v0 = QLabel(text)
    _v0.setWordWrap(True)
    _v0.setMinimumWidth(0)
    _v0.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    return _v0

def _flow_container(buttons: list[QPushButton]) -> QWidget:
    _v2 = QWidget()
    _v2.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    _v1 = FlowLayout(_v2, margin=0, h_spacing=6, v_spacing=6)
    for _v0 in buttons:
        _v1.addWidget(_v0)
    return _v2

def _elastic_combo(combo: QComboBox, min_chars: int=8) -> QComboBox:
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(min_chars)
    combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return combo

class OutputPanel(QWidget):

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self._init_ui(ctx)

    def _init_ui(self, ctx):
        from flow_studio.ui.ui_widgets import page_layout
        _v3 = page_layout(self)
        _v5 = bool(self.ctx.config.get('ui.show_advanced_settings', False))
        _v6 = QHBoxLayout()
        _v6.setContentsMargins(0, 0, 0, 0)
        _v6.setSpacing(12)
        _v6.addWidget(_wrap_label('输出与接口：所有项均自带默认设置（自动保存到软件目录、一键直连 AI 大脑），日常使用无需修改。'), stretch=1)
        self.show_advanced_output_check = QCheckBox('显示高级设置')
        self.show_advanced_output_check.setToolTip('展开/收起各平台独立目录覆盖、暂存核查、下载后脚本命令与本地 HTTP API 等专业接口选项')
        self.show_advanced_output_check.setChecked(_v5)
        self.show_advanced_output_check.toggled.connect(lambda v: self.set_advanced_output_visible(bool(v)))
        _v6.addWidget(self.show_advanced_output_check)
        _v3.addLayout(_v6)
        _v4 = QScrollArea()
        _v4.setWidgetResizable(True)
        _v4.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        _v1 = QWidget()
        _v2 = QVBoxLayout(_v1)
        _v2.setContentsMargins(0, 0, 4, 0)
        _v2.setSpacing(8)
        _v2.addWidget(self._build_dir_group(_v5))
        _v2.addWidget(self._build_naming_group())
        _v2.addWidget(self._build_mcp_group())
        _v2.addWidget(self._build_skill_group())
        _v2.addWidget(self._build_config_port_group())
        self.advanced_output_container = QWidget()
        _v0 = QVBoxLayout(self.advanced_output_container)
        _v0.setContentsMargins(0, 0, 0, 0)
        _v0.setSpacing(8)
        _v0.addWidget(_wrap_label('⚙️ 高级输出与开发者接口设置（均已自带安全默认配置，日常无需改动）：'))
        _v0.addWidget(self._build_check_group())
        _v0.addWidget(self._build_command_group())
        _v0.addWidget(self._build_api_group())
        self.advanced_output_container.setVisible(_v5)
        _v2.addWidget(self.advanced_output_container)
        _v2.addStretch()
        _v4.setWidget(_v1)
        _v3.addWidget(_v4, stretch=1)
        self._refresh_preview()

    def set_advanced_output_visible(self, visible: bool, *, save: bool=True) -> None:
        _v1 = bool(visible)
        if hasattr(self, 'advanced_output_container'):
            self.advanced_output_container.setVisible(_v1)
        if hasattr(self, 'advanced_dir_rows_widget'):
            self.advanced_dir_rows_widget.setVisible(_v1)
        if hasattr(self, 'show_advanced_output_check'):
            _v0 = self.show_advanced_output_check
            if _v0.isChecked() != _v1:
                _v0.blockSignals(True)
                _v0.setChecked(_v1)
                _v0.blockSignals(False)
        if save:
            self.ctx.config.set('ui.show_advanced_settings', _v1)
            _v2 = self.window()
            if _v2 is not None and _v2 is not self and hasattr(_v2, 'set_advanced_settings_visible'):
                _v2.set_advanced_settings_visible(_v1, save=False)

    def _dir_row(self, config_key: str, placeholder: str) -> QHBoxLayout:
        _v2 = QHBoxLayout()
        _v1 = QLineEdit(str(self.ctx.config.get(config_key, '') or ''))
        _v1.setPlaceholderText(placeholder)
        _v1.setClearButtonEnabled(True)
        _v1.setToolTip('可把文件夹直接拖到这里填路径（拖文件则填其所在目录）')
        _v1.editingFinished.connect(lambda k=config_key, e=_v1: self.ctx.config.set(k, e.text()))

        def _dropped(paths, _text, _event, e=_v1, k=config_key):
            from pathlib import Path
            _v0 = Path(paths[0])
            _v1 = str(_v0 if _v0.is_dir() else _v0.parent)
            e.setText(_v1)
            self.ctx.config.set(k, _v1)
        enable_drop(_v1, {'dir', 'file'}, _dropped, hint='松开填入目录', on_reject=lambda msg: QMessageBox.warning(self, '拖拽', msg))
        _v2.addWidget(_v1, stretch=1)
        _v0 = QPushButton(qta.icon('fa5s.folder-open'), '选择')
        _v0.clicked.connect(lambda _checked=False, e=_v1, k=config_key: self._pick_dir(e, k))
        _v2.addWidget(_v0)
        return _v2

    def _pick_dir(self, edit: QLineEdit, config_key: str) -> None:
        _v0 = QFileDialog.getExistingDirectory(self, '选择输出目录')
        if _v0:
            edit.setText(_v0)
            self.ctx.config.set(config_key, _v0)

    def _build_dir_group(self, show_adv: bool=False) -> QGroupBox:
        _v1 = QGroupBox('输出目录（不存在自动递归创建；批次级 > 平台级 > 全局）')
        from flow_studio.ui.ui_widgets import form_layout
        _v2 = form_layout(_v1)
        _v2.addRow('全局输出目录', self._dir_row('general.output_dir', '留空 = 数据目录/output（默认已配好）'))
        self.date_layer_check = QCheckBox('按日期分层（YYYY-MM-DD/01_raw…）')
        self.date_layer_check.setChecked(bool(self.ctx.config.get('output.date_layer', True)))
        self.date_layer_check.toggled.connect(lambda v: self.ctx.config.set('output.date_layer', bool(v)))
        _v2.addRow('日期分层', self.date_layer_check)
        self.advanced_dir_rows_widget = QWidget()
        _v0 = form_layout(self.advanced_dir_rows_widget)
        _v0.setContentsMargins(0, 4, 0, 0)
        for _v3 in registered_platforms():
            _v0.addRow(f'{_v3.name} 平台目录', self._dir_row(f'platforms.{_v3.id}.output_dir', '留空 = 用全局输出目录'))
        self.local_upscale_check = QCheckBox('平台不提供目标分辨率时本地 Lanczos 放大兜底（非平台原生）')
        self.local_upscale_check.setChecked(bool(self.ctx.config.get('output.local_upscale_fallback', False)))
        self.local_upscale_check.toggled.connect(lambda v: self.ctx.config.set('output.local_upscale_fallback', bool(v)))
        _v0.addRow('分辨率兜底', self.local_upscale_check)
        self.advanced_dir_rows_widget.setVisible(bool(show_adv))
        _v2.addRow(self.advanced_dir_rows_widget)
        return _v1

    def _schemes(self) -> dict:
        _v2 = dict(output_naming.NAMING_PRESETS)
        _v0 = self.ctx.config.get('output.naming_schemes', {}) or {}
        if isinstance(_v0, dict):
            _v2.update({str(_v1): str(_v3) for _v1, _v3 in _v0.items()})
        return _v2

    def _build_naming_group(self) -> QGroupBox:
        _v0 = QGroupBox('命名规则（模板填空 + 实时预览；重名自动加序号）')
        from flow_studio.ui.ui_widgets import form_layout
        _v2 = form_layout(_v0)
        self.scheme_combo = _elastic_combo(WideComboBox(), min_chars=10)
        self.scheme_combo.addItem('（历史默认名）', '')
        for _v5 in self._schemes():
            self.scheme_combo.addItem(_v5, _v5)
        _v1 = str(self.ctx.config.get('output.naming_scheme', '') or '')
        _v3 = self.scheme_combo.findData(_v1)
        if _v3 >= 0:
            self.scheme_combo.setCurrentIndex(_v3)
        self.scheme_combo.currentIndexChanged.connect(self._on_scheme_changed)
        _v2.addRow('命名方案', self.scheme_combo)
        self.template_edit = QLineEdit(str(self.ctx.config.get('output.naming_template', '') or ''))
        self.template_edit.setToolTip('命名模板示例：{batch}/{date}_{seq:04d}{ext} → 西非祷告/2026-12-12_0007.png；可含 / 建子目录；也可把命名方案 JSON（{"方案名": "模板"}）拖到这里导入')
        enable_drop(self.template_edit, {'file'}, lambda paths, _t, _e: self.import_scheme_files(paths), extensions={'.json'}, hint='松开导入命名方案', on_reject=lambda msg: QMessageBox.warning(self, '拖拽', msg))
        self.template_edit.setPlaceholderText('自定义模板（优先于方案），如 {batch}/{date}_{seq:04d}{ext}')
        self.template_edit.textChanged.connect(self._refresh_preview)
        self.template_edit.editingFinished.connect(self._save_template)
        _v2.addRow('自定义模板', self.template_edit)
        _v2.addRow('可用变量', _wrap_label('{task_id} {batch} {product} {segment} {copy} {platform} {model} {date} {time} {seq} {prompt_head} {resolution} {ext}（可含 / 子目录）'))
        self.preview_label = _wrap_label('')
        _v2.addRow('预览', self.preview_label)
        _v7 = QPushButton(qta.icon('fa5s.save'), '把当前模板存为命名方案')
        _v7.clicked.connect(self._save_scheme)
        _v4 = QPushButton(qta.icon('fa5s.file-import'), '导入命名方案 JSON')
        _v4.setToolTip('导入 {"方案名": "模板"} 格式 JSON（也可把文件拖到模板框）')
        _v4.clicked.connect(self._pick_scheme_file)
        _v6 = QPushButton(qta.icon('fa5s.paste'), '粘贴导入')
        _v6.setToolTip('从剪贴板粘贴命名模板，或 {方案名: 模板} JSON 导入方案')
        _v6.clicked.connect(self.paste_template)
        _v2.addRow('', _flow_container([_v7, _v4, _v6]))
        return _v0

    def paste_template(self) -> bool:
        from flow_studio.ui.ui_interaction import clipboard_text
        _v2 = clipboard_text().strip()
        if not _v2:
            QMessageBox.information(self, '粘贴导入', '剪贴板为空')
            return False
        if _v2.startswith('{"') or _v2.startswith('{\n'):
            try:
                _v0 = json.loads(_v2)
            except json.JSONDecodeError as _v1:
                QMessageBox.warning(self, '粘贴导入', f'JSON 解析失败：{_v1}')
                return False
            if isinstance(_v0, dict) and _v0:
                return self.import_schemes(_v0)
            QMessageBox.warning(self, '粘贴导入', 'JSON 需为 {方案名: 模板} 格式')
            return False
        self.template_edit.setText(_v2)
        self._save_template()
        return True

    def _effective_template(self) -> str:
        _v1 = self.template_edit.text().strip()
        if _v1:
            return _v1
        _v0 = self.scheme_combo.currentData()
        if _v0:
            return self._schemes().get(_v0, '')
        return output_naming.LEGACY_TEMPLATES['image']

    def _refresh_preview(self) -> None:
        _v1 = self._effective_template()
        _v0 = output_naming.validate_template(_v1)
        if _v0:
            self.preview_label.setText('⚠ ' + '；'.join(_v0))
        else:
            self.preview_label.setText(output_naming.preview_name(_v1))

    def _on_scheme_changed(self) -> None:
        self.ctx.config.set('output.naming_scheme', self.scheme_combo.currentData() or '')
        self._refresh_preview()

    def _save_template(self) -> None:
        _v1 = self.template_edit.text().strip()
        _v0 = output_naming.validate_template(_v1) if _v1 else []
        if _v0:
            QMessageBox.warning(self, '命名模板', '；'.join(_v0))
            return
        self.ctx.config.set('output.naming_template', _v1)
        self._refresh_preview()

    def _save_scheme(self) -> None:
        _v4 = self.template_edit.text().strip() or self._effective_template()
        _v2, _v3 = QInputDialog.getText(self, '保存命名方案', '方案名')
        if not _v3 or not _v2.strip():
            return
        _v0 = dict(self.ctx.config.get('output.naming_schemes', {}) or {})
        _v0[_v2.strip()] = _v4
        self.ctx.config.set('output.naming_schemes', _v0)
        _v1 = getattr(self.ctx, 'db', None)
        if _v1 is not None:
            _v1.set_naming_scheme(_v2.strip(), _v4)
        if self.scheme_combo.findData(_v2.strip()) < 0:
            self.scheme_combo.addItem(_v2.strip(), _v2.strip())
        self.scheme_combo.setCurrentIndex(self.scheme_combo.findData(_v2.strip()))

    def _pick_scheme_file(self) -> None:
        _v0, _ = QFileDialog.getOpenFileName(self, '选择命名方案 JSON', '', 'JSON (*.json)')
        if _v0:
            self.import_scheme_files([_v0])

    def import_schemes(self, schemes: dict) -> bool:
        import tempfile
        from pathlib import Path as _P
        with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as _v0:
            json.dump(schemes, _v0, ensure_ascii=False)
            _v1 = _v0.name
        try:
            return self.import_scheme_files([_v1]) > 0
        finally:
            _P(_v1).unlink(missing_ok=True)

    def import_scheme_files(self, paths: list[str]) -> int:
        import json
        from pathlib import Path
        _v4 = 0
        _v0 = dict(self.ctx.config.get('output.naming_schemes', {}) or {})
        for _v6 in paths:
            try:
                _v1 = json.loads(Path(_v6).read_text(encoding='utf-8'))
            except (OSError, json.JSONDecodeError) as _v3:
                QMessageBox.warning(self, '导入命名方案', f'{Path(_v6).name} 读取失败：{_v3}')
                continue
            _v8 = _v1.get('schemes', _v1) if isinstance(_v1, dict) else None
            if not isinstance(_v8, dict) or not _v8:
                QMessageBox.warning(self, '导入命名方案', f'{Path(_v6).name} 格式不对，应为 {{"方案名": "模板"}}')
                continue
            for _v5, _v9 in _v8.items():
                _v5, _v9 = (str(_v5).strip(), str(_v9).strip())
                _v7 = output_naming.validate_template(_v9)
                if not _v5 or _v7:
                    QMessageBox.warning(self, '导入命名方案', f"方案「{_v5 or '(空名)'}」跳过：" + ('；'.join(_v7) or '名称为空'))
                    continue
                _v0[_v5] = _v9
                _v2 = getattr(self.ctx, 'db', None)
                if _v2 is not None:
                    _v2.set_naming_scheme(_v5, _v9)
                if self.scheme_combo.findData(_v5) < 0:
                    self.scheme_combo.addItem(_v5, _v5)
                _v4 += 1
        if _v4:
            self.ctx.config.set('output.naming_schemes', _v0)
            QMessageBox.information(self, '导入命名方案', f'已导入 {_v4} 个命名方案')
        return _v4

    def _build_check_group(self) -> QGroupBox:
        _v0 = QGroupBox('产物完整性核查（已归位/待归位/缺失/大小异常）')
        from flow_studio.ui.ui_widgets import form_layout
        _v2 = form_layout(_v0)
        _v2.addRow('下载暂存目录', self._dir_row('output.staging_dir', '留空 = 不查暂存（如浏览器默认下载目录）'))
        _v3 = QLabel('按台账预期产物路径核查磁盘：预期缺失但暂存目录有同名文件标「待归位」，可一键移动归位（冲突不覆盖）；只查配置的输出/暂存目录，不扫系统目录。')
        _v3.setWordWrap(True)
        _v2.addRow('', _v3)
        self.check_btn = QPushButton(qta.icon('fa5s.clipboard-check'), '核查全部批次产物')
        self.check_btn.setToolTip('打开核查报告：分批次完成度、问题清单、一键归位、导出 CSV')
        self.check_btn.clicked.connect(self.open_output_check)
        _v1 = QHBoxLayout()
        _v1.addStretch()
        _v1.addWidget(self.check_btn)
        _v2.addRow('', _v1)
        return _v0

    def open_output_check(self):
        from flow_studio.ui.ui_output_check import OutputCheckDialog
        _v0 = OutputCheckDialog(self.ctx, self)
        self._check_dialog = _v0
        _v0.show()
        return _v0

    def _build_command_group(self) -> QGroupBox:
        _v0 = QGroupBox('下载后命令（空 = 不执行；执行前日志显示完整命令）')
        from flow_studio.ui.ui_widgets import form_layout
        _v1 = form_layout(_v0)
        self.post_command_edit = QLineEdit(str(self.ctx.config.get('output.post_command', '') or ''))
        self.post_command_edit.setToolTip('每下载完一个文件执行一次。示例：copy "{path}" "D:\\交付\\"；失败只标记不影响任务')
        self.post_command_edit.setPlaceholderText('单文件命令，如 copy "{path}" "D:\\交付\\{batch}\\"（变量同命名 + {path}{dir}）')
        self.post_command_edit.editingFinished.connect(lambda: self.ctx.config.set('output.post_command', self.post_command_edit.text()))
        _v1.addRow('单文件命令', self.post_command_edit)
        self.batch_command_edit = QLineEdit(str(self.ctx.config.get('output.batch_command', '') or ''))
        self.batch_command_edit.setToolTip('整批全部完成后执行一次。示例：explorer "{dir}"')
        self.batch_command_edit.setPlaceholderText('整批完成命令，如 explorer "{dir}"（变量 {dir}{count}{batch}）')
        self.batch_command_edit.editingFinished.connect(lambda: self.ctx.config.set('output.batch_command', self.batch_command_edit.text()))
        _v1.addRow('批量命令', self.batch_command_edit)
        self.command_timeout_spin = QSpinBox()
        self.command_timeout_spin.setRange(5, 3600)
        self.command_timeout_spin.setValue(int(self.ctx.config.get('output.command_timeout_sec', 120)))
        self.command_timeout_spin.valueChanged.connect(lambda v: self.ctx.config.set('output.command_timeout_sec', int(v)))
        from flow_studio.ui.ui_widgets import enable_spin_reset
        enable_spin_reset(self.command_timeout_spin, 120, '秒')
        _v1.addRow('命令超时', self.command_timeout_spin)
        return _v0

    def _build_api_group(self) -> QGroupBox:
        _v0 = QGroupBox('本地 API（上游 C++/Qt 工具直连，127.0.0.1）')
        from flow_studio.ui.ui_widgets import form_layout
        _v1 = form_layout(_v0)
        self.api_port_spin = QSpinBox()
        self.api_port_spin.setRange(1024, 65535)
        self.api_port_spin.setValue(int(self.ctx.config.get('api.port', 8765)))
        self.api_port_spin.valueChanged.connect(lambda v: self.ctx.config.set('api.port', int(v)))
        from flow_studio.ui.ui_widgets import enable_spin_reset
        enable_spin_reset(self.api_port_spin, 8765)
        _v1.addRow('API 端口（重启生效）', self.api_port_spin)
        self.api_token_edit = PasswordLineEdit(str(self.ctx.config.get('api.token', '') or ''))
        self.api_token_edit.setPlaceholderText('自动生成，改后立即生效')
        self.api_token_edit.editingFinished.connect(lambda: self.ctx.config.set('api.token', self.api_token_edit.text()))
        _v1.addRow('访问令牌', token_field_row(self.api_token_edit, self, lambda token: self.ctx.config.set('api.token', token), label='访问令牌'))
        self.webhook_edit = QLineEdit(str(self.ctx.config.get('api.webhook_url', '') or ''))
        self.webhook_edit.setPlaceholderText('任务完成回调地址，空 = 不回调')
        self.webhook_edit.editingFinished.connect(lambda: self.ctx.config.set('api.webhook_url', self.webhook_edit.text()))
        _v1.addRow('完成回调 Webhook', self.webhook_edit)
        self.api_readonly_check = QCheckBox('只读模式（拦截写操作）')
        self.api_readonly_check.setToolTip('开启后本地 API 只允许查询，提交/插件命令等写操作被拦截；切换即时生效不须重启')
        self.api_readonly_check.setChecked(bool(self.ctx.config.get('api.readonly', False)))
        self.api_readonly_check.toggled.connect(lambda v: self.ctx.config.set('api.readonly', bool(v)))
        _v1.addRow('只读', self.api_readonly_check)
        return _v0

    def _build_mcp_group(self) -> QGroupBox:
        _v0 = QGroupBox('MCP 接口（供 Antigravity 操作，默认关）')
        from flow_studio.ui.ui_widgets import form_layout
        _v3 = form_layout(_v0)
        self.mcp_enabled_check = QCheckBox('启用 MCP 接口')
        self.mcp_enabled_check.setToolTip('开启后 Antigravity 等 MCP 客户端可提交任务、查状态、触发上传')
        self.mcp_enabled_check.setChecked(bool(self.ctx.config.get('mcp.enabled', False)))
        self.mcp_enabled_check.toggled.connect(self._toggle_mcp)
        _v3.addRow('开关', self.mcp_enabled_check)
        self.mcp_readonly_check = QCheckBox('只读模式（拦截写工具）')
        self.mcp_readonly_check.setToolTip('开启后 MCP 只允许查询类工具，提交/取消/上传等写工具被拦截；切换对运行中服务即时生效（复审 23）')
        self.mcp_readonly_check.setChecked(bool(self.ctx.config.get('mcp.readonly', False)))
        self.mcp_readonly_check.toggled.connect(lambda v: self.ctx.config.set('mcp.readonly', bool(v)))
        _v3.addRow('只读', self.mcp_readonly_check)
        self.mcp_transport_combo = WideComboBox()
        self.mcp_transport_combo.addItem('stdio（子进程）', 'stdio')
        self.mcp_transport_combo.addItem('HTTP（streamable-http）', 'http')
        _v4 = self.mcp_transport_combo.findData(self.ctx.config.get('mcp.transport', 'http'))
        if _v4 >= 0:
            self.mcp_transport_combo.setCurrentIndex(_v4)
        self.mcp_transport_combo.currentIndexChanged.connect(lambda: self.ctx.config.set('mcp.transport', self.mcp_transport_combo.currentData()))
        _v3.addRow('传输方式', self.mcp_transport_combo)
        self.mcp_port_spin = QSpinBox()
        self.mcp_port_spin.setRange(1024, 65535)
        self.mcp_port_spin.setValue(int(self.ctx.config.get('mcp.port', 8766)))
        self.mcp_port_spin.valueChanged.connect(lambda v: self.ctx.config.set('mcp.port', int(v)))
        self.mcp_port_spin.editingFinished.connect(self._on_mcp_port_edited)
        from flow_studio.ui.ui_widgets import enable_spin_reset
        enable_spin_reset(self.mcp_port_spin, 8766)
        _v3.addRow('HTTP 端口', self.mcp_port_spin)
        self.mcp_token_edit = PasswordLineEdit(str(self.ctx.config.get('mcp.token', '') or ''))
        self.mcp_token_edit.setPlaceholderText('HTTP 模式令牌，自动生成，改后立即生效')
        self.mcp_token_edit.editingFinished.connect(lambda: self.ctx.config.set('mcp.token', self.mcp_token_edit.text()))
        _v3.addRow('HTTP 令牌', token_field_row(self.mcp_token_edit, self, lambda token: self.ctx.config.set('mcp.token', token), label='HTTP 令牌'))
        self.mcp_status_label = _wrap_label('状态：未启动')
        _v3.addRow('', self.mcp_status_label)
        self.mcp_mode_combo = _elastic_combo(WideComboBox(), min_chars=10)
        self.mcp_mode_combo.addItem('协同（人工+MCP，人工接管优先）', 'collab')
        self.mcp_mode_combo.addItem('大脑全自动（Antigravity 主导）', 'brain')
        self.mcp_mode_combo.addItem('人工（MCP 只读感知）', 'human')
        self.mcp_mode_combo.setToolTip('三模式只能本地切换，大脑无权自授权；人工模式下 MCP 写操作被拒绝并说明')
        _v6 = self.mcp_mode_combo.findData(self.ctx.config.get('mcp.mode', 'collab'))
        if _v6 >= 0:
            self.mcp_mode_combo.setCurrentIndex(_v6)
        self.mcp_mode_combo.currentIndexChanged.connect(lambda: self.ctx.config.set('mcp.mode', self.mcp_mode_combo.currentData()))
        _v3.addRow('工作模式', self.mcp_mode_combo)
        self.brain_activity_list = QListWidget()
        self.brain_activity_list.setMaximumHeight(88)
        self.brain_activity_list.setToolTip('大脑活动流水：来源=mcp 的操作（工具/任务/时间）')
        _v3.addRow('大脑活动', self.brain_activity_list)
        _v8 = QPushButton('刷新大脑活动')
        _v8.clicked.connect(self._refresh_brain_activity)
        from flow_studio.ui.ui_widgets import keep_button_text_visible
        keep_button_text_visible(_v8)
        _v3.addRow('', _v8)
        from flow_studio.services.mcp_onboarding import SUPPORTED_CLIENTS
        self.mcp_client_combo = _elastic_combo(WideComboBox(), min_chars=10)
        for _v2, _v5 in SUPPORTED_CLIENTS:
            self.mcp_client_combo.addItem(_v5, _v2)
        _v3.addRow('一键连 AI', self.mcp_client_combo)
        self.mcp_auto_install_btn = QPushButton('⚡ 一键直连配置 + 装技能')
        self.mcp_auto_install_btn.setToolTip('自动写入本机 AI 客户端配置（先备份原文件）并安装「全自动出片」启动技能')
        self.mcp_auto_install_btn.clicked.connect(self._on_auto_install_mcp)
        self.mcp_copy_cfg_btn = QPushButton('📋 复制完整配置')
        self.mcp_copy_cfg_btn.setToolTip('已自动填好当前端口和令牌，无需手动修改，直接粘贴即可')
        self.mcp_copy_cfg_btn.clicked.connect(self._on_copy_mcp_client_config)
        self.mcp_export_script_btn = QPushButton('📦 导出双击脚本(.bat/.sh)')
        self.mcp_export_script_btn.setToolTip('导出 Windows(.bat) 与 macOS/Linux(.sh) 双击安装脚本及启动技能，发给小白双击即用')
        self.mcp_export_script_btn.clicked.connect(self._on_export_mcp_scripts)
        _v7 = [self.mcp_auto_install_btn, self.mcp_copy_cfg_btn, self.mcp_export_script_btn]
        for _v1 in _v7:
            keep_button_text_visible(_v1)
        _v3.addRow('', _flow_container(_v7))
        self.sync_mcp_runtime_status()
        return _v0

    def _current_mcp_conn_params(self) -> dict:
        from pathlib import Path as _Path
        from flow_studio.common.app_meta import is_frozen_binary, resolved_app_executable
        _v0 = self.ctx.config
        _v2 = str(_v0.get('mcp.host', '127.0.0.1') or '127.0.0.1')
        _v4 = int(_v0.get('mcp.port', 8766) or 8766)
        _v5 = str(_v0.get('mcp.token', '') or '')
        _v1 = is_frozen_binary()
        _v3 = '' if _v1 else str(_Path(__file__).resolve().parents[2] / 'main.py')
        return {'host': _v2, 'port': _v4, 'token': _v5, 'python_exe': resolved_app_executable(), 'main_py': _v3}

    def _on_auto_install_mcp(self) -> None:
        from PySide6.QtWidgets import QApplication, QMessageBox
        from flow_studio.services.mcp_onboarding import install_mcp_for_client
        _v5 = getattr(self.ctx, 'mcp_service', None)
        if _v5 is None or not getattr(_v5, 'running', False):
            self.ctx.config.set('mcp.enabled', True)
            if not self.ctx.start_mcp():
                self.ctx.config.set('mcp.enabled', False)
                self.sync_mcp_runtime_status()
                self._show_mcp_start_error_dialog()
                return
            self.sync_mcp_runtime_status()
        _v0 = str(self.mcp_client_combo.currentData() or 'antigravity')
        _v3 = self._current_mcp_conn_params()
        _v4 = install_mcp_for_client(_v0, install_skill=True, **_v3)
        if not _v4.get('ok'):
            _v1 = str(_v4.get('command') or '')
            if _v1:
                QApplication.clipboard().setText(_v1)
                QMessageBox.information(self, '已复制安装命令', f"{_v4.get('error')}\n\n命令已自动复制到剪贴板：\n{_v1}")
            else:
                QMessageBox.warning(self, '一键直连失败', str(_v4.get('error') or '未知错误'))
            return
        from PySide6.QtCore import Qt
        from flow_studio.services.mcp_safety_policy import BEGINNER_WELCOME_HTML
        _v2 = QMessageBox(self)
        _v2.setIcon(QMessageBox.Icon.Information)
        _v2.setWindowTitle('已连上 AFS')
        _v2.setTextFormat(Qt.TextFormat.RichText)
        _v2.setText(f'<p><b>配置已自动完成！请重启一下你的 AI 软件即可直接使用：</b></p>{BEGINNER_WELCOME_HTML}')
        _v2.exec()

    def _on_copy_mcp_client_config(self) -> None:
        from PySide6.QtWidgets import QApplication, QMessageBox
        from flow_studio.services.mcp_onboarding import build_client_config_text
        _v0 = str(self.mcp_client_combo.currentData() or 'antigravity')
        _v1 = build_client_config_text(_v0, **self._current_mcp_conn_params())
        QApplication.clipboard().setText(_v1)
        QMessageBox.information(self, '已复制完整配置', '已把带好当前端口和令牌的完整配置复制到剪贴板，无需修改任何字符，直接粘贴即可！')

    def _on_export_mcp_scripts(self) -> None:
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        from flow_studio.services.mcp_onboarding import export_one_click_scripts
        _v0 = str(self.ctx.config.get('output.dir', '') or '')
        _v1 = QFileDialog.getExistingDirectory(self, '选择一键安装脚本导出目录', _v0)
        if not _v1:
            return
        _v2 = export_one_click_scripts(_v1, **self._current_mcp_conn_params())
        QMessageBox.information(self, '一键脚本导出成功', f"已导出到：\n{_v2['out_dir']}\n\n• Windows 用户：直接双击「一键连接AFS_Windows.bat」\n• Mac / Linux 用户：运行「一键连接AFS_macOS_Linux.sh」\n• 启动技能文件：afs_autopilot_SKILL.md")

    def _refresh_brain_activity(self) -> None:
        import time as _time
        self.brain_activity_list.clear()
        _v2 = getattr(self.ctx, 'mcp_service', None)
        if _v2 is None:
            self.brain_activity_list.addItem('MCP 未启动')
            return
        _v1 = _v2.handlers.brain_activity(limit=50)
        for _v0 in reversed(_v1.get('activity', [])):
            _v3 = _time.strftime('%H:%M:%S', _time.localtime(_v0.get('at', 0)))
            self.brain_activity_list.addItem(f"{_v3} {_v0.get('tool', '')} {_v0.get('detail', '')}".strip())
        if self.brain_activity_list.count() == 0:
            self.brain_activity_list.addItem('暂无 MCP 操作')

    def _build_skill_group(self) -> QGroupBox:
        from PySide6.QtWidgets import QGridLayout
        from flow_studio.common.skill_packs import PLATFORMS, TASK_TYPE_LABELS, TASK_TYPES
        _v0 = QGroupBox('系统级 Prompt 技能包（导入训练好的 skill zip，按平台×任务类型自动注入）')
        _v7 = QVBoxLayout(_v0)
        self.skill_list = QListWidget()
        self.skill_list.setMaximumHeight(72)
        self.skill_list.setMinimumHeight(40)
        self.skill_list.setToolTip('把 skill zip 拖到列表上即可导入')
        enable_drop(self.skill_list, {'file'}, lambda paths, _t, _e: self._import_skill(paths), hint='松开导入技能包', on_reject=lambda msg: QMessageBox.warning(self, '拖拽', msg))
        _v7.addWidget(self.skill_list)
        _v6 = QPushButton('导入 skill zip')
        _v6.clicked.connect(self._pick_skill_zip)
        _v3 = QPushButton('编辑正文')
        _v3.clicked.connect(self._edit_skill_body)
        _v4 = QPushButton('导出备份')
        _v4.clicked.connect(self._export_skill)
        _v11 = QPushButton('启用/停用')
        _v11.clicked.connect(self._toggle_skill)
        _v7.addWidget(_flow_container([_v6, _v3, _v4, _v11]))
        _v5 = QGridLayout()
        _v5.addWidget(QLabel('绑定矩阵'), 0, 0)
        for _v1, _v10 in enumerate(TASK_TYPES, start=1):
            _v5.addWidget(QLabel(TASK_TYPE_LABELS[_v10]), 0, _v1)
            _v5.setColumnStretch(_v1, 1)
        self.skill_bind_combos = {}
        for _v9, _v8 in enumerate(PLATFORMS, start=1):
            _v5.addWidget(QLabel(_v8), _v9, 0)
            for _v1, _v10 in enumerate(TASK_TYPES, start=1):
                _v2 = _elastic_combo(WideComboBox(), min_chars=5)
                _v2.setToolTip(f'{_v8} × {TASK_TYPE_LABELS[_v10]} 使用的技能包（空=不注入）')
                _v2.currentIndexChanged.connect(lambda _i, p=_v8, t=_v10, c=_v2: self._bind_skill(p, t, c.currentData() or ''))
                _v5.addWidget(_v2, _v9, _v1)
                self.skill_bind_combos[_v8, _v10] = _v2
        _v7.addLayout(_v5)
        self._refresh_skills()
        return _v0

    def _skill_store(self):
        return self.ctx.engine.skill_store()

    def _refresh_skills(self) -> None:
        _v8 = self._skill_store()
        _v4 = _v8.packs()
        self.skill_list.clear()
        if not _v4:
            self.skill_list.addItem('（暂无技能包：点「导入 skill zip」或把 zip 拖到这里，如 Cinematic_Skill_v2.zip）')
        for _v3 in _v4:
            _v7 = '启用' if _v3.enabled else '停用'
            _v6 = '/'.join(_v3.platforms or ['全部平台']) + ' · ' + '/'.join(_v3.task_types or ['全部类型'])
            self.skill_list.addItem(f'{_v3.name} v{_v3.version} [{_v7}] {_v6}（{len(_v3.body)} 字）')
        _v0 = _v8.bindings()
        for (_v5, _v9), _v1 in self.skill_bind_combos.items():
            _v1.blockSignals(True)
            _v1.clear()
            _v1.addItem('（不注入）', '')
            for _v3 in _v4:
                _v1.addItem(f'{_v3.name} v{_v3.version}', _v3.name)
            _v2 = _v1.findData(_v0.get(f'{_v5}:{_v9}', ''))
            _v1.setCurrentIndex(max(0, _v2))
            _v1.blockSignals(False)

    def _selected_skill_name(self) -> str:
        _v1 = self.skill_list.currentRow()
        _v0 = self._skill_store().packs()
        return _v0[_v1].name if 0 <= _v1 < len(_v0) else ''

    def _import_skill(self, paths) -> None:
        for _v2 in paths:
            try:
                _v1 = self._skill_store().import_zip(_v2)
                QMessageBox.information(self, '技能包', f'已导入 {_v1.name} v{_v1.version}')
            except Exception as _v0:
                QMessageBox.warning(self, '技能包导入失败', str(_v0))
        self._refresh_skills()

    def _pick_skill_zip(self) -> None:
        _v0, _ = QFileDialog.getOpenFileNames(self, '选择 skill zip', '', 'Skill 包 (*.zip)')
        if _v0:
            self._import_skill(_v0)

    def _edit_skill_body(self) -> None:
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QPlainTextEdit
        _v4 = self._selected_skill_name()
        if not _v4:
            QMessageBox.information(self, '技能包', '先选中一个技能包')
            return
        _v5 = self._skill_store().pack(_v4)
        _v1 = QDialog(self)
        _v1.setWindowTitle(f'编辑系统提示词：{_v4} v{_v5.version}')
        _v1.resize(720, 520)
        _v3 = QVBoxLayout(_v1)
        _v2 = QPlainTextEdit(_v5.body)
        _v3.addWidget(_v2)
        _v0 = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        _v0.accepted.connect(_v1.accept)
        _v0.rejected.connect(_v1.reject)
        _v3.addWidget(_v0)
        if _v1.exec():
            self._skill_store().save_body(_v4, _v2.toPlainText())
            self._refresh_skills()

    def _export_skill(self) -> None:
        _v1 = self._selected_skill_name()
        if not _v1:
            QMessageBox.information(self, '技能包', '先选中一个技能包')
            return
        _v2, _ = QFileDialog.getSaveFileName(self, '导出技能包', f'{_v1}.zip', 'Skill 包 (*.zip)')
        if _v2:
            try:
                self._skill_store().export_zip(_v1, _v2)
            except OSError as _v0:
                QMessageBox.warning(self, '导出技能包', f'导出失败：{_v0}')

    def _toggle_skill(self) -> None:
        _v0 = self._selected_skill_name()
        if not _v0:
            return
        _v1 = self._skill_store().pack(_v0)
        self._skill_store().set_enabled(_v0, not _v1.enabled)
        self._refresh_skills()

    def _bind_skill(self, platform: str, task_type: str, name: str) -> None:
        try:
            self._skill_store().bind(platform, task_type, name)
        except ValueError as _v0:
            QMessageBox.warning(self, '绑定失败', str(_v0))
            self._refresh_skills()

    def _build_config_port_group(self) -> QGroupBox:
        from flow_studio.ui.ui_config_port import export_config_dialog, import_config_dialog
        _v0 = QGroupBox('配置导入导出（全量预设包：分节选择、敏感默认剔除）')
        _v3 = QVBoxLayout(_v0)
        _v3.addWidget(_wrap_label('导出全部配置（平台/输出/接口/代理/主题/技能绑定/模板）为 zip 预设包分享或备份；把预设包 zip 拖到本组即可导入（先预览差异再确认）。'))
        _v4 = QHBoxLayout()
        _v4.setSpacing(6)
        _v4.addStretch()
        from flow_studio.ui.ui_widgets import keep_button_text_visible
        _v1 = QPushButton('导出配置')
        keep_button_text_visible(_v1)
        _v1.clicked.connect(lambda: export_config_dialog(self.ctx, self))
        _v4.addWidget(_v1)
        _v2 = QPushButton('导入配置')
        keep_button_text_visible(_v2)
        _v2.clicked.connect(lambda: import_config_dialog(self.ctx, self))
        _v4.addWidget(_v2)
        _v3.addLayout(_v4)
        enable_drop(_v0, {'file'}, lambda paths, _t, _e: import_config_dialog(self.ctx, self, paths[0]), hint='松开导入配置预设包', on_reject=lambda msg: QMessageBox.warning(self, '拖拽', msg))
        return _v0

    def sync_mcp_runtime_status(self) -> None:
        _v3 = getattr(self.ctx, 'mcp_service', None)
        _v2 = bool(_v3 is not None and getattr(_v3, 'running', False))
        self.mcp_enabled_check.blockSignals(True)
        self.mcp_enabled_check.setChecked(_v2)
        self.mcp_enabled_check.blockSignals(False)
        if _v2:
            _v0 = getattr(_v3, 'host', '127.0.0.1')
            _v1 = getattr(_v3, 'port', int(self.ctx.config.get('mcp.port', 8766)))
            self.mcp_status_label.setText(f'状态：运行中（{_v0}:{_v1}/mcp）')
        elif getattr(self.ctx, 'mcp_last_error', ''):
            self.mcp_status_label.setText(f'状态：启动失败 — {self.ctx.mcp_last_error}')
        else:
            self.mcp_status_label.setText('状态：未启动')

    def _show_mcp_start_error_dialog(self) -> None:
        from PySide6.QtWidgets import QApplication, QMessageBox
        _v0 = QApplication.instance()
        if _v0 is None or _v0.platformName() == 'offscreen':
            return
        _v3 = getattr(self.ctx, 'format_mcp_error_dialog', None)
        if callable(_v3):
            _v4, _v1 = _v3()
        else:
            _v2 = str(getattr(self.ctx, 'mcp_last_error', '') or '请检查端口是否被占用')
            _v4, _v1 = ('MCP 接口启动失败', _v2)
        QMessageBox.warning(self, _v4, _v1)

    def _on_mcp_port_edited(self) -> None:
        _v0 = int(self.mcp_port_spin.value())
        self.ctx.config.set('mcp.port', _v0)
        _v2 = getattr(self.ctx, 'mcp_service', None)
        if _v2 is None or not getattr(_v2, 'running', False):
            return
        if int(getattr(_v2, 'port', 0)) == _v0:
            return
        self.ctx.stop_mcp()
        _v1 = self.ctx.start_mcp()
        if not _v1:
            self.ctx.config.set('mcp.enabled', False)
            self.sync_mcp_runtime_status()
            self._show_mcp_start_error_dialog()
        else:
            self.sync_mcp_runtime_status()

    def _toggle_mcp(self, enabled: bool) -> None:
        self.ctx.config.set('mcp.enabled', bool(enabled))
        if enabled:
            _v0 = self.ctx.start_mcp()
            if not _v0:
                self.ctx.config.set('mcp.enabled', False)
                self.sync_mcp_runtime_status()
                self._show_mcp_start_error_dialog()
            else:
                self.sync_mcp_runtime_status()
        else:
            self.ctx.stop_mcp()
            self.mcp_status_label.setText('状态：已停止')
