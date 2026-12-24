#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import datetime as _dt
import os
from typing import Any
import qtawesome as qta
from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget
from shiboken6 import isValid as shiboken_is_valid
from flow_studio.ui.ui_widgets import style_button
_LIVE_WORKERS: set = set()
AUTO_SYNC_DISABLE_ENV = 'FLOW_STUDIO_DISABLE_BRAIN_QUOTA_AUTOSYNC'

def auto_sync_allowed() -> bool:
    return os.environ.get(AUTO_SYNC_DISABLE_ENV, '').strip().lower() not in ('1', 'true', 'yes', 'on')

def worker_running(worker) -> bool:
    if worker is None:
        return False
    try:
        if not shiboken_is_valid(worker):
            return False
        return bool(worker.isRunning())
    except RuntimeError:
        return False

def shutdown_quota_workers(timeout_ms: int=1500) -> int:
    import time as _time
    _v0 = _time.monotonic() + max(0.0, timeout_ms / 1000.0)
    for _v2 in list(_LIVE_WORKERS):
        if not worker_running(_v2):
            _LIVE_WORKERS.discard(_v2)
            continue
        _v1 = max(1, int((_v0 - _time.monotonic()) * 1000))
        try:
            _v2.wait(_v1)
        except RuntimeError:
            pass
        if not worker_running(_v2):
            _LIVE_WORKERS.discard(_v2)
    return sum((1 for _v2 in list(_LIVE_WORKERS) if worker_running(_v2)))
_SOURCE_LABELS = {'agy_cli': 'agy CLI 实时', 'mcp_reported': 'MCP 实时校准', 'local': '本地日/周账本'}
_SEVERITY_STYLES = {'ok': 'background-color:#1b5e20;color:#ffffff;border:1px solid #0f3d14;border-radius:10px;padding:2px 9px;font-size:12px;font-weight:600;', 'warning': 'background-color:#c75b00;color:#ffffff;border:1px solid #8d3c00;border-radius:10px;padding:2px 9px;font-size:12px;font-weight:600;', 'critical': 'background-color:#b71c1c;color:#ffffff;border:1px solid #7f0000;border-radius:10px;padding:2px 9px;font-size:12px;font-weight:700;'}

class BrainQuotaRefreshWorker(QThread):
    refreshed = Signal(dict)

    def __init__(self, tracker, parent=None):
        super().__init__(None)
        self._tracker = tracker
        _LIVE_WORKERS.add(self)
        self.finished.connect(self._on_thread_finished)

    def _on_thread_finished(self) -> None:
        _LIVE_WORKERS.discard(self)
        self.deleteLater()

    def run(self) -> None:
        try:
            _v1 = self._tracker.refresh_from_cli(timeout_sec=8.0)
        except Exception as _v0:
            _v1 = self._tracker.snapshot()
            _v1['last_cli_error'] = str(_v0)
        self.refreshed.emit(_v1)

