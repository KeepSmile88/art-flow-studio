#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import logging
import re
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFontDatabase, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QTextEdit, QVBoxLayout
from flow_studio.common import app_logging
from flow_studio.ui.ui_widgets import LabeledComboBox, WideComboBox, attach_log_copy_button, copy_text, style_button
MAX_LINES = 5000
SEED_LINES = 2000
POLL_MS = 500
_LEVEL_OPTIONS = [('全部级别', 0), ('DEBUG 及以上', logging.DEBUG), ('INFO 及以上', logging.INFO), ('WARN 及以上', logging.WARNING), ('ERROR 及以上', logging.ERROR)]
_LEVEL_COLORS_LIGHT = {logging.DEBUG: '#8a8a8a', logging.WARNING: '#b26a00', logging.ERROR: '#c0392b', logging.CRITICAL: '#c0392b'}
_LEVEL_COLORS_DARK = {logging.DEBUG: '#9e9e9e', logging.WARNING: '#ffb74d', logging.ERROR: '#ef9a9a', logging.CRITICAL: '#ef9a9a'}
_LEVEL_MARKER_RE = re.compile('\\[(DEBUG|INFO|WARN|WARNING|ERROR|CRITICAL)\\]')

def coalesce_lines(lines, default_level=logging.INFO):
    _v0: list[tuple[int, str]] = []
    for _v2 in lines:
        if _LEVEL_MARKER_RE.search(_v2 or ''):
            _v0.append((app_logging.parse_level(_v2)[0], _v2))
        elif _v0:
            _v1, _v3 = _v0[-1]
            _v0[-1] = (_v1, _v3 + '\n' + _v2)
        else:
            _v0.append((default_level, _v2))
    return _v0

