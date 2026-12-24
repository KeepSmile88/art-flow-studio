#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
from pathlib import Path
from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QVBoxLayout
from flow_studio.common import config_port

def _extras(ctx) -> dict[str, bytes]:
    _v1 = {}
    _v0 = Path(ctx.dirs.config_dir)
    for _v2 in ('prompt_templates.json', 'skill_packs/index.json'):
        _v3 = _v0 / _v2
        if _v3.exists():
            _v1[_v2] = _v3.read_bytes()
    return _v1

def _known_keys(ctx) -> set[str]:
    return config_port.default_known_keys(ctx.config.as_dict())

def export_config_dialog(ctx, parent) -> None:
    _v2 = ctx.config.as_dict()
    _v14 = config_port.sections_of(_v2)
    _v3 = QDialog(parent)
    _v3.setWindowTitle('导出配置预设包')
    _v7 = QVBoxLayout(_v3)
    _v7.addWidget(QLabel('选择要导出的配置节（默认全选）：'))
    _v8 = QListWidget()
    for _v13 in _v14:
        _v6 = QListWidgetItem(_v13)
        _v6.setCheckState(_checked())
        _v8.addItem(_v6)
    _v7.addWidget(_v8)
    _v15 = QCheckBox('包含敏感字段（token/凭据）——必须口令加密，慎分享')
    _v7.addWidget(_v15)
    _v0 = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
    _v0.accepted.connect(_v3.accept)
    _v0.rejected.connect(_v3.reject)
    _v7.addWidget(_v0)
    if not _v3.exec():
        return
    _v1 = [_v8.item(_v5).text() for _v5 in range(_v8.count()) if _v8.item(_v5).checkState() == _checked()]
    _v11 = ''
    if _v15.isChecked():
        _v11, _v10 = QInputDialog.getText(parent, '加密口令', '含敏感字段必须口令加密，导入时需同一口令：', QLineEdit.EchoMode.Password)
        if not _v10 or not _v11:
            QMessageBox.warning(parent, '导出取消', '未设口令，不导出敏感字段')
            return
    _v12, _ = QFileDialog.getSaveFileName(parent, '导出配置预设包', 'flow_studio_config.zip', '配置预设包 (*.zip)')
    if not _v12:
        return
    try:
        _v9 = config_port.export_bundle(_v2, _v12, sections=_v1, include_sensitive=_v15.isChecked(), password=_v11, extras=_extras(ctx))
    except Exception as _v4:
        QMessageBox.warning(parent, '导出失败', str(_v4))
        return
    QMessageBox.information(parent, '导出完成', f"已导出节：{', '.join(_v9['sections'])}\n" + ('敏感字段已剔除，可安全分享。' if not _v9['includes_sensitive'] else '含敏感字段且已加密，口令勿与包同发。'))

def _checked():
    from PySide6.QtCore import Qt
    return Qt.CheckState.Checked

def import_config_dialog(ctx, parent, path: str='') -> None:
    if not path:
        path, _ = QFileDialog.getOpenFileName(parent, '导入配置预设包', '', '配置预设包 (*.zip)')
        if not path:
            return
    try:
        _v15, _v10, _v8 = config_port.read_bundle(path)
    except ValueError as _v6:
        if '口令' not in str(_v6):
            QMessageBox.warning(parent, '导入失败', str(_v6))
            return
        _v18, _v17 = QInputDialog.getText(parent, '加密预设包', '输入导出时设置的口令：', QLineEdit.EchoMode.Password)
        if not _v17:
            return
        try:
            _v15, _v10, _v8 = config_port.read_bundle(path, password=_v18)
        except Exception as _v7:
            QMessageBox.warning(parent, '导入失败', str(_v7))
            return
    _v4 = config_port.diff_config(ctx.config.as_dict(), _v10, known_keys=_known_keys(ctx))
    _v14 = [f"预设包版本 v{_v15.get('app_version')}，节：{', '.join(_v15.get('sections') or [])}", f"新增 {len(_v4['added'])} 项，变更 {len(_v4['changed'])} 项，相同 {_v4['same']} 项，未知键跳过 {len(_v4['unknown'])} 项", '']
    for _v11 in _v4['added']:
        _v14.append(f"+ {_v11['key']} = {_v11['value']!r}")
    for _v11 in _v4['changed']:
        _v14.append(f"~ {_v11['key']}: {_v11['from']!r} → {_v11['to']!r}")
    for _v12 in _v4['unknown']:
        _v14.append(f'? {_v12}（未知键，跳过）')
    for _v12 in _v4.get('protected', []):
        _v14.append(f'! {_v12}（受保护键，永不导入：令牌/沙箱根/外发地址只能本地界面配置）')
    for _v12 in _v4.get('null', []):
        _v14.append(f'! {_v12}（null 值，跳过）')
    if _v15.get('includes_sensitive'):
        _v14.append('\n警告：此包含敏感字段（token/凭据），确认来源可信再应用。')
    _v5 = QDialog(parent)
    _v5.setWindowTitle('导入预览：确认后应用')
    _v5.resize(680, 520)
    _v13 = QVBoxLayout(_v5)
    _v22 = QPlainTextEdit('\n'.join(_v14))
    _v22.setReadOnly(True)
    _v13.addWidget(_v22)
    _v2 = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel)
    _v0 = _v2.button(QDialogButtonBox.StandardButton.Apply)
    _v0.setText('应用导入')
    _v0.clicked.connect(_v5.accept)
    _v2.accepted.connect(_v5.accept)
    _v2.rejected.connect(_v5.reject)
    _v13.addWidget(_v2)
    if not _v5.exec():
        return
    _v19 = config_port.apply_config(ctx.config, _v10, known_keys=_known_keys(ctx))
    _v3 = Path(ctx.dirs.config_dir)
    for _v16, _v1 in _v8.items():
        _v21 = config_port.safe_extra_target(_v3, _v16)
        if _v21 is None or len(_v1) > config_port.MAX_BUNDLE_FILE_BYTES:
            continue
        _v21.parent.mkdir(parents=True, exist_ok=True)
        _v21.write_bytes(_v1)
    _v9 = parent.window() if parent is not None and hasattr(parent, 'window') else parent
    if _v9 is not None:
        _v20 = getattr(_v9, '_sync_ui_after_config_import', None)
        if callable(_v20):
            _v20()
        elif getattr(_v9, '_settings_built', False) and hasattr(_v9, '_refill_settings_widgets'):
            _v9._refill_settings_widgets()
    QMessageBox.information(parent, '导入完成', f"已应用 {len(_v19['applied'])} 项，跳过未知 {len(_v19['skipped_unknown'])} 项、受保护 {len(_v19.get('skipped_protected', []))} 项、null {len(_v19.get('skipped_null', []))} 项；部分设置需重启或重新打开页面生效。")
