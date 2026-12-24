#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import threading
import qtawesome as qta
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import QCheckBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget
from flow_studio.services import gdrive_upload
from flow_studio.ui.ui_drop import enable_drop
from flow_studio.ui.ui_widgets import CollapsibleGroupBox, PersistentSplitter, WideComboBox, safe_emit, style_button

class DriveUploadWorker(QThread):
    upload_line = Signal(str)
    upload_done = Signal(dict)
    progress_detail = Signal(dict)
    batch_progress = Signal(dict)

    def __init__(self, drive_users, uploader, user_id: str, sources: list[str], target: str, *, recursive: bool=True, parent=None) -> None:
        super().__init__(parent)
        self._drive_users = drive_users
        self._uploader = uploader
        self._user_id = user_id
        self._sources = list(sources)
        self._target = target
        self._recursive = recursive
        self._cancel_event = threading.Event()

    def request_cancel(self) -> None:
        self._cancel_event.set()

    @property
    def is_cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def run(self) -> None:
        try:
            _v1 = self._drive_users.build_service(self._user_id)
            _v2 = self._uploader.upload_batch(_v1, self._user_id, self._sources, self._target, recursive=self._recursive, cancel_event=self._cancel_event, on_progress_detail=lambda d: safe_emit(self.progress_detail, d), on_batch_progress=lambda d: safe_emit(self.batch_progress, d), on_file_done=lambda r: safe_emit(self.upload_line, f"{('✓' if r['ok'] else '⏹' if r['action'] == 'cancelled' else '✗')} {r['action']} {r['path']}" + (f"\n    链接：{r['link']}" if r.get('link') else '') + (f"（{r.get('error', '')[:80]}）" if not r['ok'] and r.get('error') else '')))
            safe_emit(self.upload_done, _v2)
        except Exception as _v0:
            safe_emit(self.upload_line, f'上传失败：{_v0}')
            safe_emit(self.upload_done, {})

