#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import platform
import threading
from pathlib import Path
from PySide6.QtCore import QThread, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout
from flow_studio.services.dependency_installer import DependencyCancelledError, DependencyInstaller, DependencyIntegrityError, DependencyStatus
from flow_studio.ui.ui_widgets import keep_button_text_visible, safe_emit

class DependencyInstallWorker(QThread):
    status_line = Signal(str)
    item_progress = Signal(str, int)
    item_done = Signal(str, bool, str)
    all_finished = Signal(dict)

    def __init__(self, installer: DependencyInstaller, tasks: list[tuple[str, bool]], parent=None) -> None:
        super().__init__(parent)
        self._installer = installer
        self._tasks = list(tasks)
        self._cancel_event = threading.Event()

    def request_cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        _v9 = 0
        _v4: list[tuple[str, str]] = []
        _v1 = False
        for _v6, _v5 in self._tasks:
            if self._cancel_event.is_set():
                _v1 = True
                break
            try:

                def _on_prog(done: int, total: int, iid: str=_v6) -> None:
                    _v0 = int(done * 100 / total) if total > 0 else 50
                    safe_emit(self.item_progress, iid, max(0, min(100, _v0)))
                _v8 = self._installer.install_or_update(_v6, force_update=_v5, on_status=lambda m: safe_emit(self.status_line, m), on_progress=_on_prog, cancel_event=self._cancel_event)
                safe_emit(self.item_progress, _v6, 100)
                _v0 = _v8.get('action', 'installed')
                _v7 = f"✓ {_v6} {_v0} → {_v8.get('path', '')}"
                safe_emit(self.status_line, _v7)
                safe_emit(self.item_done, _v6, True, _v7)
                _v9 += 1
            except DependencyCancelledError:
                _v1 = True
                safe_emit(self.status_line, f'⏹ 已取消 {_v6} 下载')
                break
            except DependencyIntegrityError as _v2:
                _v3 = str(_v2)
                safe_emit(self.status_line, f'✗ {_v6} 安全/完整性校验失败：{_v3}')
                safe_emit(self.item_done, _v6, False, _v3)
                _v4.append((_v6, _v3))
            except Exception as _v2:
                _v3 = str(_v2)
                safe_emit(self.status_line, f'✗ {_v6} 下载失败：{_v3}')
                safe_emit(self.item_done, _v6, False, _v3)
                _v4.append((_v6, _v3))
        safe_emit(self.all_finished, {'succeeded': _v9, 'failed': _v4, 'cancelled': _v1})

def build_installer_for_ctx(ctx) -> DependencyInstaller:
    _v1 = getattr(ctx, 'dirs', None)
    _v0 = getattr(_v1, 'bin_dir', None) or Path.cwd() / 'bin'
    return DependencyInstaller(bin_dir=_v0)

