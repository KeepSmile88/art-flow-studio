#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QPushButton, QRadioButton, QVBoxLayout
from flow_studio.common import prompt_templates as pt
from flow_studio.ui.ui_widgets import WideComboBox

class TemplateApplyDialog(QDialog):

    def __init__(self, store: pt.TemplateStore, row_count: int, parent=None, sample_prompt: str=''):
        super().__init__(parent)
        self.store = store
        self.sample_prompt = sample_prompt or '（原 Prompt 示例）'
        self._init_ui(store, row_count, parent)

    def _init_ui(self, store: pt.TemplateStore, row_count: int, parent=None):
        self.setWindowTitle(f'套用提示词模板（选中 {row_count} 行）')
        self.resize(640, 520)
        _v2 = QVBoxLayout(self)
        _v6 = QHBoxLayout()
        _v6.addWidget(QLabel('分类'))
        self.category_combo = WideComboBox()
        self.category_combo.addItem('全部分类', '')
        for _v1 in store.categories():
            self.category_combo.addItem(_v1, _v1)
        self.category_combo.setToolTip('按分类筛选模板（口播/产品/风景/生活/自定义）')
        self.category_combo.currentIndexChanged.connect(self._reload)
        _v6.addWidget(self.category_combo)
        _v6.addWidget(QLabel('模板'))
        self.template_combo = WideComboBox()
        self.template_combo.setToolTip('内置模板 + 你在模板库里保存的自定义模板')
        self.template_combo.currentIndexChanged.connect(self._on_template)
        _v6.addWidget(self.template_combo, stretch=1)
        _v2.addLayout(_v6)
        self.body_view = QPlainTextEdit()
        self.body_view.setReadOnly(True)
        self.body_view.setMaximumHeight(110)
        self.body_view.setToolTip('模板原文，{变量} 在下方逐个填充')
        _v2.addWidget(self.body_view)
        self.var_form = QFormLayout()
        self.var_edits: dict[str, QLineEdit] = {}
        _v2.addLayout(self.var_form)
        _v3 = QGroupBox('套用方式（单选，实心圆=选中）')
        _v4 = QVBoxLayout(_v3)
        self.mode_replace = QRadioButton('替换原 Prompt —— 丢弃原文，只留模板内容')
        self.mode_replace.setChecked(True)
        self.mode_replace.setToolTip('选中行 Prompt 换成模板渲染结果（可 Ctrl+Z 撤销）')
        self.mode_prepend = QRadioButton('追加到原 Prompt 开头并加换行 —— 前置 prompt：模板在前，换行后接原文')
        self.mode_prepend.setToolTip('适合放系统/风格前置词，原文完整保留在后面')
        self.mode_append = QRadioButton('追加到原 Prompt 末尾 —— 原文在前，模板内容接在后面')
        self.mode_append.setToolTip('保留原文，模板内容接在后面')
        for _v5 in (self.mode_replace, self.mode_prepend, self.mode_append):
            _v5.toggled.connect(self._refresh_preview)
            _v4.addWidget(_v5)
        _v2.addWidget(_v3)
        _v2.addWidget(QLabel('预览（第一行套用效果）'))
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setMaximumHeight(90)
        _v2.addWidget(self.preview)
        _v0 = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        _v0.accepted.connect(self.accept)
        _v0.rejected.connect(self.reject)
        _v2.addWidget(_v0)
        self._reload()

    def _reload(self) -> None:
        _v0 = self.category_combo.currentData() or ''
        self.template_combo.blockSignals(True)
        self.template_combo.clear()
        for _v2 in self.store.templates(_v0):
            _v1 = _v2.name + ('（内置）' if _v2.builtin else '')
            self.template_combo.addItem(_v1, _v2.name)
        self.template_combo.blockSignals(False)
        self._on_template()

    def template(self) -> pt.PromptTemplate | None:
        _v0 = self.template_combo.currentData()
        return self.store.template(_v0) if _v0 else None

    def values(self) -> dict[str, str]:
        return {_v1: _v0.text().strip() for _v1, _v0 in self.var_edits.items()}

    def mode(self) -> str:
        if self.mode_prepend.isChecked():
            return 'prepend'
        return 'append' if self.mode_append.isChecked() else 'replace'

    def _on_template(self) -> None:
        _v1 = self.template()
        while self.var_form.rowCount():
            self.var_form.removeRow(0)
        self.var_edits = {}
        if _v1 is None:
            self.body_view.setPlainText('')
            self.preview.setPlainText('')
            return
        self.body_view.setPlainText(_v1.body)
        for _v2 in _v1.variables:
            _v0 = QLineEdit()
            _v0.setPlaceholderText(f'填 {{{_v2}}}')
            _v0.setClearButtonEnabled(True)
            _v0.setToolTip(f'模板变量 {{{_v2}}}，批量套用时所有选中行共用')
            _v0.textChanged.connect(self._refresh_preview)
            self.var_edits[_v2] = _v0
            self.var_form.addRow(_v2, _v0)
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        _v0 = self.template()
        if _v0 is None:
            return
        self.preview.setPlainText(pt.apply_template(self.sample_prompt, _v0, self.values(), self.mode()))