class DrivePanel(QWidget):
    upload_done = Signal(dict)
    auth_done = Signal(dict)
    upload_line = Signal(str)
    progress_detail = Signal(dict)
    batch_progress = Signal(dict)

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self._init_ui(ctx)

    def _init_ui(self, ctx):
        from PySide6.QtWidgets import QSizePolicy
        from flow_studio.ui.ui_widgets import page_layout
        _v3 = page_layout(self)
        _v1 = QLabel('把本地目录批量增量上传到 Google Drive：已传且未变化的文件自动跳过，支持多用户授权与断点续传。')
        _v1.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        _v3.addWidget(_v1)
        _v4 = PersistentSplitter(self.ctx.config, 'ui.drive_page_splitter_sizes', [150, 250, 250, 150])
        self._collapsible_groups = [self._build_account_group(), self._build_task_group(), self._build_queue_group(), self._build_log_group()]
        for _v2 in self._collapsible_groups:
            _v2.sync_children_visibility()
            _v4.addWidget(_v2)
        for _v0 in range(_v4.count()):
            _v4.setStretchFactor(_v0, 1 if _v0 >= 2 else 0)
        _v4.finish()
        self.splitter = _v4
        _v3.addWidget(_v4, stretch=1)
        self._collapsed_spacer = QWidget()
        self._collapsed_spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        _v3.addWidget(self._collapsed_spacer, stretch=1)
        for _v2 in self._collapsible_groups:
            _v2.toggled.connect(self._sync_collapsed_layout)
        self._sync_collapsed_layout()
        self.upload_done.connect(self._on_upload_done)
        self.auth_done.connect(self._on_auth_done)
        self.upload_line.connect(self._append_log)
        self._upload_worker: DriveUploadWorker | None = None
        self.progress_detail.connect(self._on_progress_detail)
        self.batch_progress.connect(self._on_batch_progress)
        self._last_links: list[str] = []
        self._authorizing = False
        self._uploading = False
        self._pending_uploads: list[list[str]] = []
        self.refresh_users()

    def _sync_collapsed_layout(self, *_args) -> None:
        _v0 = all((_v2.collapsed for _v2 in self._collapsible_groups))
        self._collapsed_spacer.setVisible(_v0)
        _v4 = self.layout()
        if _v4 is not None:
            _v4.setStretchFactor(self.splitter, 0 if _v0 else 1)
            _v4.setStretchFactor(self._collapsed_spacer, 1 if _v0 else 0)
            self.splitter.refresh()
            self.splitter.updateGeometry()
            _v4.invalidate()
            _v4.activate()
        if not _v0:
            _v9 = max(self.splitter.height(), self.height() - 60, 400)
            _v1 = [_v2.header_height() if _v2.collapsed else 0 for _v2 in self._collapsible_groups]
            _v5 = [_v3 for _v3, _v2 in enumerate(self._collapsible_groups) if not _v2.collapsed]
            _v7 = max(120, _v9 - sum(_v1))
            _v6 = max(120, _v7 // max(1, len(_v5)))
            _v8 = [_v1[_v3] if _v2.collapsed else _v6 for _v3, _v2 in enumerate(self._collapsible_groups)]
            self.splitter.setSizes(_v8)

    def _build_account_group(self) -> QGroupBox:
        from PySide6.QtWidgets import QHeaderView
        _v0 = CollapsibleGroupBox('账号授权（多用户 · OAuth 客户端 JSON）', self.ctx.config, 'ui.drive_group_account_collapsed')
        _v5 = QVBoxLayout(_v0)
        _v5.setContentsMargins(8, 8, 8, 8)
        _v5.setSpacing(8)
        self.user_table = QTableWidget(0, 4)
        self.user_table.setHorizontalHeaderLabels(['用户', '客户端 ID', '授权状态', '已上传文件数'])
        _v2 = self.user_table.horizontalHeader()
        _v2.setStretchLastSection(False)
        _v2.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        _v2.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        _v2.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        _v2.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.user_table.setMinimumHeight(88)
        self.user_table.setToolTip('可把 OAuth 客户端 JSON 文件直接拖到这里导入')
        enable_drop(self.user_table, {'file'}, lambda paths, _t, _e: self.import_client_files(paths), extensions={'.json'}, hint='松开导入客户端 JSON', on_reject=self._append_log, viewport=True)
        _v5.addWidget(self.user_table, stretch=1)
        _v6 = QHBoxLayout()
        for _v3, _v4, _v7 in [('fa5s.file-import', '导入客户端 JSON', self._import_client), ('fa5s.key', '授权登录', self._authorize), ('fa5s.trash', '删除用户', self._remove_user), ('fa5s.sync', '刷新状态', self.refresh_users)]:
            _v1 = QPushButton(qta.icon(_v3), _v4)
            _v1.setToolTip({'导入客户端 JSON': '导入 Google Cloud 下载的 OAuth 客户端 JSON，登记一个 Drive 用户', '授权登录': '打开浏览器完成 Google 登录授权（本地回调）', '删除用户': '删除选中用户及其本地 token（不影响云端文件）', '刷新状态': '重新检查各用户授权状态与已上传数'}.get(_v4, _v4))
            _v1.clicked.connect(lambda _checked=False, _slot=_v7: _slot())
            _v6.addWidget(_v1)
        _v6.addStretch()
        _v5.addLayout(_v6)
        return _v0

    def refresh_users(self) -> None:
        _v6 = self.ctx.drive_users.list_users()
        if any((_v5.get('vault_locked') for _v5 in _v6)) and (not getattr(self, '_vault_lock_hinted', False)):
            self._vault_lock_hinted = True
            self._append_log('保险库未解锁：Drive 授权状态暂不可见，请先在账号池解锁保险库再刷新')
        self.user_table.setRowCount(len(_v6))
        for _v4, _v5 in enumerate(_v6):
            _v8 = [_v5['label'], _v5['client_id_masked'], _v5['status'], str(self.ctx.upload_db.count(_v5['id']))]
            for _v0, _v7 in enumerate(_v8):
                _v3 = QTableWidgetItem(_v7)
                _v3.setData(Qt.ItemDataRole.UserRole, _v5['id'])
                self.user_table.setItem(_v4, _v0, _v3)
        _v1 = self.upload_user_combo.currentData() if hasattr(self, 'upload_user_combo') else None
        if hasattr(self, 'upload_user_combo'):
            self.upload_user_combo.clear()
            for _v5 in _v6:
                self.upload_user_combo.addItem(f"{_v5['label']}（{_v5['status']}）", _v5['id'])
            _v2 = self.upload_user_combo.findData(_v1)
            if _v2 >= 0:
                self.upload_user_combo.setCurrentIndex(_v2)

    def _selected_user_id(self) -> str | None:
        _v1 = self.user_table.currentRow()
        if _v1 < 0:
            return None
        _v0 = self.user_table.item(_v1, 0)
        return _v0.data(Qt.ItemDataRole.UserRole) if _v0 else None

    def _import_client(self) -> None:
        _v0, _ = QFileDialog.getOpenFileName(self, '选择 OAuth 客户端 JSON', '', 'JSON (*.json)')
        if _v0:
            self.import_client_files([_v0])

    def import_client_files(self, paths: list[str]) -> int:
        _v0 = 0
        for _v2 in paths:
            try:
                _v3 = self.ctx.drive_users.import_client_json(_v2)
            except gdrive_upload.DriveError as _v1:
                QMessageBox.warning(self, '导入失败', str(_v1))
                continue
            _v0 += 1
            self._append_log(f"已导入用户 {_v3['label']}，请点「授权登录」")
        if _v0:
            self.refresh_users()
        return _v0

    def _authorize(self) -> None:
        if self._authorizing:
            self._append_log('授权进行中，请在浏览器完成登录…')
            return
        user_id = self._selected_user_id()
        if not user_id:
            QMessageBox.information(self, '授权', '先在账号表选中一个用户')
            return
        self._authorizing = True
        self._append_log('正在打开浏览器授权（本地回调），请完成 Google 登录…')
        line_sig, done_sig = (self.upload_line, self.auth_done)

        def run():
            _v1 = {}
            try:
                _v1 = self.ctx.drive_users.authorize(user_id)
                safe_emit(line_sig, f"授权完成：{_v1['status']}")
            except Exception as _v0:
                safe_emit(line_sig, f'授权失败：{_v0}')
            finally:
                safe_emit(done_sig, _v1 or {})
        threading.Thread(target=run, daemon=True, name='gdrive-auth').start()

    def _on_auth_done(self, _result: dict) -> None:
        self._authorizing = False
        self.refresh_users()

    def _remove_user(self) -> None:
        _v0 = self._selected_user_id()
        if _v0 and self.ctx.drive_users.remove_user(_v0):
            if self.ctx.drive_users.vault_locked():
                self._append_log('用户已删除；保险库内残留凭据将在解锁后自动清除')
            self.refresh_users()

    def _build_task_group(self) -> QGroupBox:
        _v1 = CollapsibleGroupBox('上传任务（源目录 → Drive 目标文件夹）', self.ctx.config, 'ui.drive_group_task_collapsed')
        _v6 = QVBoxLayout(_v1)
        _v6.setContentsMargins(8, 8, 8, 8)
        _v6.setSpacing(6)
        _v3 = QFormLayout()
        _v6.addLayout(_v3)
        self.upload_user_combo = WideComboBox()
        _v3.addRow('上传用户', self.upload_user_combo)
        _v9 = QHBoxLayout()
        self.source_list = QListWidget()
        self.source_list.setFixedHeight(108)
        self.source_list.setToolTip('可把文件夹或多个文件直接拖到这里添加（与「添加目录」等效）；文件夹按下方递归选项展开，增量规则不变')
        enable_drop(self.source_list, {'dir', 'file'}, lambda paths, _t, _e: self.add_sources(paths), hint='松开添加源目录/文件', on_reject=self._append_log, viewport=True)
        _v9.addWidget(self.source_list, stretch=1)
        _v8 = QVBoxLayout()
        _v8.setSpacing(6)
        _v8.setContentsMargins(0, 0, 0, 0)
        _v0 = style_button(QPushButton(qta.icon('fa5s.folder-open'), '添加目录'))
        _v0.clicked.connect(self._add_source)
        _v0.setFixedHeight(32)
        _v8.addWidget(_v0)
        _v2 = style_button(QPushButton(qta.icon('fa5s.trash'), '移除选中'))
        _v2.clicked.connect(lambda: self.source_list.takeItem(self.source_list.currentRow()))
        _v2.setFixedHeight(32)
        _v8.addWidget(_v2)
        _v7 = style_button(QPushButton(qta.icon('fa5s.paste'), '粘贴路径'))
        _v7.setToolTip('从剪贴板粘贴本地目录/文件路径（每行一条，自动识别）')
        _v7.clicked.connect(self.paste_sources)
        _v7.setFixedHeight(32)
        _v8.addWidget(_v7)
        _v9.addLayout(_v8)
        _v3.addRow('本地源目录', _v9)
        self.target_edit = QLineEdit()
        self.target_edit.setToolTip('目标位置示例：留空=云端硬盘根目录；交付/2026-12=自动建子目录；也可直接填文件夹 ID')
        self.target_edit.setPlaceholderText('Drive 目标：留空=根目录；填路径如 交付/2026-12 自动建子目录；或填文件夹 ID')
        _v3.addRow('Drive 目标', self.target_edit)
        _v5 = QHBoxLayout()
        self.recursive_check = QCheckBox('递归子目录（保持相对结构）')
        self.recursive_check.setChecked(True)
        _v5.addWidget(self.recursive_check)
        self.hash_check = QCheckBox('sha256 增量校验')
        self.hash_check.setChecked(bool(self.ctx.config.get('gdrive.hash_check', False)))
        _v5.addWidget(self.hash_check)
        self.share_check = QCheckBox('设为知道链接可查看')
        self.share_check.setChecked(bool(self.ctx.config.get('gdrive.share_anyone', False)))
        self.share_check.setToolTip('勾选：上传后自动共享为任何人凭链接可查看；不勾选（默认）：不改权限，只回传链接')
        _v5.addWidget(self.share_check)
        _v5.addWidget(QLabel('文件变化'))
        self.policy_combo = WideComboBox()
        self.policy_combo.addItem('覆盖原文件', 'overwrite')
        self.policy_combo.addItem('传新版本', 'new_version')
        _v4 = self.policy_combo.findData(self.ctx.config.get('gdrive.changed_policy', 'overwrite'))
        if _v4 >= 0:
            self.policy_combo.setCurrentIndex(_v4)
        _v5.addWidget(self.policy_combo)
        _v5.addStretch()
        self.start_btn = style_button(QPushButton(qta.icon('fa5s.cloud-upload-alt'), '开始批量上传'), 'primary')
        self.start_btn.setToolTip('增量上传：已传且未变化的文件跳过，变化的按策略覆盖或传新版')
        self.start_btn.clicked.connect(lambda _checked=False: self._start_upload())
        _v5.addWidget(self.start_btn)
        self.stop_btn = style_button(QPushButton('⏹ 停止上传'))
        self.stop_btn.setEnabled(False)
        self.stop_btn.setToolTip('中途优雅停止当前批量上传并清空待排队批次')
        self.stop_btn.clicked.connect(lambda _checked=False: self.stop_upload())
        _v5.addWidget(self.stop_btn)
        _v3.addRow('选项', _v5)
        _v6.addStretch(1)
        return _v1

    def _add_source(self) -> None:
        _v0 = QFileDialog.getExistingDirectory(self, '选择本地源目录')
        if _v0:
            self.add_sources([_v0])

    def paste_sources(self) -> int:
        from flow_studio.ui.ui_interaction import clipboard_text, parse_clipboard_paths
        _v0 = parse_clipboard_paths(clipboard_text())
        if not _v0:
            self._append_log('剪贴板里没有可识别的本地路径（路径需真实存在）')
            return 0
        return self.add_sources(_v0)

    def add_sources(self, paths: list[str]) -> int:
        import os
        _v1 = {os.path.normcase(_v2) for _v2 in self.source_dirs()}
        _v0 = 0
        for _v3 in paths:
            if os.path.normcase(_v3) not in _v1:
                self.source_list.addItem(_v3)
                _v1.add(os.path.normcase(_v3))
                _v0 += 1
        if _v0:
            self._append_log(f'已添加 {_v0} 个上传源（目录/文件）')
        return _v0

    def source_dirs(self) -> list[str]:
        return [self.source_list.item(_v0).text() for _v0 in range(self.source_list.count())]

    def _start_upload(self, sources=None, user_id=None) -> bool:
        if self._uploading:
            if sources:
                self._pending_uploads.append((user_id or self.upload_user_combo.currentData(), list(sources)))
                self._append_log(f'上传进行中，{len(sources)} 个文件已排队，本批完成后自动上传')
            return False
        user_id = user_id or self.upload_user_combo.currentData()
        if not user_id:
            QMessageBox.information(self, '上传', '先导入并授权一个 Drive 用户')
            return False
        sources = list(sources) if sources else self.source_dirs()
        if not sources:
            QMessageBox.information(self, '上传', '先添加本地源目录')
            return False
        self.ctx.config.set('gdrive.hash_check', self.hash_check.isChecked())
        self.ctx.config.set('gdrive.changed_policy', self.policy_combo.currentData())
        self.ctx.config.set('gdrive.share_anyone', self.share_check.isChecked())
        _v2 = self.ctx.make_uploader(hash_check=self.hash_check.isChecked(), changed_policy=self.policy_combo.currentData(), share_anyone=self.share_check.isChecked())
        _v1 = self.target_edit.text().strip()
        _v0 = self.recursive_check.isChecked()
        self._uploading = True
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._append_log(f"开始上传：{len(sources)} 个源目录 → {_v1 or 'Drive 根目录'}")
        _v3 = DriveUploadWorker(self.ctx.drive_users, _v2, user_id, sources, _v1, recursive=_v0, parent=self)
        _v3.upload_line.connect(self.upload_line.emit)
        _v3.progress_detail.connect(self.progress_detail.emit)
        _v3.batch_progress.connect(self.batch_progress.emit)
        _v3.upload_done.connect(self.upload_done.emit)
        _v3.finished.connect(lambda w=_v3: self._on_worker_finished(w))
        self._upload_worker = _v3
        _v3.start()
        return True

    def stop_upload(self) -> bool:
        _v0 = getattr(self, '_upload_worker', None)
        if _v0 is None or not _v0.isRunning():
            return False
        self._pending_uploads.clear()
        self.stop_btn.setEnabled(False)
        _v0.request_cancel()
        self._append_log('⏹ 正在请求停止上传（当前分片完成后立即中止）…')
        return True

    def _on_worker_finished(self, worker: DriveUploadWorker) -> None:
        if self._upload_worker is worker:
            self._upload_worker = None
        worker.deleteLater()

    def shutdown_worker(self, timeout_ms: int=2000) -> None:
        _v0 = getattr(self, '_upload_worker', None)
        if _v0 is not None and _v0.isRunning():
            _v0.request_cancel()
            _v0.wait(timeout_ms)

    def closeEvent(self, event) -> None:
        self.shutdown_worker(1500)
        super().closeEvent(event)

    def _build_queue_group(self) -> QGroupBox:
        _v2 = CollapsibleGroupBox('上传队列（最近记录）', self.ctx.config, 'ui.drive_group_queue_collapsed')
        _v3 = QVBoxLayout(_v2)
        _v3.setSpacing(4)
        _v3.setContentsMargins(8, 6, 8, 8)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setToolTip('整批总进度（文件数与字节双口径见右侧）')
        _v5 = QHBoxLayout()
        _v5.addWidget(self.progress, stretch=1)
        self.batch_label = QLabel('未开始')
        self.batch_label.setToolTip('整批：已完成文件数/总数 · 已传字节/总字节')
        _v5.addWidget(self.batch_label)
        _v3.addLayout(_v5)
        from flow_studio.ui.ui_widgets import AutoHideLabel
        self.file_label = AutoHideLabel('')
        self.file_label.hide()
        self.file_label.setToolTip('当前文件：已传/总字节 · 百分比 · 速度 · 剩余时间')
        _v3.addWidget(self.file_label)
        _v4 = QHBoxLayout()
        _v4.setSpacing(6)
        _v4.addStretch()
        self.copy_links_btn = QPushButton('复制全部链接')
        self.copy_links_btn.setToolTip('把本次上传回传的全部 Drive 链接复制到剪贴板（一行一条）')
        self.copy_links_btn.clicked.connect(self.copy_all_links)
        _v4.addWidget(self.copy_links_btn)
        self.export_links_btn = QPushButton('导出链接清单')
        self.export_links_btn.setToolTip('导出链接清单为 txt/csv 文件')
        self.export_links_btn.clicked.connect(lambda: self.export_links())
        _v4.addWidget(self.export_links_btn)
        _v3.addLayout(_v4)
        self.recent_table = QTableWidget(0, 6)
        self.recent_table.setMinimumHeight(80)
        self.recent_table.setHorizontalHeaderLabels(['文件', '文件 ID（不是文件夹）', '所在文件夹（双击复制链接）', '文件分享链接（双击复制）', '状态', '上传时间'])
        self.recent_table.cellDoubleClicked.connect(self._copy_recent_link)
        self.recent_table.horizontalHeader().setStretchLastSection(True)
        for _v0, _v1 in [(0, 180), (1, 150), (2, 200), (3, 220), (4, 80)]:
            self.recent_table.setColumnWidth(_v0, _v1)
        from flow_studio.ui.ui_widgets import ensure_table_headers_visible
        ensure_table_headers_visible(self.recent_table)
        _v3.addWidget(self.recent_table, stretch=1)
        return _v2

    def _build_log_group(self) -> QGroupBox:
        _v0 = CollapsibleGroupBox('上传日志', self.ctx.config, 'ui.drive_group_log_collapsed')
        _v1 = QVBoxLayout(_v0)
        _v1.setContentsMargins(8, 6, 8, 8)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(60)
        from flow_studio.ui.ui_widgets import attach_log_copy_button
        attach_log_copy_button(self.log_view)
        _v1.addWidget(self.log_view, stretch=1)
        return _v0

    def _append_log(self, text: str) -> None:
        self.log_view.appendPlainText(text)

    def _on_progress_detail(self, d: dict) -> None:

        def fmt(n):
            for _v0 in ('B', 'KB', 'MB', 'GB'):
                if n < 1024:
                    return f'{n:.1f}{_v0}'
                n /= 1024
            return f'{n:.1f}TB'
        _v0 = str(d.get('path', '')).replace('\\', '/').rsplit('/', 1)[-1]
        self.file_label.setText(f"{_v0}：{fmt(d.get('sent_bytes', 0))}/{fmt(d.get('total_bytes', 0))} ({d.get('fraction', 0) * 100:.0f}%) · {fmt(d.get('speed_bps', 0))}/s · 剩余约 {d.get('eta_sec', 0):.0f}s")

    def _on_batch_progress(self, d: dict) -> None:
        _v0 = max(1, d.get('files_total', 1))
        self.progress.setValue(int(d.get('files_done', 0) * 100 / _v0))
        self.batch_label.setText(f"{d.get('files_done', 0)}/{d.get('files_total', 0)} 文件 · {d.get('bytes_done', 0) / 1048576:.1f}/{d.get('bytes_total', 0) / 1048576:.1f} MB")

    def links_text(self) -> str:
        return '\n'.join(self._last_links)

    def copy_all_links(self) -> None:
        from flow_studio.ui.ui_widgets import copy_text
        if self._last_links:
            copy_text(self.links_text())
            self._append_log(f'已复制 {len(self._last_links)} 条链接')

    def export_links(self, path: str='') -> str:
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, '导出链接清单', 'drive_links.txt', '文本 (*.txt);;CSV (*.csv)')
            if not path:
                return ''
        if path.endswith('.csv'):
            _v0 = 'link\n' + '\n'.join(self._last_links) + '\n'
        else:
            _v0 = '\n'.join(self._last_links) + '\n'
        try:
            with open(path, 'w', encoding='utf-8') as _v2:
                _v2.write(_v0)
        except OSError as _v1:
            QMessageBox.warning(self, '导出链接清单', f'导出失败：{_v1}')
            self._append_log(f'链接清单导出失败：{_v1}')
            return ''
        self._append_log(f'链接清单已导出：{path}')
        return path

    def _copy_recent_link(self, row: int, _col: int) -> None:
        _v0 = self.recent_table.item(row, _col if _col in (2, 3) else 3)
        if _v0 and _v0.text().startswith('http'):
            from flow_studio.ui.ui_widgets import copy_text
            copy_text(_v0.text())
            _v1 = '文件夹链接' if _col == 2 else '文件链接'
            self._append_log(f'已复制{_v1}：{_v0.text()}')

    def _on_upload_done(self, summary: dict) -> None:
        self._uploading = False
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        _v6 = bool(summary.get('stopped')) if summary else False
        if summary:
            self._last_links = list(summary.get('links') or [])
            _v7 = max(1, summary.get('total', 1))
            _v1 = summary.get('uploaded', 0) + summary.get('skipped', 0)
            self.progress.setValue(int(_v1 * 100 / _v7))
            _v5 = '已停止' if _v6 else '完成'
            _v0 = int(summary.get('cancelled', 0) or 0)
            _v2 = f'，取消 {_v0}' if _v0 else ''
            self._append_log(f"{_v5}：成功 {summary.get('uploaded', 0)}，跳过 {summary.get('skipped', 0)}，失败 {summary.get('failed', 0)}{_v2}")
        self.refresh_users()
        self.refresh_recent()
        if not _v6 and self._pending_uploads:
            _v4, _v3 = self._pending_uploads.pop(0)
            self._start_upload(_v3, user_id=_v4)

    def refresh_recent(self) -> None:
        import time as _time
        _v5 = self.ctx.upload_db.list_recent(limit=50)
        self.recent_table.setRowCount(len(_v5))
        for _v3, _v4 in enumerate(_v5):
            _v2 = _v4.get('drive_parent') or ''
            _v1 = 'https://drive.google.com/drive/my-drive' if _v2 == 'root' else f'https://drive.google.com/drive/folders/{_v2}' if _v2 else '—'
            _v7 = [_v4['local_path'], _v4['drive_id'] or '—', _v1, _v4.get('link') or '—', _v4['status'], _time.strftime('%m-%d %H:%M', _time.localtime(_v4['uploaded_at'])) if _v4['uploaded_at'] else '—']
            for _v0, _v6 in enumerate(_v7):
                self.recent_table.setItem(_v3, _v0, QTableWidgetItem(str(_v6)))