class DependencyInstallerDialog(QDialog):

    def __init__(self, ctx, parent=None, *, auto_mode_hint: bool=False) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.installer = build_installer_for_ctx(ctx)
        self._worker: DependencyInstallWorker | None = None
        self._statuses: list[DependencyStatus] = []
        self.setWindowTitle('一键安装与更新依赖（运行组件 & 核心模型）')
        self.resize(860, 560)
        self._build_ui(auto_mode_hint=auto_mode_hint)
        self.refresh_status()

    def _build_ui(self, *, auto_mode_hint: bool) -> None:
        _v9 = QVBoxLayout(self)
        _v9.setContentsMargins(14, 14, 14, 14)
        _v9.setSpacing(10)
        _v8 = f"{platform.system()} ({platform.machine() or 'unknown'})"
        _v6 = f'当前系统：{_v8}｜首次装机检测到部分必备运行组件尚未就绪，点击下方「⚡ 一键安装全部缺失项」即可全自动从官方安全源下载、校验完整性并配置到位（无需任何手动操作）。' if auto_mode_hint else f'当前系统：{_v8}（支持 Windows / macOS / Linux 全架构自动匹配）｜统一检测、一键安装与更新 AFS 所需的视频采集/音视频工具及核心视觉模型；所有文件均从官方 HTTPS 源下载，校验 SHA-256 / 完整性通过后才放入目录。'
        _v7 = QLabel(_v6)
        _v7.setWordWrap(True)
        _v9.addWidget(_v7)
        self.summary_label = QLabel('正在检测组件状态…')
        self.summary_label.setStyleSheet('font-weight: 600;')
        _v9.addWidget(self.summary_label)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(['组件名称', '类型', '状态 / 体积', '用途说明', '操作'])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        _v5 = self.table.horizontalHeader()
        _v5.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        _v5.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        _v5.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        _v5.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        _v5.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        _v9.addWidget(self.table, stretch=3)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat('就绪')
        _v9.addWidget(self.progress_bar)
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumHeight(110)
        self.log_box.setPlaceholderText('下载与完整性校验日志将实时显示在此…')
        _v9.addWidget(self.log_box, stretch=1)
        _v1 = QHBoxLayout()
        _v1.setSpacing(8)
        self.install_missing_btn = QPushButton('⚡ 一键安装全部缺失项')
        self.install_missing_btn.clicked.connect(self._on_install_all_missing)
        self.update_bins_btn = QPushButton('🔄 一键更新工具（yt-dlp 等）')
        self.update_bins_btn.clicked.connect(self._on_update_all_binaries)
        self.stop_btn = QPushButton('⏹ 停止下载')
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._on_stop)
        self.open_bin_btn = QPushButton('📂 打开 bin 目录')
        self.open_bin_btn.clicked.connect(self._on_open_bin_dir)
        self.refresh_btn = QPushButton('刷新检测')
        self.refresh_btn.clicked.connect(self.refresh_status)
        for _v0 in (self.install_missing_btn, self.update_bins_btn, self.stop_btn, self.open_bin_btn, self.refresh_btn):
            keep_button_text_visible(_v0)
            _v1.addWidget(_v0)
        _v1.addStretch()
        _v9.addLayout(_v1)
        _v4 = QHBoxLayout()
        self.skip_prompt_check = QCheckBox('启动时若缺少组件不再自动提醒（可随时从「帮助」菜单打开）')
        _v2 = getattr(self.ctx, 'config', None)
        self.skip_prompt_check.setChecked(bool(_v2.get('ui.skip_dep_wizard_prompt', False)) if _v2 is not None else False)
        self.skip_prompt_check.toggled.connect(self._on_skip_prompt_toggled)
        _v4.addWidget(self.skip_prompt_check)
        _v4.addStretch()
        _v3 = QPushButton('关闭')
        keep_button_text_visible(_v3)
        _v3.clicked.connect(self.close)
        _v4.addWidget(_v3)
        _v9.addLayout(_v4)

    def _on_skip_prompt_toggled(self, checked: bool) -> None:
        _v0 = getattr(self.ctx, 'config', None)
        if _v0 is not None:
            _v0.set('ui.skip_dep_wizard_prompt', bool(checked))

    def refresh_status(self) -> None:
        self._statuses = self.installer.inspect_all()
        self.table.setRowCount(len(self._statuses))
        _v5 = 0
        _v6 = 0
        for _v7, _v9 in enumerate(self._statuses):
            _v8 = _v9.spec
            if _v9.installed:
                _v5 += 1
            elif _v8.required:
                _v6 += 1
            _v4 = f'{_v8.name}' + ('（必需）' if _v8.required else '（推荐）')
            self.table.setItem(_v7, 0, QTableWidgetItem(_v4))
            _v1 = '运行工具' if _v8.category == 'binary' else '视觉模型'
            self.table.setItem(_v7, 1, QTableWidgetItem(_v1))
            if _v9.installed:
                _v3 = '已就绪' if _v9.in_app_dir else '已就绪(PATH)'
                _v11 = f'✅ {_v3} · {_v9.size_mb:.1f} MB'
                _v10 = QTableWidgetItem(_v11)
                _v10.setForeground(QColor('#15803d'))
            else:
                _v11 = f'❌ 未安装（约 {_v8.size_hint}）'
                _v10 = QTableWidgetItem(_v11)
                _v10.setForeground(QColor('#b91c1c'))
            _v10.setToolTip(_v9.resolved_path)
            self.table.setItem(_v7, 2, _v10)
            _v2 = QTableWidgetItem(_v8.description)
            _v2.setToolTip(_v8.description)
            self.table.setItem(_v7, 3, _v2)
            if _v9.installed and _v8.can_update:
                _v0 = QPushButton('🔄 更新')
                _v0.clicked.connect(lambda _=False, iid=_v8.id: self._start_tasks([(iid, True)]))
            elif _v9.installed:
                _v0 = QPushButton('已就绪')
                _v0.setEnabled(False)
            else:
                _v0 = QPushButton('⬇ 安装')
                _v0.clicked.connect(lambda _=False, iid=_v8.id: self._start_tasks([(iid, False)]))
            keep_button_text_visible(_v0)
            self.table.setCellWidget(_v7, 4, _v0)
        self.table.resizeRowsToContents()
        _v12 = len(self._statuses)
        if _v6 == 0:
            self.summary_label.setText(f'✅ 全部必需组件已就绪（{_v5}/{_v12} 项，bin：{self.installer.bin_dir}）')
        else:
            self.summary_label.setText(f'⚠️ 尚有 {_v6} 项必需组件未安装（当前就绪 {_v5}/{_v12}），建议立即点击「⚡ 一键安装全部缺失项」')

    def _set_busy(self, busy: bool) -> None:
        self.install_missing_btn.setEnabled(not busy)
        self.update_bins_btn.setEnabled(not busy)
        self.refresh_btn.setEnabled(not busy)
        self.stop_btn.setEnabled(busy)

    def _start_tasks(self, tasks: list[tuple[str, bool]]) -> None:
        if not tasks:
            QMessageBox.information(self, '无需操作', '所有组件均已安装就绪！')
            return
        if self._worker is not None and self._worker.isRunning():
            return
        self._set_busy(True)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat('准备下载…')
        _v0 = DependencyInstallWorker(self.installer, tasks, parent=self)
        _v0.status_line.connect(self._append_log)
        _v0.item_progress.connect(self._on_item_progress)
        _v0.all_finished.connect(self._on_all_finished)
        self._worker = _v0
        _v0.start()

    def _on_install_all_missing(self) -> None:
        _v0 = [(_v1.spec.id, False) for _v1 in self._statuses if not _v1.installed]
        self._start_tasks(_v0)

    def _on_update_all_binaries(self) -> None:
        _v0 = [(_v1.spec.id, True) for _v1 in self._statuses if _v1.spec.can_update]
        self._start_tasks(_v0)

    def _on_stop(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_cancel()
            self._append_log('正在停止下载…')

    def _on_open_bin_dir(self) -> None:
        self.installer.bin_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.installer.bin_dir)))

    def _append_log(self, text: str) -> None:
        self.log_box.appendPlainText(str(text))

    def _on_item_progress(self, item_id: str, pct: int) -> None:
        self.progress_bar.setValue(pct)
        self.progress_bar.setFormat(f'正在处理 {item_id}… {pct}%')

    def _on_all_finished(self, summary: dict) -> None:
        self._set_busy(False)
        self.refresh_status()
        _v2 = summary.get('failed') or []
        _v0 = bool(summary.get('cancelled'))
        _v3 = int(summary.get('succeeded') or 0)
        if _v0:
            self.progress_bar.setFormat('已取消')
            return
        if _v2:
            self.progress_bar.setFormat(f'完成 {_v3} 项，失败 {len(_v2)} 项')
            _v1 = '\n'.join((f'• {iid}：{err}' for iid, err in _v2))
            QMessageBox.warning(self, '部分组件下载或校验失败', f'以下组件未通过完整性校验或下载中断（损坏临时文件已自动清理，未影响已有文件）：\n\n{_v1}\n\n请检查网络/代理后再次点击重试。')
            return
        self.progress_bar.setValue(100)
        self.progress_bar.setFormat('全部校验通过并安装完成')
        QMessageBox.information(self, '安装与校验完成', f'已成功安装/更新 {_v3} 项组件，全部通过官方完整性与安全校验！')

    def closeEvent(self, event) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_cancel()
            self._worker.wait(1500)
        super().closeEvent(event)