class LogViewerWindow(QDialog):

    def __init__(self, ctx=None, parent=None, log_dir=None):
        super().__init__(parent)
        self.ctx = ctx
        if log_dir is not None:
            self.log_dir = Path(log_dir)
        elif ctx is not None:
            self.log_dir = Path(ctx.dirs.log_dir)
        else:
            self.log_dir = Path.cwd()
        self._entries: list[tuple[int, str]] = []
        self._pending: list[tuple[int, str]] = []
        self._crash_entries: list[tuple[int, str]] = []
        self._mode = 'live'
        self._paused = False
        self._last_seq = 0
        self._seeded = False
        self._init_ui()

    def _on_wrap_toggled(self, checked: bool) -> None:
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth if checked else QPlainTextEdit.LineWrapMode.NoWrap)
        _v0 = getattr(self.ctx, 'config', None) if self.ctx is not None else None
        if _v0 is not None:
            _v0.set('ui.log_wrap', bool(checked))

    def _init_ui(self):
        self.setWindowTitle('查看日志（全局运行日志）')
        self.setWindowFlags(Qt.WindowType.Window)
        self.resize(960, 640)
        _v6 = QVBoxLayout(self)
        _v6.setSpacing(6)
        self.level_combo = LabeledComboBox(_LEVEL_OPTIONS, category='级别', tooltip='只显示该级别及以上日志')
        self.level_combo.changed.connect(lambda _v: self._render())
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText('关键词搜索（高亮，Enter 下一个 / Shift+Enter 上一个）…')
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(lambda _t: self._on_search_changed())
        self.search_edit.returnPressed.connect(lambda: self._find_next())
        self.match_label = QLabel('')
        self.match_only_check = QCheckBox('仅显示匹配')
        self.match_only_check.setToolTip('勾选后只显示含关键词的行（默认全部显示+高亮）')
        self.match_only_check.toggled.connect(lambda _c: self._render())
        _v10 = style_button(QPushButton('上一个'))
        _v10.clicked.connect(lambda: self._find_next(back=True))
        _v8 = style_button(QPushButton('下一个'))
        _v8.clicked.connect(lambda: self._find_next())
        _v11 = QHBoxLayout()
        _v11.setSpacing(6)
        _v11.addWidget(self.level_combo)
        _v11.addWidget(self.search_edit, stretch=1)
        _v11.addWidget(self.match_label)
        _v11.addWidget(self.match_only_check)
        _v11.addWidget(_v10)
        _v11.addWidget(_v8)
        _v6.addLayout(_v11)
        self.autoscroll_check = QCheckBox('自动滚动到底部')
        self.autoscroll_check.setChecked(True)
        self.autoscroll_check.setToolTip('新日志到达时自动滚到底部；手动上翻查看时可关')
        self.wrap_check = QCheckBox('自动折行')
        self.wrap_check.setToolTip('长日志行按窗口宽度自动折行显示（不勾选则横向滚动）')
        _v0 = getattr(self.ctx, 'config', None) if self.ctx is not None else None
        _v1 = bool(_v0.get('ui.log_wrap', True)) if _v0 is not None else True
        self.wrap_check.setChecked(_v1)
        self.wrap_check.toggled.connect(self._on_wrap_toggled)
        self.pause_btn = style_button(QPushButton('暂停'))
        self.pause_btn.setToolTip('暂停实时尾随（新日志暂存不丢，继续时一并显示）')
        self.pause_btn.clicked.connect(lambda: self.toggle_pause())
        _v3 = style_button(QPushButton('清空显示'))
        _v3.setToolTip('只清窗口显示，不删日志文件')
        _v3.clicked.connect(lambda: self.clear_display())
        _v4 = style_button(QPushButton('复制可见日志'))
        _v4.clicked.connect(lambda: self.copy_visible())
        _v5 = style_button(QPushButton('导出…'))
        _v5.setToolTip('把当前可见日志导出为文本文件')
        _v5.clicked.connect(lambda: self._export_dialog())
        _v9 = style_button(QPushButton('打开日志目录'))
        _v9.clicked.connect(lambda: self.open_log_dir())
        _v12 = QHBoxLayout()
        _v12.setSpacing(6)
        _v12.addWidget(self.autoscroll_check)
        _v12.addWidget(self.wrap_check)
        _v12.addStretch()
        for _v2 in (self.pause_btn, _v3, _v4, _v5, _v9):
            _v12.addWidget(_v2)
        _v6.addLayout(_v12)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth if self.wrap_check.isChecked() else QPlainTextEdit.LineWrapMode.NoWrap)
        self.view.setMaximumBlockCount(MAX_LINES)
        _v7 = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        self.view.setFont(_v7)
        attach_log_copy_button(self.view, on_copy=lambda: self.copy_visible())
        _v6.addWidget(self.view, stretch=1)
        self.crash_combo = WideComboBox()
        self.crash_combo.setToolTip('崩溃日志文件（crash_*.log / faulthandler.log）')
        self.crash_view_btn = style_button(QPushButton('查看崩溃日志'))
        self.crash_view_btn.clicked.connect(lambda: self._view_selected_crash())
        self.back_btn = style_button(QPushButton('返回实时日志'), 'primary')
        self.back_btn.setVisible(False)
        self.back_btn.clicked.connect(lambda: self.back_to_live())
        _v13 = QHBoxLayout()
        _v13.setSpacing(6)
        _v13.addWidget(QLabel('崩溃日志'))
        _v13.addWidget(self.crash_combo, stretch=1)
        _v13.addWidget(self.crash_view_btn)
        _v13.addWidget(self.back_btn)
        _v6.addLayout(_v13)
        self.status_label = QLabel('')
        _v6.addWidget(self.status_label)
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._poll)

    @property
    def log_file(self) -> Path:
        return self.log_dir / 'flow_studio.log'

    def refresh(self):
        if not self._seeded:
            self._seed()
        self._refresh_crash_list()
        self._poll()
        self._render()

    def _seed(self):
        _v1 = app_logging.get_ring_buffer()
        self._last_seq = _v1.latest_seq
        _v0 = app_logging.tail_lines(self.log_file, SEED_LINES)
        self._entries = coalesce_lines(_v0)
        self._seeded = True

    def _poll(self):
        _v3 = app_logging.get_ring_buffer()
        _v2 = _v3.snapshot(self._last_seq)
        if not _v2:
            return
        self._last_seq = _v2[-1].seq
        _v1 = [(_v0.levelno, _v0.text) for _v0 in _v2]
        if self._paused or self._mode == 'crash':
            self._pending.extend(_v1)
            self._trim(self._pending)
            self._update_status()
            return
        self._append_live(_v1)

    def _append_live(self, items):
        self._entries.extend(items)
        _v1 = len(self._entries) - MAX_LINES
        if _v1 > 0:
            del self._entries[:_v1]
            self._render()
            return
        _v2 = [_v0 for _v0 in items if self._passes(_v0)]
        if _v2:
            self._insert_lines(_v2)
            self._highlight_search()
        self._maybe_autoscroll()
        self._update_status()

    @staticmethod
    def _trim(items):
        _v0 = len(items) - MAX_LINES
        if _v0 > 0:
            del items[:_v0]

    def _min_level(self) -> int:
        _v0 = self.level_combo.combo.currentData()
        return int(_v0 or 0)

    def _keyword(self) -> str:
        return self.search_edit.text().strip()

    def _passes(self, item) -> bool:
        _v1, _v2 = item
        if _v1 < self._min_level():
            return False
        if self.match_only_check.isChecked():
            _v0 = self._keyword()
            if _v0 and _v0.lower() not in _v2.lower():
                return False
        return True

    def _current_entries(self):
        return self._crash_entries if self._mode == 'crash' else self._entries

    def visible_entries(self):
        return [_v0 for _v0 in self._current_entries() if self._passes(_v0)]

    def visible_text(self) -> str:
        return '\n'.join((text for _lv, text in self.visible_entries()))

    def _level_color(self, levelno):
        _v1 = self.view.palette()
        _v0 = _v1.base().color().lightness() < 128
        _v2 = _LEVEL_COLORS_DARK if _v0 else _LEVEL_COLORS_LIGHT
        for _v3 in (logging.CRITICAL, logging.ERROR, logging.WARNING, logging.DEBUG):
            if levelno >= _v3 and _v3 in _v2:
                if _v3 == logging.DEBUG and levelno >= logging.INFO:
                    continue
                return QColor(_v2[_v3])
        return None

    def _insert_lines(self, items, cursor=None):
        cursor = cursor or self.view.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        for _v2, _v3 in items:
            _v1 = QTextCharFormat()
            _v0 = self._level_color(_v2)
            if _v0 is not None:
                _v1.setForeground(_v0)
            if cursor.position() > 0:
                cursor.insertText('\n', _v1)
            cursor.insertText(_v3, _v1)

    def _render(self):
        self.view.clear()
        _v0 = self.visible_entries()
        if _v0:
            self._insert_lines(_v0)
        self._highlight_search()
        self._maybe_autoscroll(force=True)
        self._update_status()

    def _maybe_autoscroll(self, force=False):
        if force or self.autoscroll_check.isChecked():
            _v0 = self.view.verticalScrollBar()
            _v0.setValue(_v0.maximum())

    def _update_status(self):
        _v3 = len(self.visible_entries())
        _v2 = len(self._current_entries())
        if self._mode == 'crash':
            _v1 = f'崩溃日志 {self._crash_name}'
        else:
            _v1 = f'实时尾随 {self.log_file}'
        _v0 = ''
        if self._paused:
            _v0 = f' · 已暂停，待显示 {len(self._pending)} 行'
        elif self._pending:
            _v0 = f' · 待显示 {len(self._pending)} 行'
        self.status_label.setText(f'显示 {_v3} / 共 {_v2} 行（上限 {MAX_LINES}）· {_v1}{_v0}')

    def _on_search_changed(self):
        if self.match_only_check.isChecked():
            self._render()
        else:
            self._highlight_search()

    def _highlight_search(self):
        _v4 = self._keyword()
        _v6 = []
        _v0 = 0
        if _v4:
            _v2 = self.view.document()
            _v1 = QTextCursor(_v2)
            _v3 = QTextCharFormat()
            _v3.setBackground(QColor('#ffe082'))
            _v3.setForeground(QColor('#212121'))
            while True:
                _v1 = _v2.find(_v4, _v1)
                if _v1.isNull():
                    break
                _v0 += 1
                _v5 = QTextEdit.ExtraSelection()
                _v5.cursor = _v1
                _v5.format = _v3
                _v6.append(_v5)
                if _v0 >= 2000:
                    break
        self.view.setExtraSelections(_v6)
        self.match_label.setText(f'{_v0} 处匹配' if _v4 else '')

    def _find_next(self, back=False):
        _v2 = self._keyword()
        if not _v2:
            return
        from PySide6.QtGui import QTextDocument
        _v1 = QTextDocument.FindFlag(0)
        if back:
            _v1 |= QTextDocument.FindFlag.FindBackward
        if not self.view.find(_v2, _v1):
            _v0 = self.view.textCursor()
            _v0.movePosition(QTextCursor.MoveOperation.End if back else QTextCursor.MoveOperation.Start)
            self.view.setTextCursor(_v0)
            self.view.find(_v2, _v1)

    def toggle_pause(self):
        self._paused = not self._paused
        self.pause_btn.setText('继续' if self._paused else '暂停')
        if not self._paused and self._mode == 'live' and self._pending:
            _v0, self._pending = (self._pending, [])
            self._append_live(_v0)
        self._update_status()

    @property
    def paused(self) -> bool:
        return self._paused

    def clear_display(self):
        if self._mode == 'crash':
            self._crash_entries = []
        else:
            self._entries = []
            self._pending = []
        self._render()

    def copy_visible(self) -> bool:
        return copy_text(self.visible_text())

    def export_to(self, path) -> Path:
        path = Path(path)
        path.write_text(self.visible_text() + '\n', encoding='utf-8')
        return path

    def _export_dialog(self):
        from datetime import datetime
        _v0 = f'flow_studio_log_{datetime.now():%Y%m%d_%H%M%S}.log'
        _v2, _ = QFileDialog.getSaveFileName(self, '导出可见日志', _v0, '日志文件 (*.log *.txt);;全部文件 (*)')
        if _v2:
            try:
                self.export_to(_v2)
            except OSError as _v1:
                QMessageBox.warning(self, '导出可见日志', f'导出失败：{_v1}')
                return
            self.status_label.setText(f'已导出到 {_v2}')

    def open_log_dir(self):
        self.log_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.log_dir)))
    _crash_name = ''

    def _refresh_crash_list(self):
        _v1 = app_logging.list_crash_files(self.log_dir)
        _v0 = self.crash_combo.currentData()
        self.crash_combo.clear()
        if not _v1:
            self.crash_combo.addItem('（无崩溃日志）', '')
            self.crash_view_btn.setEnabled(False)
            return
        for _v3 in _v1:
            self.crash_combo.addItem(_v3.name, str(_v3))
        self.crash_view_btn.setEnabled(True)
        if _v0:
            _v2 = self.crash_combo.findData(_v0)
            if _v2 >= 0:
                self.crash_combo.setCurrentIndex(_v2)
        self.crash_combo.refresh_item_tooltips()

    def view_crash_file(self, path):
        path = Path(path)
        _v0 = app_logging.tail_lines(path, MAX_LINES)
        self._crash_entries = coalesce_lines(_v0, default_level=logging.ERROR)
        self._crash_name = path.name
        self._mode = 'crash'
        self.back_btn.setVisible(True)
        self._render()

    def _view_selected_crash(self):
        _v0 = self.crash_combo.currentData()
        if _v0:
            self.view_crash_file(_v0)

    def back_to_live(self):
        self._mode = 'live'
        self.back_btn.setVisible(False)
        if self._pending and (not self._paused):
            _v0, self._pending = (self._pending, [])
            self._entries.extend(_v0)
            self._trim(self._entries)
        self._refresh_crash_list()
        self._render()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self._timer.start()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def closeEvent(self, event):
        self._timer.stop()
        if self._mode == 'crash':
            self._mode = 'live'
            self.back_btn.setVisible(False)
            if self._pending and (not self._paused):
                _v0, self._pending = (self._pending, [])
                self._entries.extend(_v0)
                self._trim(self._entries)
        super().closeEvent(event)
