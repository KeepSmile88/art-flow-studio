#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import threading
from datetime import date
from pathlib import Path
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout
from flow_studio.services import output_gallery as og
from flow_studio.ui.ui_gallery import gallery_roots
from flow_studio.ui.ui_widgets import safe_emit, style_button

class GalleryStatsWindow(QDialog):
    _scan_done = Signal(object)

    def __init__(self, ctx=None, parent=None, on_jump=None):
        super().__init__(parent)
        self.ctx = ctx
        self.on_jump = on_jump
        self._init_ui()

    def _init_ui(self):
        self.rows: list[og.DirStat] = []
        self.images: list[og.GalleryImage] = []
        self._roots_override: list[str] | None = None
        self._scan_gen = 0
        self._scanning = False
        self._scanned = False
        self.setWindowTitle('产出统计（每目录合格数）')
        self.setWindowFlags(Qt.WindowType.Window)
        self.resize(820, 620)
        _v3 = QVBoxLayout(self)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText('搜索目录路径…')
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(lambda *_: self._render())
        _v4 = style_button(QPushButton('刷新扫描'), 'primary')
        _v4.clicked.connect(lambda: self.refresh())
        _v2 = style_button(QPushButton('导出 CSV'))
        _v2.clicked.connect(self._export_csv)
        _v5 = QHBoxLayout()
        _v5.setSpacing(6)
        _v5.addWidget(_v4)
        _v5.addWidget(self.search_edit, stretch=1)
        _v5.addWidget(_v2)
        _v3.addLayout(_v5)
        self.summary_label = QLabel('尚未扫描')
        _v3.addWidget(self.summary_label)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(['目录', '当前目录合格数', '递归总数', '占比（递归/总计）', '最近日期'])
        self.table.horizontalHeader().setStretchLastSection(False)
        for _v1, _v6 in enumerate((300, 120, 90, 170, 110)):
            self.table.setColumnWidth(_v1, _v6)
        from flow_studio.ui.ui_widgets import ensure_table_headers_visible
        ensure_table_headers_visible(self.table)
        self.table.setSortingEnabled(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.cellDoubleClicked.connect(self._on_double_click)
        _v3.addWidget(self.table, stretch=1)
        _v3.addWidget(QLabel('双击行跳转图库该文件夹组；排除目录（全局设置）递归不计入合格数。'))
        self._scan_done.connect(self._on_scan_done)
        if self.ctx is not None:
            from flow_studio.ui.edge_hide import EdgeHide, set_always_on_top
            _v0 = self.ctx.config
            self.edge_hide = EdgeHide(self, enabled=bool(_v0.get('general.mini_edge_hide', True)))
            set_always_on_top(self, bool(_v0.get('general.mini_always_on_top', False)))

    def roots(self) -> list[str]:
        return self._roots_override or gallery_roots(self.ctx)

    def refresh(self, sync: bool=False) -> None:
        excludes = og.parse_exclude_dirs(self.ctx.config.get('gallery.exclude_dirs', None) if self.ctx is not None else None)
        roots = self.roots()
        self._scan_gen += 1
        gen = self._scan_gen
        self._scanning = True
        if sync:
            self._on_scan_done((gen, og.scan_images(roots, excludes)))
            return
        self.summary_label.setText('扫描中…')
        done = self._scan_done
        threading.Thread(target=lambda: safe_emit(done, (gen, og.scan_images(roots, excludes))), daemon=True, name='gallery-stats-scan').start()

    def load_root(self, root: str) -> None:
        self._roots_override = [root]
        self.refresh(sync=True)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._scanned and (not self._scanning):
            self.refresh()

    def _on_scan_done(self, payload) -> None:
        if isinstance(payload, tuple):
            _v0, _v1 = payload
            if _v0 != self._scan_gen:
                return
        else:
            _v1 = payload
        self._scanning = False
        self._scanned = True
        self.images = list(_v1)
        self.rows = og.dir_stats(self.images)
        self._render()

    def _render(self) -> None:
        _v12 = og.stats(self.images)
        self.summary_label.setText(f"合计：今日 {_v12['today']} 张 · 本月 {_v12['month']} 张 · 总计 {_v12['total']} 张（Flow {_v12['by_platform']['flow']} / Vidu {_v12['by_platform']['vidu']} / GPT {_v12['by_platform']['gpt']} / Arena {_v12['by_platform'].get('arena', 0)} / Muse {_v12['by_platform'].get('muse', 0)} / Gemini {_v12['by_platform'].get('gemini', 0)} / AI Studio {_v12['by_platform'].get('aistudio', 0)} / Claude {_v12['by_platform'].get('claude', 0)} / Codex {_v12['by_platform'].get('codex', 0)} / 未知 {_v12['by_platform']['']}）")
        _v6 = self.search_edit.text().strip().lower()
        _v11 = [_v9 for _v9 in self.rows if not _v6 or _v6 in _v9.rel_dir.lower()]
        _v13 = max(_v12['total'], 1)
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(_v11))
        for _v4, _v10 in enumerate(_v11):
            _v7 = _v10.rel_dir or '（输出根目录）'
            _v3 = _v10.rel_dir.count('/') if _v10.rel_dir else -1
            _v5 = QTableWidgetItem('\u3000' * max(_v3, 0) + _v7)
            _v5.setData(Qt.ItemDataRole.UserRole, _v10.rel_dir)
            self.table.setItem(_v4, 0, _v5)
            for _v2, _v14 in ((1, _v10.current), (2, _v10.recursive)):
                _v1 = QTableWidgetItem()
                _v1.setData(Qt.ItemDataRole.DisplayRole, _v14)
                _v1.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(_v4, _v2, _v1)
            _v0 = QProgressBar()
            _v0.setRange(0, 100)
            _v0.setValue(round(_v10.recursive / _v13 * 100))
            _v0.setFormat(f'{_v10.recursive / _v13:.0%}')
            self.table.setCellWidget(_v4, 3, _v0)
            _v8 = QTableWidgetItem(_v10.latest.isoformat() if _v10.latest else '')
            _v8.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(_v4, 4, _v8)
        self.table.setSortingEnabled(True)
        self.table.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)

    def _on_double_click(self, row: int, _col: int) -> None:
        _v0 = self.table.item(row, 0)
        if _v0 is None or self.on_jump is None:
            return
        self.on_jump(_v0.data(Qt.ItemDataRole.UserRole) or '')

    def _export_csv(self) -> None:
        if not self.rows:
            QMessageBox.information(self, '导出 CSV', '暂无统计数据')
            return
        _v0 = f'产出统计_{date.today().isoformat()}.csv'
        _v2, _ = QFileDialog.getSaveFileName(self, '导出统计 CSV', _v0, 'CSV (*.csv)')
        if _v2:
            try:
                Path(_v2).write_text(og.export_dir_stats_csv(self.rows, og.stats(self.images)), encoding='utf-8-sig')
            except OSError as _v1:
                QMessageBox.warning(self, '导出统计 CSV', f'导出失败：{_v1}')
                return
            self.summary_label.setText(f'已导出统计到 {_v2}')