class BrainQuotaDialog(QDialog):

    def __init__(self, tracker, parent=None):
        super().__init__(parent)
        self._tracker = tracker
        self._worker: BrainQuotaRefreshWorker | None = None
        self._init_ui()
        self.render_snapshot(self._tracker.snapshot())

    def _init_ui(self) -> None:
        self.setWindowTitle('Antigravity 大脑模型额度监控（5小时/日 · 周 · 重置时间）')
        self.resize(980, 520)
        _v5 = QVBoxLayout(self)
        _v5.setContentsMargins(12, 12, 12, 12)
        _v5.setSpacing(10)
        _v7 = QHBoxLayout()
        _v7.setSpacing(6)
        _v7.addWidget(QLabel('官方 agy CLI:'))
        self.agy_edit = QLineEdit()
        self.agy_edit.setPlaceholderText('默认自动检测 %USERPROFILE%\\.gemini\\bin（未检测到时再点「浏览…」手动选择）')
        _v7.addWidget(self.agy_edit, stretch=1)
        _v4 = style_button(QPushButton('浏览…'))
        _v4.clicked.connect(self._pick_agy_exe)
        _v7.addWidget(_v4)
        _v6 = style_button(QPushButton('保存路径'))
        _v6.clicked.connect(self._save_agy_exe)
        _v7.addWidget(_v6)
        _v7.addWidget(QLabel('自动刷新:'))
        self.interval_combo = QComboBox()
        self.interval_combo.addItem('每 5 分钟', 5)
        self.interval_combo.addItem('每 10 分钟', 10)
        self.interval_combo.addItem('仅手动', 0)
        self.interval_combo.currentIndexChanged.connect(self._on_interval_changed)
        _v7.addWidget(self.interval_combo)
        self.sync_btn = style_button(QPushButton(qta.icon('fa5s.sync-alt'), '立即拉取 agy 额度'), 'primary')
        self.sync_btn.clicked.connect(self._refresh_from_cli_async)
        _v7.addWidget(self.sync_btn)
        _v5.addLayout(_v7)
        self.status_lbl = QLabel('')
        self.status_lbl.setProperty('role', 'hint')
        _v5.addWidget(self.status_lbl)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(['模型', '5小时/日剩余', '5小时/日重置时间', '周额度剩余', '周重置时间', '本地计数（日/周）', '数据来源'])
        _v3 = self.table.horizontalHeader()
        _v3.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        _v3.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        _v3.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        _v3.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        _v3.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        _v3.setSectionResizeMode(5, QHeaderView.ResizeMode.Interactive)
        _v3.setSectionResizeMode(6, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(0, 128)
        self.table.setColumnWidth(2, 168)
        self.table.setColumnWidth(4, 168)
        self.table.setColumnWidth(5, 118)
        self.table.setColumnWidth(6, 108)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        _v5.addWidget(self.table, stretch=1)
        _v1 = QFrame()
        _v1.setFrameShape(QFrame.Shape.StyledPanel)
        _v2 = QHBoxLayout(_v1)
        _v2.setContentsMargins(10, 8, 10, 8)
        _v2.setSpacing(8)
        _v2.addWidget(QLabel('校准模型:'))
        self.model_combo = QComboBox()
        self.model_combo.setMinimumWidth(130)
        _v2.addWidget(self.model_combo)
        _v2.addWidget(QLabel('日剩余%:'))
        self.day_pct_spin = QDoubleSpinBox()
        self.day_pct_spin.setRange(0.0, 100.0)
        self.day_pct_spin.setDecimals(1)
        self.day_pct_spin.setValue(100.0)
        self.day_pct_spin.setSuffix('%')
        _v2.addWidget(self.day_pct_spin)
        _v2.addWidget(QLabel('周剩余%:'))
        self.week_pct_spin = QDoubleSpinBox()
        self.week_pct_spin.setRange(0.0, 100.0)
        self.week_pct_spin.setDecimals(1)
        self.week_pct_spin.setValue(100.0)
        self.week_pct_spin.setSuffix('%')
        _v2.addWidget(self.week_pct_spin)
        _v2.addWidget(QLabel('日上限:'))
        self.day_lim_spin = QSpinBox()
        self.day_lim_spin.setRange(1, 100000)
        self.day_lim_spin.setValue(100)
        _v2.addWidget(self.day_lim_spin)
        _v2.addWidget(QLabel('周上限:'))
        self.week_lim_spin = QSpinBox()
        self.week_lim_spin.setRange(1, 500000)
        self.week_lim_spin.setValue(500)
        _v2.addWidget(self.week_lim_spin)
        _v0 = style_button(QPushButton('应用校准'), 'primary')
        _v0.clicked.connect(self._apply_manual_calibration)
        _v2.addWidget(_v0)
        _v5.addWidget(_v1)
        self.model_combo.currentIndexChanged.connect(self._sync_spin_from_selected)

    def _pick_agy_exe(self) -> None:
        from flow_studio.core.brain_quota_tracker import default_agy_bin_dir
        _v1 = str(default_agy_bin_dir()) if default_agy_bin_dir().is_dir() else ''
        _v0, _ = QFileDialog.getOpenFileName(self, '选择官方 agy 可执行文件', _v1, 'agy CLI (agy.exe agy.cmd agy.bat agy);;所有文件 (*.*)')
        if _v0:
            self.agy_edit.setText(_v0)

    def _save_agy_exe(self) -> None:
        try:
            self._tracker.set_agy_executable(self.agy_edit.text().strip())
            self.status_lbl.setText('已保存 agy CLI 路径，可点击「立即拉取 agy 额度」测试同步。')
        except ValueError as _v0:
            QMessageBox.warning(self, '路径校验失败', str(_v0))

    def _on_interval_changed(self) -> None:
        _v1 = int(self.interval_combo.currentData() or 0)
        try:
            self._tracker.set_auto_refresh_minutes(_v1)
            _v0 = f'每 {_v1} 分钟后台自动同步一次' if _v1 > 0 else '已切换为仅手动刷新'
            self.status_lbl.setText(f'自动刷新频率已更新：{_v0}。')
        except ValueError:
            pass

    def _refresh_from_cli_async(self) -> None:
        if worker_running(self._worker):
            return
        self.sync_btn.setEnabled(False)
        self.status_lbl.setText('正在后台调用官方 agy usage --json 同步各模型日/周额度…')
        _v0 = BrainQuotaRefreshWorker(self._tracker, parent=self)
        _v0.refreshed.connect(self._on_cli_refreshed)
        self._worker = _v0
        _v0.start()

    def _on_cli_refreshed(self, snap: dict) -> None:
        self._worker = None
        self.sync_btn.setEnabled(True)
        self.render_snapshot(snap)

    def _sync_spin_from_selected(self) -> None:
        _v1 = self.model_combo.currentData()
        _v2 = self._tracker.snapshot()
        for _v0 in _v2.get('models') or []:
            if _v0['model_id'] == _v1:
                self.day_pct_spin.setValue(float(_v0['daily_remaining_pct']))
                self.week_pct_spin.setValue(float(_v0['weekly_remaining_pct']))
                self.day_lim_spin.setValue(int(_v0['daily_limit']))
                self.week_lim_spin.setValue(int(_v0['weekly_limit']))
                break

    def _apply_manual_calibration(self) -> None:
        _v0 = str(self.model_combo.currentData() or 'gemini-pro')
        _v1 = self._tracker.record_usage(model=_v0, used_delta=0, daily_remaining_pct=float(self.day_pct_spin.value()), weekly_remaining_pct=float(self.week_pct_spin.value()), daily_limit=int(self.day_lim_spin.value()), weekly_limit=int(self.week_lim_spin.value()), source='mcp_reported')
        self.render_snapshot(_v1)
        self.status_lbl.setText(f'已更新模型 {_v0} 的日/周额度基准。')

    def _make_bar(self, pct: float) -> QProgressBar:
        _v0 = QProgressBar()
        _v0.setRange(0, 100)
        _v0.setValue(int(round(pct)))
        _v0.setFormat(f'{pct:.1f}%')
        _v0.setTextVisible(True)
        _v0.setFixedHeight(20)
        _v1 = '#1b5e20' if pct >= 40.0 else '#c75b00' if pct >= 15.0 else '#b71c1c'
        _v2 = '#ffffff' if pct >= 50.0 else '#111827'
        _v0.setStyleSheet(f'QProgressBar{{border:1px solid #9ca3af;border-radius:4px;text-align:center;background-color:#e5e7eb;color:{_v2};font-size:11px;font-weight:700;}}QProgressBar::chunk{{background-color:{_v1};border-radius:3px;}}')
        return _v0

    def render_snapshot(self, snap: dict[str, Any]) -> None:
        _v14 = str(snap.get('agy_executable') or snap.get('detected_agy_executable') or '')
        self.agy_edit.setText(_v14)
        _v7 = int(snap.get('auto_refresh_minutes', 5))
        self.interval_combo.blockSignals(True)
        _v6 = self.interval_combo.findData(_v7)
        if _v6 >= 0:
            self.interval_combo.setCurrentIndex(_v6)
        self.interval_combo.blockSignals(False)
        _v10 = list(snap.get('models') or [])
        _v17 = float(snap.get('last_cli_sync_at') or 0.0)
        _v18 = _dt.datetime.fromtimestamp(_v17).strftime('%H:%M:%S') if _v17 > 0 else '尚未同步'
        _v3 = str(snap.get('last_cli_error') or '').strip()
        _v4 = f"周期：日 {snap.get('day_key')} / 周 {snap.get('week_key')} · 当前活跃模型：{snap.get('active_label')} · 最近 CLI 同步：{_v18}"
        if _v3:
            _v4 += f' · 提示：{_v3}'
        self.status_lbl.setText(_v4)
        _v11 = self.model_combo.currentData()
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        for _v8 in _v10:
            self.model_combo.addItem(_v8['label'], _v8['model_id'])
        _v5 = self.model_combo.findData(_v11 or snap.get('active_model'))
        if _v5 >= 0:
            self.model_combo.setCurrentIndex(_v5)
        self.model_combo.blockSignals(False)
        self.table.setRowCount(len(_v10))
        for _v12, _v8 in enumerate(_v10):
            _v16 = '★ ' if _v8['model_id'] == snap.get('active_model') else ''
            _v9 = f"{_v16}{_v8['label']}"
            _v2 = str(_v8.get('daily_reset_hint') or '—')
            _v20 = str(_v8.get('weekly_reset_hint') or '—')
            _v0 = f"{_v8['daily_used']}/{_v8['daily_limit']} · {_v8['weekly_used']}/{_v8['weekly_limit']}"
            _v15 = _SOURCE_LABELS.get(str(_v8.get('source') or 'local'), str(_v8.get('source')))
            _v13 = f"模型：{_v8['label']} ({_v8['model_id']})\n5小时/日剩余：{_v8['daily_remaining_pct']:.1f}%（重置时间：{_v2}）\n周额度剩余：{_v8['weekly_remaining_pct']:.1f}%（重置时间：{_v20}）\n本地计数：日 {_v8['daily_used']}/{_v8['daily_limit']} · 周 {_v8['weekly_used']}/{_v8['weekly_limit']}\n数据来源：{_v15}"

            def _cell(text: str, tip: str) -> QTableWidgetItem:
                _v0 = QTableWidgetItem(text)
                _v0.setToolTip(tip)
                return _v0
            self.table.setItem(_v12, 0, _cell(_v9, _v13))
            _v1 = self._make_bar(float(_v8['daily_remaining_pct']))
            _v1.setToolTip(f"5小时/日剩余：{_v8['daily_remaining_pct']:.1f}%\n重置时间：{_v2}")
            self.table.setCellWidget(_v12, 1, _v1)
            self.table.setItem(_v12, 2, _cell(_v2, f'5小时/日重置时间：{_v2}\n\n{_v13}'))
            _v19 = self._make_bar(float(_v8['weekly_remaining_pct']))
            _v19.setToolTip(f"周额度剩余：{_v8['weekly_remaining_pct']:.1f}%\n重置时间：{_v20}")
            self.table.setCellWidget(_v12, 3, _v19)
            self.table.setItem(_v12, 4, _cell(_v20, f'周重置时间：{_v20}\n\n{_v13}'))
            self.table.setItem(_v12, 5, _cell(_v0, f'本地计数：{_v0}\n\n{_v13}'))
            self.table.setItem(_v12, 6, _cell(_v15, f'数据来源：{_v15}\n\n{_v13}'))
        self._sync_spin_from_selected()

class BrainQuotaBar(QFrame):

    def __init__(self, ctx, parent: QWidget | None=None, *, only_when_brain_active: bool=False):
        super().__init__(parent)
        self.ctx = ctx
        self._only_when_brain_active = bool(only_when_brain_active)
        self._worker: BrainQuotaRefreshWorker | None = None
        self._pill_labels: dict[str, QLabel] = {}
        self._init_ui()
        self.refresh_display()

    def _tracker(self):
        _v0 = getattr(self.ctx, 'engine', None)
        _v1 = getattr(_v0, 'brain_quota', None) if _v0 is not None else None
        return _v1() if callable(_v1) else None

    def _init_ui(self) -> None:
        self.setFrameShape(QFrame.Shape.NoFrame)
        _v0 = QHBoxLayout(self)
        _v0.setContentsMargins(6, 3, 6, 3)
        _v0.setSpacing(6)
        self.title_lbl = QLabel('🧠 Antigravity 额度:')
        self.title_lbl.setStyleSheet('font-weight:600;font-size:12px;')
        _v0.addWidget(self.title_lbl)
        self.pills_host = QHBoxLayout()
        self.pills_host.setContentsMargins(0, 0, 0, 0)
        self.pills_host.setSpacing(5)
        _v0.addLayout(self.pills_host)
        _v0.addStretch(1)
        self.refresh_btn = style_button(QPushButton(qta.icon('fa5s.sync-alt'), '刷新'))
        self.refresh_btn.setToolTip('后台调用官方 agy usage --json 同步各模型日/周剩余额度')
        self.refresh_btn.clicked.connect(self.refresh_from_cli_async)
        _v0.addWidget(self.refresh_btn)
        self.detail_btn = style_button(QPushButton('额度详情/校准'))
        self.detail_btn.setToolTip('查看全部 Antigravity 模型日/周额度进度条并支持校准')
        self.detail_btn.clicked.connect(self.open_detail_dialog)
        _v0.addWidget(self.detail_btn)
        self._timer = QTimer(self)
        self._timer.setInterval(5000)
        self._timer.timeout.connect(self.refresh_display)
        self._timer.start()

    def _is_brain_automation_active(self) -> bool:
        _v0 = getattr(self.ctx, 'config', None)
        if _v0 is None:
            return True
        _v1 = str(_v0.get('mcp.mode', 'collab') or 'collab').strip().lower()
        return _v1 in ('brain', 'collab')

    def refresh_display(self) -> None:
        _v1 = self._tracker()
        if _v1 is None:
            self.setVisible(False)
            return
        if self._only_when_brain_active and (not self._is_brain_automation_active()):
            self.setVisible(False)
            return
        self.setVisible(True)
        _v0 = _v1.snapshot()
        self._render_snapshot(_v0)
        if auto_sync_allowed() and _v0.get('detected_agy_executable') and _v1.should_auto_refresh():
            self.refresh_from_cli_async()

    def _render_snapshot(self, snap: dict[str, Any]) -> None:
        _v5 = list(snap.get('models') or [])
        _v0 = str(snap.get('active_model') or '')
        for _v3 in _v5:
            _v4 = _v3['model_id']
            _v2 = self._pill_labels.get(_v4)
            if _v2 is None:
                _v2 = QLabel()
                _v2.setCursor(Qt.CursorShape.PointingHandCursor)
                self._pill_labels[_v4] = _v2
                self.pills_host.addWidget(_v2)
            _v1 = int(round(float(_v3['daily_remaining_pct'])))
            _v10 = int(round(float(_v3['weekly_remaining_pct'])))
            _v8 = '★' if _v4 == _v0 else ''
            _v2.setText(f"{_v8}{_v3['label']} 日{_v1}% / 周{_v10}%")
            _v6 = str(_v3.get('severity') or 'ok')
            _v2.setStyleSheet(_SEVERITY_STYLES.get(_v6, _SEVERITY_STYLES['ok']))
            _v7 = _SOURCE_LABELS.get(str(_v3.get('source') or 'local'), str(_v3.get('source')))
            _v9 = f"{_v3['label']}（{_v7}）\n日额度：剩余 {_v3['daily_remaining_pct']:.1f}%（已用 {_v3['daily_used']}/{_v3['daily_limit']}）\n周额度：剩余 {_v3['weekly_remaining_pct']:.1f}%（已用 {_v3['weekly_used']}/{_v3['weekly_limit']}）"
            if _v3.get('daily_reset_hint') or _v3.get('weekly_reset_hint'):
                _v9 += f"\n重置提示：日 {_v3.get('daily_reset_hint') or '-'} · 周 {_v3.get('weekly_reset_hint') or '-'}"
            _v2.setToolTip(_v9)

    def refresh_from_cli_async(self) -> None:
        _v0 = self._tracker()
        if _v0 is None or worker_running(self._worker):
            return
        self.refresh_btn.setEnabled(False)
        _v1 = BrainQuotaRefreshWorker(_v0, parent=self)
        _v1.refreshed.connect(self._on_refreshed)
        self._worker = _v1
        _v1.start()

    def _on_refreshed(self, snap: dict) -> None:
        self._worker = None
        self.refresh_btn.setEnabled(True)
        self._render_snapshot(snap)

    def open_detail_dialog(self) -> None:
        _v1 = self._tracker()
        if _v1 is None:
            return
        _v0 = BrainQuotaDialog(_v1, parent=self.window())
        _v0.exec()
        self.refresh_display()