class CameraPresetDialog(QDialog):

    def __init__(self, store: pt.TemplateStore, row_count: int, parent=None, sample_prompt: str=''):
        super().__init__(parent)
        self.store = store
        self.sample_prompt = sample_prompt or '（原 Prompt 示例）'
        self._init_ui(store, row_count, parent)

    def _init_ui(self, store: pt.TemplateStore, row_count: int, parent=None):
        self.setWindowTitle(f'追加运镜预设（选中 {row_count} 行）')
        self.resize(520, 360)
        _v2 = QVBoxLayout(self)
        _v2.addWidget(QLabel('把一句镜头语言追加到选中行 Prompt 末尾；已含同短语的行自动跳过，不重复追加。'))
        self.list_widget = QListWidget()
        self.list_widget.setToolTip('双击直接应用')
        for _v3 in store.camera_presets():
            _v1 = _v3.name + ('（内置）' if _v3.builtin else '')
            self.list_widget.addItem(f'{_v1}：{_v3.phrase}')
        self.list_widget.setCurrentRow(0)
        self.list_widget.itemDoubleClicked.connect(lambda *_: self.accept())
        _v2.addWidget(self.list_widget)
        _v0 = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        _v0.accepted.connect(self.accept)
        _v0.rejected.connect(self.reject)
        _v2.addWidget(_v0)

    def preset(self) -> pt.CameraPreset | None:
        _v1 = self.list_widget.currentRow()
        _v0 = self.store.camera_presets()
        return _v0[_v1] if 0 <= _v1 < len(_v0) else None

