#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import qtawesome as qta
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout
from flow_studio.services import output_checker as oc
_STATUS_COLORS = {oc.IN_PLACE: '#2e7d32', oc.PENDING: '#ef8f00', oc.MISSING: '#c62828', oc.ABNORMAL: '#ad1457'}
COLUMNS = ['批次', '任务', '平台', '状态', '预期路径', '暂存找到', '大小', '备注']

class OutputCheckDialog(QDialog):

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.report = None
        self._init_ui(ctx, parent)

    def _init_ui(self, ctx, parent=None):
        self.setWindowTitle('产物完整性核查')
        self.resize(980, 560)
        _v6 = QVBoxLayout(self)
        self.summary_label = QLabel('')
        self.summary_label.setWordWrap(True)
        self.summary_label.setToolTip('按台账预期产物路径核查磁盘；只查配置的输出/暂存目录')
        _v6.addWidget(self.summary_label)
        self.batch_label = QLabel('')
        self.batch_label.setWordWrap(True)
        _v6.addWidget(self.batch_label)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        _v3 = self.table.horizontalHeader()
        _v3.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        _v3.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        for _v2, _v10 in [(0, 90), (1, 130), (2, 60), (3, 80), (5, 220), (6, 80), (7, 180)]:
            self.table.setColumnWidth(_v2, _v10)
        from flow_studio.ui.ui_widgets import ensure_table_headers_visible
        ensure_table_headers_visible(self.table)
        _v6.addWidget(self.table, stretch=1)
        _v7 = QHBoxLayout()
        for _v4, _v5, _v9, _v8 in [('fa5s.sync-alt', '重新核查', '重新扫描台账与磁盘', self.refresh), ('fa5s.folder-open', '一键归位待归位', '把暂存目录找到的同名文件移动到预期路径；目标已存在不覆盖，冲突逐项报告', self.relocate), ('fa5s.file-export', '导出 CSV', '导出核查报告 CSV（Excel 可开）', self.export_csv), ('fa5s.copy', '复制报告', '复制文本报告到剪贴板', self.copy_report)]:
            _v0 = QPushButton(qta.icon(_v4), _v5)
            _v0.setToolTip(_v9)
            _v0.clicked.connect(lambda _checked=False, _slot=_v8: _slot())
            _v7.addWidget(_v0)
        _v7.addStretch()
        _v1 = QPushButton('关闭')
        _v1.clicked.connect(self.close)
        _v7.addWidget(_v1)
        _v6.addLayout(_v7)
        self.refresh()

    def refresh(self):
        self.report = self.ctx.engine.check_outputs()
        self._render()
        return self.report

    def _render(self) -> None:
        _v5 = self.report
        self.summary_label.setText(_v5.summary_text())
        _v0 = _v5.by_batch()
        self.batch_label.setText('；'.join((f"{name} {b[oc.IN_PLACE]}/{b['total']}（{b['completion'] * 100:.0f}%）" for name, b in _v0.items())) or '暂无预期产物')
        self.table.setRowCount(len(_v5.items))
        for _v4, _v3 in enumerate(_v5.items):
            _v7 = [_v3.batch_name, _v3.task_id, _v3.platform, _v3.status_label, _v3.expected_path, _v3.found_path, '' if _v3.size < 0 else f'{_v3.size} B', _v3.note]
            for _v1, _v6 in enumerate(_v7):
                _v2 = QTableWidgetItem(str(_v6))
                if _v1 == 3:
                    _v2.setForeground(QColor(_STATUS_COLORS.get(_v3.status, '#000000')))
                if _v1 in (4, 5):
                    _v2.setToolTip(str(_v6))
                self.table.setItem(_v4, _v1, _v2)

    def relocate(self) -> dict:
        if self.report is None:
            self.refresh()
        _v2 = self.ctx.engine.relocate_outputs(self.report)
        _v1, _v3 = (_v2['moved'], _v2['skipped'])
        self.refresh()
        if _v3:
            _v0 = '\n'.join((f"{s['task_id']}：{s['reason']}" for s in _v3[:10]))
            QMessageBox.warning(self, '一键归位', f'已归位 {len(_v1)} 个，跳过 {len(_v3)} 个（冲突不覆盖）：\n{_v0}')
        else:
            QMessageBox.information(self, '一键归位', f'已归位 {len(_v1)} 个产物。')
        return _v2

    def export_csv(self) -> str:
        if self.report is None:
            self.refresh()
        _v2, _ = QFileDialog.getSaveFileName(self, '导出核查报告', 'output_check.csv', 'CSV 文件 (*.csv);;全部文件 (*)')
        if not _v2:
            return ''
        try:
            with open(_v2, 'w', encoding='utf-8-sig', newline='') as _v1:
                _v1.write(self.report.to_csv_text())
        except OSError as _v0:
            QMessageBox.warning(self, '导出核查报告', f'保存失败：{_v0}')
            return ''
        return _v2

    def copy_report(self) -> str:
        if self.report is None:
            self.refresh()
        from flow_studio.ui.ui_widgets import copy_text
        _v0 = self.report.format_text()
        copy_text(_v0)
        return _v0