class TemplateManagerDialog(QDialog):

    def __init__(self, store: pt.TemplateStore, parent=None):
        super().__init__(parent)
        self.store = store
        self._init_ui(store, parent)

    def _init_ui(self, store: pt.TemplateStore, parent=None):
        self.setWindowTitle('提示词模板库管理')
        self.resize(760, 560)
        _v6 = QVBoxLayout(self)
        _v6.addWidget(QLabel('内置模板可编辑（存为同名自定义版覆盖，删除自定义版恢复内置）；正文用 {主体}{场景} 等占位，套用时弹窗填充。'))
        _v0 = QHBoxLayout()
        _v7 = QVBoxLayout()
        _v7.addWidget(QLabel('模板'))
        self.template_list = QListWidget()
        self.template_list.currentRowChanged.connect(self._load_template)
        _v7.addWidget(self.template_list)
        _v7.addWidget(QLabel('运镜预设'))
        self.preset_list = QListWidget()
        self.preset_list.currentRowChanged.connect(self._load_preset)
        _v7.addWidget(self.preset_list)
        _v0.addLayout(_v7, stretch=2)
        _v10 = QVBoxLayout()
        _v3 = QFormLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setToolTip('模板名（同名保存=覆盖）')
        self.category_edit = QLineEdit()
        self.category_edit.setToolTip('分类，如 口播/产品/风景/生活/自定义')
        _v3.addRow('名称', self.name_edit)
        _v3.addRow('分类', self.category_edit)
        _v10.addLayout(_v3)
        self.body_edit = QPlainTextEdit()
        self.body_edit.setToolTip('模板正文，{变量} 占位')
        _v10.addWidget(self.body_edit, stretch=1)
        _v13 = QHBoxLayout()
        for _v5, _v12, _v11 in [('新建模板', '清空编辑区，填好后保存', self._new_template), ('保存模板', '保存到模板库（config 目录 JSON）', self._save_template), ('删除模板', '删自定义版；内置模板不可删（删覆盖版恢复内置）', self._delete_template)]:
            _v1 = QPushButton(_v5)
            _v1.setToolTip(_v12)
            _v1.clicked.connect(lambda _checked=False, _slot=_v11: _slot())
            _v13.addWidget(_v1)
        _v10.addLayout(_v13)
        _v8 = QFormLayout()
        self.preset_name_edit = QLineEdit()
        self.preset_phrase_edit = QLineEdit()
        self.preset_phrase_edit.setToolTip('追加到 Prompt 末尾的镜头语言短语')
        _v8.addRow('预设名', self.preset_name_edit)
        _v8.addRow('运镜短语', self.preset_phrase_edit)
        _v10.addLayout(_v8)
        _v9 = QHBoxLayout()
        for _v5, _v12, _v11 in [('新建预设', '清空预设编辑区', self._new_preset), ('保存预设', '保存运镜预设到模板库', self._save_preset), ('删除预设', '删自定义版；内置预设不可删', self._delete_preset)]:
            _v1 = QPushButton(_v5)
            _v1.setToolTip(_v12)
            _v1.clicked.connect(lambda _checked=False, _slot=_v11: _slot())
            _v9.addWidget(_v1)
        _v10.addLayout(_v9)
        _v0.addLayout(_v10, stretch=3)
        _v6.addLayout(_v0, stretch=1)
        _v4 = QHBoxLayout()
        for _v5, _v12, _v11 in [('导出模板库…', '导出自定义模板+运镜预设为 JSON', self._export_library), ('导入模板库…', '从 JSON 合并导入（同名覆盖自定义版）', self._import_library), ('恢复内置模板', '删除与内置同名的自定义覆盖版，恢复内置原文（纯自定义模板保留）', self._restore_builtins)]:
            _v1 = QPushButton(_v5)
            _v1.setToolTip(_v12)
            _v1.clicked.connect(lambda _checked=False, _slot=_v11: _slot())
            _v4.addWidget(_v1)
        _v4.addStretch()
        _v6.addLayout(_v4)
        _v2 = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        _v2.rejected.connect(self.reject)
        _v6.addWidget(_v2)
        self._reload_lists()

    def _reload_lists(self) -> None:
        self.template_list.blockSignals(True)
        self.template_list.clear()
        for _v2 in self.store.templates():
            _v0 = '内置' if _v2.builtin else '自定义'
            self.template_list.addItem(f'[{_v2.category}] {_v2.name}（{_v0}）')
        self.template_list.blockSignals(False)
        self.preset_list.blockSignals(True)
        self.preset_list.clear()
        for _v1 in self.store.camera_presets():
            _v0 = '内置' if _v1.builtin else '自定义'
            self.preset_list.addItem(f'{_v1.name}（{_v0}）')
        self.preset_list.blockSignals(False)
        if self.template_list.count():
            self.template_list.setCurrentRow(0)
        if self.preset_list.count():
            self.preset_list.setCurrentRow(0)

    def _load_template(self, row: int) -> None:
        _v0 = self.store.templates()
        if not 0 <= row < len(_v0):
            return
        _v1 = _v0[row]
        self.name_edit.setText(_v1.name)
        self.category_edit.setText(_v1.category)
        self.body_edit.setPlainText(_v1.body)

    def _load_preset(self, row: int) -> None:
        _v1 = self.store.camera_presets()
        if not 0 <= row < len(_v1):
            return
        _v0 = _v1[row]
        self.preset_name_edit.setText(_v0.name)
        self.preset_phrase_edit.setText(_v0.phrase)

    def _new_template(self) -> None:
        self.name_edit.clear()
        self.category_edit.setText('自定义')
        self.body_edit.clear()
        self.name_edit.setFocus()

    def _save_template(self) -> bool:
        try:
            _v3 = self.store.upsert_template(self.name_edit.text(), self.category_edit.text(), self.body_edit.toPlainText())
        except ValueError as _v0:
            QMessageBox.warning(self, '保存模板', str(_v0))
            return False
        self._reload_lists()
        _v1 = [_v2.name for _v2 in self.store.templates()]
        if _v3.name in _v1:
            self.template_list.setCurrentRow(_v1.index(_v3.name))
        return True

    def _delete_template(self) -> bool:
        _v0 = self.name_edit.text().strip()
        if not self.store.delete_template(_v0):
            QMessageBox.information(self, '删除模板', '内置模板不可删除；若编辑过内置模板，删除的是自定义覆盖版，删后恢复内置原文。')
            return False
        self._reload_lists()
        return True

    def _export_library(self) -> bool:
        import json
        _v2, _ = QFileDialog.getSaveFileName(self, '导出模板库', 'prompt_templates_export.json', 'JSON (*.json)')
        if not _v2:
            return False
        try:
            with open(_v2, 'w', encoding='utf-8') as _v1:
                json.dump(self.store.export_payload(), _v1, ensure_ascii=False, indent=1)
        except OSError as _v0:
            QMessageBox.warning(self, '导出模板库', str(_v0))
            return False
        QMessageBox.information(self, '导出模板库', f'已导出：{_v2}')
        return True

    def _import_library(self) -> bool:
        import json
        _v2, _ = QFileDialog.getOpenFileName(self, '导入模板库', '', 'JSON (*.json)')
        if not _v2:
            return False
        try:
            with open(_v2, encoding='utf-8') as _v1:
                _v3 = json.load(_v1)
            _v5, _v4 = self.store.import_payload(_v3)
        except (OSError, ValueError) as _v0:
            QMessageBox.warning(self, '导入模板库', str(_v0))
            return False
        self._reload_lists()
        QMessageBox.information(self, '导入模板库', f'已导入模板 {_v5} 条、运镜预设 {_v4} 条（同名覆盖自定义版，内置可恢复）')
        return True

    def _restore_builtins(self) -> bool:
        _v0 = self.store.restore_builtins()
        self._reload_lists()
        QMessageBox.information(self, '恢复内置模板', f'已删除 {_v0} 条自定义覆盖版，内置模板恢复原文' if _v0 else '没有被覆盖的内置模板，无需恢复')
        return bool(_v0)

    def _new_preset(self) -> None:
        self.preset_name_edit.clear()
        self.preset_phrase_edit.clear()
        self.preset_name_edit.setFocus()

    def _save_preset(self) -> bool:
        try:
            _v3 = self.store.upsert_camera_preset(self.preset_name_edit.text(), self.preset_phrase_edit.text())
        except ValueError as _v0:
            QMessageBox.warning(self, '保存预设', str(_v0))
            return False
        self._reload_lists()
        _v1 = [_v2.name for _v2 in self.store.camera_presets()]
        if _v3.name in _v1:
            self.preset_list.setCurrentRow(_v1.index(_v3.name))
        return True

    def _delete_preset(self) -> bool:
        _v0 = self.preset_name_edit.text().strip()
        if not self.store.delete_camera_preset(_v0):
            QMessageBox.information(self, '删除预设', '内置运镜预设不可删除。')
            return False
        self._reload_lists()
        return True

def open_template_store(ctx) -> pt.TemplateStore:
    return pt.TemplateStore(ctx.dirs.config_dir / 'prompt_templates.json')
