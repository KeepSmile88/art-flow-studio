#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import json
import logging
from pathlib import Path
_log = logging.getLogger('flow_studio.ui_pool_page')
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QTableWidget, QVBoxLayout, QWidget
from flow_studio.platforms import registered_platforms
from flow_studio.ui.ui_drop import enable_drop
from flow_studio.ui.ui_widgets import WideComboBox, run_in_background, safe_emit
from flow_studio.ui.ui_zoom import CtrlWheelZoom, ZoomPersister, clamp_zoom, zoom_after

def _decrypt_backup_secret(vault, key: str, blob: bytes) -> str:
    _v0 = vault.migrate_field(blob, str(key))
    if _v0 is not None:
        return vault.decrypt_field(_v0, key=str(key))
    return vault.decrypt_field(blob, key=str(key))

def _scale_pool_table_font_and_rows(table: QTableWidget, pool_zoom: float, font_size: float) -> None:
    _v4 = float(font_size or 10) / 10.0
    _v2 = max(9, round(13 * float(pool_zoom or 1.0) * _v4))
    _v0 = table.font()
    _v0.setPixelSize(_v2)
    table.setFont(_v0)
    table.setStyleSheet(f'QTableWidget {{ font-size: {_v2}px; }} QHeaderView::section {{ font-size: {_v2}px; }}')
    _v1 = round(28 * float(pool_zoom or 1.0) * _v4)
    table.verticalHeader().setDefaultSectionSize(_v1)
    for _v3 in range(table.rowCount()):
        table.setRowHeight(_v3, _v1)

class PoolPageMixin:

    def _build_pool_tab(self) -> QWidget:
        _v2 = QWidget()
        from flow_studio.ui.ui_widgets import CollapsibleGroupBox, page_layout
        _v0 = page_layout(_v2)
        _v0.addWidget(QLabel('账号池：多账号冷却与积分调度，★推荐为下一个优先分配的账号。'))
        self._build_pool_cli_engine_bar(_v0)
        self.pool_toolbar_box = CollapsibleGroupBox('账号操作 · 筛选 · 批量工具栏（点左侧勾选框或双击标题可折叠收起）', self.ctx.config, 'ui.pool_toolbar_collapsed')
        _v1 = QVBoxLayout(self.pool_toolbar_box)
        _v1.setContentsMargins(8, 6, 8, 6)
        _v1.setSpacing(6)
        self._build_pool_account_row(_v1)
        self._build_pool_filter_row(_v1)
        self._build_pool_batch_row(_v1)
        self.pool_toolbar_box.sync_children_visibility()
        _v0.addWidget(self.pool_toolbar_box)
        self._build_pool_table(_v0)
        return _v2

    def _build_pool_cli_engine_bar(self, layout) -> None:
        from flow_studio.ui.ui_widgets import keep_button_text_visible, section_row
        _v0, _v1 = section_row('本地引擎')
        self.codex_cli_status_label = QLabel('免浏览器账号引擎：正在检测 Codex / Claude Desktop & CLI 与剩余额度…')
        _v1.addWidget(self.codex_cli_status_label)
        self.codex_cli_probe_btn = QPushButton('检测 CLI 额度')
        self.codex_cli_probe_btn.setToolTip('后台只读检测本地 Codex（CLI/Desktop）与 Claude（CLI/Desktop）状态及 5h/周剩余额度（零消耗）')
        keep_button_text_visible(self.codex_cli_probe_btn)
        self.codex_cli_probe_btn.clicked.connect(lambda *_: self._refresh_codex_cli_status(force_refresh=True))
        _v1.addWidget(self.codex_cli_probe_btn)
        layout.addWidget(_v0)
        QTimer.singleShot(400, self, self._refresh_codex_cli_status)

    def _refresh_codex_cli_status(self, force_refresh: bool=False) -> None:
        from flow_studio.ui.ui_widgets import run_in_background
        _v2 = getattr(self, 'codex_cli_status_label', None)
        _v0 = getattr(self, 'codex_cli_probe_btn', None)
        if _v2 is None:
            return
        if getattr(self, '_codex_probing', False):
            return
        self._codex_probing = True
        try:
            _v2.setText('正在后台检测本地 Codex / Claude 引擎与 5h/周额度…')
            if _v0 is not None:
                _v0.setEnabled(False)
        except RuntimeError:
            self._codex_probing = False
            return
        _v1 = getattr(getattr(self, 'ctx', None), 'config', None)
        options = {'executable': str(_v1.get('platforms.codex.executable', '') or '') if _v1 else '', 'generated_images_dir': str(_v1.get('platforms.codex.generated_images_dir', '') or '') if _v1 else ''}

        def _probe_fn() -> dict:
            from flow_studio.services.local_cli_quota import probe_all_local_cli_engines
            if force_refresh:
                return probe_all_local_cli_engines(options, force_refresh=True)
            return probe_all_local_cli_engines(options)
        try:
            self._codex_probe_call = run_in_background(_probe_fn, self._on_codex_cli_probe_done)
        except RuntimeError:
            self._codex_probing = False
            if _v0 is not None:
                try:
                    _v0.setEnabled(True)
                except RuntimeError:
                    pass

    def _on_codex_cli_probe_done(self, all_info, error) -> None:
        self._codex_probing = False
        _v6 = getattr(self, 'codex_cli_status_label', None)
        _v0 = getattr(self, 'codex_cli_probe_btn', None)
        try:
            if _v0 is not None:
                _v0.setEnabled(True)
            if _v6 is None:
                return
            if error is not None or not isinstance(all_info, dict):
                all_info = {'codex': {'installed': False, 'ready': False, 'detail': str(error or '探测异常')}, 'claude': {'installed': False, 'ready': False}}
            _v5 = all_info.get('codex') or {}
            _v2 = all_info.get('claude') or {}
            _v10 = _v5.get('quota') or {}
            _v11: list[str] = []
            _v12: list[str] = []
            _v4 = str(_v5.get('executable') or '').lower()
            _v3 = 'Codex Desktop' if 'windowsapps' in _v4 or 'codex.app' in _v4 else 'Codex CLI'
            if _v5.get('ready'):
                _v7 = _v10.get('plan_type') or ''
                _v8 = f' ({_v7})' if _v7 else ''
                _v9 = _v10.get('summary') or ''
                _v11.append(f'✅ {_v3}{_v8}：{_v9}' if _v9 else f'✅ {_v3}{_v8} 已就绪')
                _v12.append(f"Codex 引擎：{_v5.get('version', '')} | {_v5.get('executable', '')}")
                if _v10.get('available'):
                    _v12.append(f'Codex 额度：{_v9}')
            elif _v5.get('installed'):
                _v11.append(f"⚠ {_v3} 未登录（{_v5.get('detail', '请登录')}）")
                _v12.append(f"Codex 路径：{_v5.get('executable', '')}\n{_v5.get('guidance', '')}".strip())
            else:
                _v11.append('○ 未检测到 Codex（CLI / Desktop）')
                _v12.append(str(_v5.get('guidance') or ''))
            if _v2.get('installed'):
                _v1 = str(_v2.get('summary') or '已就绪')
                _v11.append(f'✅ Claude：{_v1}')
                if _v2.get('cli_executable'):
                    _v12.append(f"Claude CLI：{_v2['cli_executable']}")
                if _v2.get('desktop_executable'):
                    _v12.append(f"Claude Desktop：{_v2['desktop_executable']}")
                if _v2.get('desktop_config_path'):
                    _v12.append(f"Claude MCP 配置：{_v2['desktop_config_path']}")
            else:
                _v11.append('○ 未检测到 Claude（CLI / Desktop）')
            _v6.setText('   |   '.join(_v11))
            _v6.setToolTip('\n'.join((line for line in _v12 if line)))
        except RuntimeError:
            pass

    def _build_pool_account_row(self, layout) -> None:
        from flow_studio.ui.ui_widgets import keep_button_text_visible, section_row
        _v0, _v3 = section_row('账号')
        for _v2, _v4 in [('添加账号', self._add_account), ('删除账号', self._delete_selected_account), ('批量导入凭据', self._import_credentials), ('编辑凭据', self._edit_credential), ('解锁保险库', self._unlock_vault), ('手动登录', self._manual_login), ('自动登录', self._auto_login), ('刷新真实点数', self._refresh_points), ('诊断探针', self._probe), ('显示浏览器', lambda: self.ctx.set_browsers_visible(True)), ('隐藏浏览器', lambda: self.ctx.set_browsers_visible(False)), ('加密备份导出', self._export_backup), ('备份导入', self._import_backup)]:
            _v1 = QPushButton(_v2)
            _v1.setToolTip({'添加账号': '按所选平台新增一个账号进池', '删除账号': '删除当前选中（或已勾选）的账号；忙碌运行中账号受保护不误删', '批量导入凭据': '粘贴多行邮箱/密码/2FA 批量导入（加密存储）', '编辑凭据': '二次编辑选中账号的邮箱/密码/TOTP 密钥（加密落盘）', '解锁保险库': '输入主口令解锁凭据保险库（自动登录需要）', '手动登录': '打开选中账号浏览器窗口，自己完成登录', '自动登录': '用保险库凭据自动登录（验证码会弹出窗口）', '刷新真实点数': '打开选中账号页面读真实剩余点数（Flow 点头像菜单），覆盖台账估算；读不到保留估算并标注来源', '诊断探针': '只读定位全部元素并报告命中/兜底/缺失，不点击不提交；报告可复制/保存', '显示浏览器': '把全部账号浏览器窗口显示出来', '隐藏浏览器': '把全部浏览器移出屏幕（保持运行不节流）', '加密备份导出': '导出加密备份（含全部凭据，等于全账号钥匙）', '备份导入': '导入之前导出的加密备份包'}.get(_v2, _v2))
            keep_button_text_visible(_v1)
            _v1.clicked.connect(lambda _checked=False, _slot=_v4: _slot())
            _v3.addWidget(_v1)
        layout.addWidget(_v0)

    @property
    def pool_table(self) -> QTableWidget:
        _v0 = self.__dict__.get('pool_workspace')
        if _v0 is not None:
            return _v0.current_table()
        return self.__dict__.get('_fallback_pool_table')

    @pool_table.setter
    def pool_table(self, value) -> None:
        self.__dict__['_fallback_pool_table'] = value

    @property
    def pool_column_manager(self):
        _v1 = self.__dict__.get('pool_workspace')
        if _v1 is not None:
            _v0 = _v1.current_group_key()
            return _v1.col_managers.get(_v0) or next(iter(_v1.col_managers.values()), None)
        return self.__dict__.get('_fallback_pool_col_mgr')

    @pool_column_manager.setter
    def pool_column_manager(self, value) -> None:
        self.__dict__['_fallback_pool_col_mgr'] = value

    def _build_pool_filter_row(self, layout) -> None:
        from flow_studio.ui.ui_widgets import LabeledComboBox, section_row
        _v0, _v1 = section_row('筛选')
        _v1.addWidget(self.platform_combo)
        self.pool_platform_filter = LabeledComboBox([('全部平台', '')] + [(f'{_v4.name} ({_v4.id})', _v4.id) for _v4 in registered_platforms()], tooltip='按平台筛选账号池', category='筛选平台')
        self.pool_platform_filter.changed.connect(lambda *_: self._refresh_dynamic())
        _v1.addWidget(self.pool_platform_filter)
        _v3 = list(self.ctx.pool.list_groups()) if hasattr(self.ctx.pool, 'list_groups') else ['生词组', '刷图组', '未分组']
        self.pool_group_filter = LabeledComboBox([('全部分组', '')] + [(_v2, _v2) for _v2 in _v3], tooltip='按调度职责分组（如 生词组 / 刷图组 / 未分组）在当前账号分组内正交过滤；\n与左侧『账号分组（如 第1批 / 第2批）』独立组合生效', category='职责分组')
        self.pool_group_filter.changed.connect(lambda *_: self._on_top_group_combo_changed())
        _v1.addWidget(self.pool_group_filter)
        layout.addWidget(_v0)

    def _sync_pool_group_combo_options(self) -> None:
        _v0 = getattr(self, 'pool_group_filter', None)
        if _v0 is None:
            return
        _v1 = str(_v0.currentData() or '')
        _v3 = list(self.ctx.pool.list_groups())
        _v5 = [('全部分组', '')] + [(_v2, _v2) for _v2 in _v3]
        if [_v8 for _, _v8 in _v5] == getattr(_v0, '_values', None):
            return
        _v0.combo.blockSignals(True)
        try:
            _v0.combo.clear()
            _v0._labels = [_v6 for _v6, _ in _v5]
            _v0._values = [_v8 for _, _v8 in _v5]
            for _v6, _v8 in _v5:
                _v0.combo.addItem(f'职责分组：{_v6}', _v8)
            _v7 = _v1 if _v1 in _v0._values else ''
            _v4 = _v0._values.index(_v7)
            _v0.combo.setCurrentIndex(_v4)
        finally:
            _v0.combo.blockSignals(False)

    def _on_top_group_combo_changed(self) -> None:
        self._refresh_dynamic(force=True)

    def _on_sidebar_folder_selected(self, _folder_key: str) -> None:
        self._refresh_dynamic(force=True)

    def _build_pool_batch_row(self, layout) -> None:
        from flow_studio.ui.ui_widgets import keep_button_text_visible, section_row
        _v0, _v1 = section_row('批量')
        self._pool_checked: set[str] = set()
        for _v3, _v4, _v5 in [('勾选批量登录', lambda: self._batch_login(False), '对勾选账号逐个登录（有凭据自动、无凭据转手动）'), ('勾选批量打开浏览器', lambda: self._batch_open(False), '打开勾选账号的浏览器窗口并显示'), ('全部登录', lambda: self._batch_login(True), '对当前筛选下全部账号逐个登录'), ('全部打开浏览器', lambda: self._batch_open(True), '打开当前筛选下全部账号的浏览器窗口'), ('全选', lambda: self._set_all_checked(True), '勾选当前筛选下全部账号'), ('取消勾选', lambda: self._set_all_checked(False), '清空勾选'), ('勾选设为生词组', lambda: self._batch_set_pool_group('生词组'), '把勾选的浏览器账号职责设为「生词组」（专门负责反推提示词与爆款文案）'), ('勾选设为刷图组', lambda: self._batch_set_pool_group('刷图组'), '把勾选的浏览器账号职责设为「刷图组」（专门负责批量生图与下载）'), ('勾选移至账号分组…', self._batch_move_to_account_folder, '把勾选的账号/浏览器批量移入指定账号分组（如 第1批 / 第2批），不改变其职责分组'), ('勾选批量删除', self._batch_delete_accounts, '批量删除全部已勾选账号（支持可选清理本地凭据与缓存）')]:
            _v2 = QPushButton(_v3)
            _v2.setToolTip(_v5)
            keep_button_text_visible(_v2)
            _v2.clicked.connect(lambda _checked=False, _slot=_v4: _slot())
            _v1.addWidget(_v2)
        layout.addWidget(_v0)

    def _wire_pool_table_behaviors(self, table: QTableWidget) -> None:
        from PySide6.QtGui import QKeySequence, QShortcut
        enable_drop(table, {'file'}, self._on_drop_pool_files, extensions={'.txt', '.csv', '.json', '.enc'}, hint='松开导入凭据/备份', on_reject=lambda msg: QMessageBox.warning(self, '拖拽', msg), viewport=True)
        if hasattr(self, '_pool_wheel_zoom'):
            table.viewport().installEventFilter(self._pool_wheel_zoom)
        _v0 = QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), table)
        _v0.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        _v0.activated.connect(self._delete_selected_account)
        if not hasattr(self, '_pool_table_shortcuts'):
            self._pool_table_shortcuts = []
        self._pool_table_shortcuts.append(_v0)
        if getattr(self, 'pool_zoom', 1.0) != 1.0:
            self._apply_zoom_to_single_table(table)

    def _build_pool_table(self, layout) -> None:
        from flow_studio.ui.ui_interaction import EmptyState
        from flow_studio.ui.ui_pool_grouped_view import PoolGroupedWorkspace
        from flow_studio.ui.ui_totp import TotpPanel
        from flow_studio.ui.ui_widgets import AutoHideLabel, PersistentSplitter
        self.pool_zoom = clamp_zoom(float(self.ctx.config.get('ui.pool_zoom', 1.0)))
        self._pool_zoom_persister = ZoomPersister(self.ctx.config, 'ui.pool_zoom', self)
        self._pool_wheel_zoom = CtrlWheelZoom(lambda steps: self.set_pool_zoom(zoom_after(self.pool_zoom, steps)), self)
        self._pool_table_shortcuts = []
        self.pool_workspace = PoolGroupedWorkspace(self, self.ctx, self)
        self.pool_stack = self.pool_workspace.stack
        self.pool_group_list = self.pool_workspace.group_list
        self.pool_empty_state = EmptyState('fa5s.users', '当前账号分组暂无匹配的浏览器账号', '点击「添加账号」直接在此分组接入浏览器，或在左侧切回「全部账号」将已有浏览器右键移入本分组；若启用了上方「职责分组」筛选，也可切回「全部分组」查看。', action_text='添加账号')
        self.pool_empty_state.action_btn.clicked.connect(lambda *_: self._add_account())
        self.pool_empty_state.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.pool_empty_state.customContextMenuRequested.connect(self._on_pool_empty_context_menu)
        self.pool_workspace.attach_empty_state(self.pool_empty_state)
        self.pool_workspace.folder_selected.connect(self._on_sidebar_folder_selected)
        self.pool_workspace.folder_list_context_requested.connect(self._on_pool_folder_context_menu)
        self.pool_workspace.add_folder_clicked.connect(lambda *_: self._prompt_add_pool_folder())
        self.pool_workspace.rename_folder_clicked.connect(lambda *_: self._prompt_rename_pool_folder(self.pool_workspace.current_folder_key()))
        self.pool_workspace.move_folder_up_clicked.connect(lambda *_: self._move_pool_folder(self.pool_workspace.current_folder_key(), delta=-1))
        self.pool_workspace.move_folder_down_clicked.connect(lambda *_: self._move_pool_folder(self.pool_workspace.current_folder_key(), delta=1))
        if self.pool_zoom != 1.0:
            self._apply_pool_zoom()
        self.pool_hint = AutoHideLabel('')
        self.pool_hint.hide()
        layout.addWidget(self.pool_hint)
        self.totp_panel = TotpPanel(self.ctx, on_copied=lambda text: self.statusBar().showMessage('已复制 TOTP 验证码', 2500))
        self.pool_workspace.setMinimumHeight(200)
        self.totp_panel.setMinimumHeight(56)
        self.totp_panel.setMaximumHeight(96)
        self.pool_splitter = PersistentSplitter(self.ctx.config, 'ui.pool_splitter_sizes', [560, 84])
        self.pool_splitter.addWidget(self.pool_workspace)
        self.pool_splitter.addWidget(self.totp_panel)
        self.pool_splitter.setStretchFactor(0, 1)
        self.pool_splitter.finish()
        layout.addWidget(self.pool_splitter, stretch=1)

    def set_pool_zoom(self, zoom: float) -> None:
        zoom = clamp_zoom(zoom)
        if zoom == self.pool_zoom:
            return
        self.pool_zoom = zoom
        self._apply_pool_zoom()
        self._pool_zoom_persister.schedule(zoom)

    def _apply_zoom_to_single_table(self, table: QTableWidget) -> None:
        _scale_pool_table_font_and_rows(table, getattr(self, 'pool_zoom', 1.0), getattr(self, 'font_size', 10))

    def _apply_pool_zoom(self) -> None:
        _v1 = self.__dict__.get('pool_workspace')
        if _v1 is not None and _v1.tables_by_folder:
            for _v0 in _v1.tables_by_folder.values():
                _scale_pool_table_font_and_rows(_v0, getattr(self, 'pool_zoom', 1.0), getattr(self, 'font_size', 10))
            return
        _v0 = self.pool_table
        if _v0 is not None:
            _scale_pool_table_font_and_rows(_v0, getattr(self, 'pool_zoom', 1.0), getattr(self, 'font_size', 10))

    def _account_at_row(self, row: int, table: QTableWidget | None=None):
        _v3 = table or self.pool_table
        if _v3 is None or row < 0 or _v3.item(row, 1) is None:
            return None
        _v1 = _v3.item(row, 1).data(Qt.ItemDataRole.UserRole)
        if not _v1 or '/' not in str(_v1):
            return None
        _v2, _v0 = str(_v1).split('/', 1)
        return self.ctx.pool.get(_v2, _v0)

    def _cluster_accounts_at_row(self, row: int, table: QTableWidget | None=None) -> list:
        from flow_studio.ui.ui_pool_grouped_view import CLUSTER_ACCOUNTS_ROLE, ROW_KIND_ROLE
        _v7 = table or self.pool_table
        if _v7 is None or row < 0 or _v7.item(row, 1) is None:
            return []
        _v2 = _v7.item(row, 1)
        if _v2.data(ROW_KIND_ROLE) != 'cluster_header':
            return []
        _v6 = _v2.data(CLUSTER_ACCOUNTS_ROLE) or []
        _v4 = []
        for _v3 in _v6:
            if isinstance(_v3, str) and '/' in _v3:
                _v5, _v1 = _v3.split('/', 1)
                _v0 = self.ctx.pool.get(_v5, _v1)
                if _v0 is not None:
                    _v4.append(_v0)
        return _v4

    def _selected_account(self):
        _v3 = self.pool_table
        if _v3 is None:
            return None
        _v2 = _v3.currentRow()
        _v0 = self._account_at_row(_v2, _v3)
        if _v0 is not None:
            return _v0
        _v1 = self._cluster_accounts_at_row(_v2, _v3)
        return _v1[0] if _v1 else None

    def _on_pool_item_changed(self, item) -> None:
        self._on_pool_item_changed_for_table(self.pool_table, item)

    def _on_pool_item_changed_for_table(self, table: QTableWidget, item) -> None:
        from flow_studio.ui.ui_pool_grouped_view import CLUSTER_ACCOUNTS_ROLE, CLUSTER_KEY_ROLE, ROW_KIND_ROLE
        if item is None or item.column() != 0 or table is None:
            return
        _v5 = item.data(ROW_KIND_ROLE)
        if _v5 == 'cluster_header':
            _v8 = list(item.data(CLUSTER_ACCOUNTS_ROLE) or [])
            _v9 = item.checkState() == Qt.CheckState.Checked
            for _v3 in _v8:
                if _v9:
                    self._pool_checked.add(str(_v3))
                else:
                    self._pool_checked.discard(str(_v3))
            table.blockSignals(True)
            try:
                _v2 = item.data(CLUSTER_KEY_ROLE)
                for _v7 in range(table.rowCount()):
                    _v1 = table.item(_v7, 0)
                    if _v1 is not None and _v1.data(ROW_KIND_ROLE) == 'platform_child' and (_v1.data(CLUSTER_KEY_ROLE) == _v2):
                        _v1.setCheckState(Qt.CheckState.Checked if _v9 else Qt.CheckState.Unchecked)
            finally:
                table.blockSignals(False)
            return
        _v0 = self._account_at_row(item.row(), table)
        if _v0 is None:
            return
        _v4 = f'{_v0.platform}/{_v0.id}'
        if item.checkState() == Qt.CheckState.Checked:
            self._pool_checked.add(_v4)
        else:
            self._pool_checked.discard(_v4)
        _v2 = item.data(CLUSTER_KEY_ROLE)
        if _v2:
            table.blockSignals(True)
            try:
                for _v7 in range(table.rowCount()):
                    _v1 = table.item(_v7, 0)
                    if _v1 is not None and _v1.data(ROW_KIND_ROLE) == 'cluster_header' and (_v1.data(CLUSTER_KEY_ROLE) == _v2):
                        _v8 = list(_v1.data(CLUSTER_ACCOUNTS_ROLE) or [])
                        _v6 = sum((1 for _v3 in _v8 if _v3 in self._pool_checked))
                        _v1.setCheckState(Qt.CheckState.Unchecked if _v6 == 0 else Qt.CheckState.Checked if _v6 == len(_v8) else Qt.CheckState.PartiallyChecked)
                        break
            finally:
                table.blockSignals(False)

    def _checked_accounts(self) -> list:
        _v2 = []
        for _v3 in sorted(self._pool_checked):
            _v4, _v1 = _v3.split('/', 1)
            _v0 = self.ctx.pool.get(_v4, _v1)
            if _v0 is not None:
                _v2.append(_v0)
        return _v2

    def _visible_accounts(self) -> list:
        _v2 = self.pool_platform_filter.currentData() if hasattr(self, 'pool_platform_filter') else ''
        _v1 = self.pool_group_filter.currentData() if hasattr(self, 'pool_group_filter') else ''
        _v3 = self.__dict__.get('pool_workspace')
        _v0 = _v3.current_folder_key() if _v3 is not None else ''
        try:
            return self.ctx.pool.list(_v2 or None, group=_v1 or '', folder=_v0 or '')
        except TypeError:
            try:
                return self.ctx.pool.list(_v2 or None, group=_v1 or '')
            except TypeError:
                return self.ctx.pool.list(_v2 or None)

    def _active_target_folder_for_new_account(self) -> str:
        _v0 = self.__dict__.get('pool_workspace')
        if _v0 is not None and _v0.current_folder_key():
            return _v0.current_folder_key()
        return '默认分组'

    def _set_accounts_group(self, accounts: list, group_name: str) -> None:
        _v2 = str(group_name or '未分组').strip() or '未分组'
        if not accounts:
            QMessageBox.information(self, '设定职责分组', '请先勾选或选中要设置职责的浏览器账号')
            return
        if hasattr(self.ctx.pool, 'add_group') and _v2 != '未分组':
            try:
                _v2 = self.ctx.pool.add_group(_v2)
            except ValueError as _v1:
                QMessageBox.warning(self, '设定职责分组', str(_v1))
                return
        for _v0 in accounts:
            _v0.group = _v2
            self.ctx.pool.update(_v0)
        self._sync_pool_group_combo_options()
        self._refresh_dynamic(force=True)
        if hasattr(self, 'pool_hint'):
            self.pool_hint.setText(f'已将 {len(accounts)} 个平台账号的职责设为「{_v2}」')

    def _set_accounts_folder(self, accounts: list, folder_name: str) -> None:
        _v2 = str(folder_name or '默认分组').strip() or '默认分组'
        if not accounts:
            QMessageBox.information(self, '移动账号分组', '请先勾选或选中要移动的浏览器/账号')
            return
        if hasattr(self.ctx.pool, 'add_folder') and _v2 != '默认分组':
            try:
                _v2 = self.ctx.pool.add_folder(_v2)
            except ValueError as _v1:
                QMessageBox.warning(self, '移动账号分组', str(_v1))
                return
        for _v0 in accounts:
            _v0.folder = _v2
            self.ctx.pool.update(_v0)
        _v3 = self.__dict__.get('pool_workspace')
        if _v3 is not None:
            _v3.ensure_folder_tables([''] + list(self.ctx.pool.list_folders()))
        self._refresh_dynamic(force=True)
        if hasattr(self, 'pool_hint'):
            self.pool_hint.setText(f'已将 {len(accounts)} 个账号移入账号分组「{_v2}」（原职责分组保持不变）')

    def _batch_move_to_account_folder(self) -> None:
        _v3 = self._checked_accounts() or self._selected_or_cluster_accounts()
        if not _v3:
            QMessageBox.information(self, '移动账号分组', '请先勾选或选中要移动的浏览器/账号')
            return
        _v1 = list(self.ctx.pool.list_folders())
        _v0, _v2 = QInputDialog.getItem(self, '移动到账号分组', f'选择或输入目标账号分组名称（移动 {len(_v3)} 个账号，不影响职责分组）：', _v1, 0, True)
        if _v2 and _v0.strip():
            self._set_accounts_folder(_v3, _v0.strip())

    def _prompt_custom_pool_folder(self, accounts: list) -> None:
        _v1, _v0 = QInputDialog.getText(self, '新建账号分组并移入', '输入账号分组名称（例如：第1批 / 第2批 / 主力机房A）：')
        if _v0 and _v1.strip():
            if accounts:
                self._set_accounts_folder(accounts, _v1.strip())
            else:
                self._create_pool_folder(_v1.strip())

    def _selected_or_cluster_accounts(self) -> list:
        _v9 = self.pool_table
        if _v9 is None:
            return []
        _v4 = []
        _v7 = set()
        _v8 = _v9.selectionModel().selectedRows() if _v9.selectionModel() is not None else []
        _v6 = [_v2.row() for _v2 in _v8] or ([_v9.currentRow()] if _v9.currentRow() >= 0 else [])
        for _v5 in _v6:
            _v0 = self._account_at_row(_v5, _v9)
            if _v0 is not None:
                _v3 = f'{_v0.platform}/{_v0.id}'
                if _v3 not in _v7:
                    _v7.add(_v3)
                    _v4.append(_v0)
                continue
            for _v1 in self._cluster_accounts_at_row(_v5, _v9):
                _v3 = f'{_v1.platform}/{_v1.id}'
                if _v3 not in _v7:
                    _v7.add(_v3)
                    _v4.append(_v1)
        return _v4

    def _batch_set_pool_group(self, group_name: str) -> None:
        _v0 = self._checked_accounts() or self._selected_or_cluster_accounts()
        self._set_accounts_group(_v0, group_name)

    def _prompt_custom_pool_group(self, accounts: list) -> None:
        _v3, _v2 = QInputDialog.getText(self, '自定义职责分组', '输入职责分组名称（例如：生词组 / 刷图组 / 视频组）：')
        if _v2 and _v3.strip():
            if accounts:
                self._set_accounts_group(accounts, _v3.strip())
            else:
                try:
                    _v1 = self.ctx.pool.add_group(_v3.strip())
                except ValueError as _v0:
                    QMessageBox.warning(self, '自定义职责分组', str(_v0))
                    return
                self._sync_pool_group_combo_options()
                self._refresh_dynamic(force=True)
                if hasattr(self, 'pool_hint'):
                    self.pool_hint.setText(f'已新增职责分组「{_v1}」')

    def _create_pool_folder(self, raw_name: str, *, switch_to: bool=True) -> str | None:
        try:
            _v0 = self.ctx.pool.add_folder(raw_name)
        except ValueError as _v1:
            QMessageBox.warning(self, '新建账号分组', str(_v1))
            return None
        _v2 = self.__dict__.get('pool_workspace')
        if _v2 is not None:
            _v2.ensure_folder_tables([''] + list(self.ctx.pool.list_folders()))
            if switch_to:
                _v2.select_folder(_v0, emit_signal=True)
        self._refresh_dynamic(force=True)
        if hasattr(self, 'pool_hint'):
            self.pool_hint.setText(f'已创建账号分组「{_v0}」并分配独立表格页')
        return _v0
    _create_pool_group = _create_pool_folder

    def _prompt_add_pool_folder(self) -> None:
        _v1, _v0 = QInputDialog.getText(self, '新建账号分组', '请输入新账号分组名称（如：第1批 / 第2批 / 备用浏览器池）：')
        if _v0 and _v1.strip():
            self._create_pool_folder(_v1.strip(), switch_to=True)

    def _prompt_rename_pool_folder(self, folder_name: str) -> None:
        _v4 = str(folder_name or '').strip()
        if not _v4:
            QMessageBox.information(self, '修改账号分组', '请先在左侧选择一个具体账号分组（非「全部账号」）')
            return
        if _v4 == '默认分组':
            QMessageBox.information(self, '修改账号分组', '系统兜底「默认分组」不可重命名')
            return
        _v5, _v3 = QInputDialog.getText(self, '修改账号分组名称', f'将账号分组「{_v4}」重命名为：', text=_v4)
        if not _v3 or not _v5.strip() or _v5.strip() == _v4:
            return
        _v0 = _v5.strip()
        try:
            _v2 = self.ctx.pool.rename_folder(_v4, _v0)
        except ValueError as _v1:
            QMessageBox.warning(self, '修改账号分组失败', str(_v1))
            return
        _v6 = self.__dict__.get('pool_workspace')
        if _v6 is not None:
            _v6.rename_folder_table_key(_v4, _v0)
            _v6.select_folder(_v0, emit_signal=True)
        self._refresh_dynamic(force=True)
        if hasattr(self, 'pool_hint'):
            self.pool_hint.setText(f'账号分组「{_v4}」已更名为「{_v0}」（同步 {_v2} 个账号，原职责不变）')

    def _move_pool_folder(self, folder_name: str, *, delta: int=0, target_index: int | None=None) -> None:
        _v1 = str(folder_name or '').strip()
        if not _v1:
            return
        try:
            self.ctx.pool.move_folder(_v1, delta=delta, target_index=target_index)
        except ValueError as _v0:
            QMessageBox.warning(self, '移动账号分组', str(_v0))
            return
        self._refresh_dynamic(force=True)

    def _confirm_delete_pool_folder(self, folder_name: str) -> None:
        _v4 = str(folder_name or '').strip()
        if not _v4 or _v4 == '默认分组':
            QMessageBox.information(self, '删除账号分组', '「全部账号」与「默认分组」不可删除')
            return
        _v2 = self.ctx.pool.list(folder=_v4)
        _v0 = QMessageBox.question(self, '确认删除账号分组', f'确定删除账号分组「{_v4}」吗？\n\n• 该分组内的 {len(_v2)} 个账号不会被删除，将自动归回「默认分组」；\n• 各账号原有的职责分组（生词组/刷图组）100% 保持不变。', QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if _v0 != QMessageBox.StandardButton.Yes:
            return
        try:
            _v3 = self.ctx.pool.delete_folder(_v4, move_to='默认分组')
        except ValueError as _v1:
            QMessageBox.warning(self, '删除账号分组失败', str(_v1))
            return
        _v5 = self.__dict__.get('pool_workspace')
        if _v5 is not None:
            _v5.ensure_folder_tables([''] + list(self.ctx.pool.list_folders()))
            _v5.select_folder('', emit_signal=True)
        self._refresh_dynamic(force=True)
        if hasattr(self, 'pool_hint'):
            self.pool_hint.setText(f'已删除账号分组「{_v4}」（{_v3} 个账号已归回「默认分组」，职责不变）')

    def _on_pool_folder_context_menu(self, pos) -> None:
        _v3 = self.__dict__.get('pool_workspace')
        if _v3 is None:
            return
        _v1 = _v3.folder_list.itemAt(pos)
        if _v1 is not None:
            _v3.folder_list.setCurrentItem(_v1)
            _v0 = str(_v1.data(Qt.ItemDataRole.UserRole) or '')
        else:
            _v0 = _v3.current_folder_key()
        _v2 = self._build_pool_folder_menu(_v0)
        _v2.exec(_v3.folder_list.viewport().mapToGlobal(pos))

    def _build_pool_folder_menu(self, folder_key: str):
        from PySide6.QtWidgets import QMenu
        fk = str(folder_key or '')
        folders = list(self.ctx.pool.list_folders())
        _v22 = list(self.ctx.pool.list_groups())
        _v17 = bool(fk)
        _v12 = _v17 and fk != '默认分组'
        _v16 = folders.index(fk) if fk in folders else -1
        _v15 = self.ctx.pool.list(folder=fk) if _v17 else self.ctx.pool.list()
        _v13 = self._checked_accounts()
        _v18 = QMenu(self)
        _v11 = f'+ 添加账号到「{fk}」…' if _v17 else '+ 添加账号…'
        _v18.addAction(_v11, lambda *_a, target_fk=fk: self._add_account_in_folder(target_fk))
        _v18.addAction('新建账号分组…', lambda *_: self._prompt_add_pool_folder())
        _v7 = _v18.addAction(f'修改账号分组名称「{fk}」…' if _v17 else '修改账号分组名称…', lambda: self._prompt_rename_pool_folder(fk))
        _v7.setEnabled(_v12)
        _v18.addSeparator()
        _v10 = _v18.addAction('上移分组 ↑', lambda: self._move_pool_folder(fk, delta=-1))
        _v3 = _v18.addAction('下移分组 ↓', lambda: self._move_pool_folder(fk, delta=1))
        _v8 = _v18.addAction('置顶此分组 ⏫', lambda: self._move_pool_folder(fk, target_index=0))
        _v0 = _v18.addAction('置底此分组 ⏬', lambda: self._move_pool_folder(fk, target_index=max(0, len(folders) - 1)))
        _v10.setEnabled(_v17 and _v16 > 0)
        _v8.setEnabled(_v17 and _v16 > 0)
        _v3.setEnabled(_v17 and 0 <= _v16 < len(folders) - 1)
        _v0.setEnabled(_v17 and 0 <= _v16 < len(folders) - 1)
        _v18.addSeparator()
        if _v17:
            _v6 = _v18.addAction(f'将已勾选账号移入「{fk}」（{len(_v13)} 个）', lambda ts=list(_v13), dst=fk: self._set_accounts_folder(ts, dst))
            _v6.setEnabled(bool(_v13))
        _v19 = _v18.addMenu(f'移动本组全部账号（{len(_v15)} 个）到其他账号分组…' if _v17 else f'移动全部账号（{len(_v15)} 个）到账号分组…')
        _v19.setEnabled(bool(_v15))
        for _v14 in folders:
            if _v14 == fk:
                continue
            _v19.addAction(_v14, lambda _c=False, ts=list(_v15), df=_v14: self._set_accounts_folder(ts, df))
        _v19.addSeparator()
        _v19.addAction('新建账号分组并移入…', lambda ts=list(_v15): self._prompt_custom_pool_folder(ts))
        _v21 = _v18.addMenu(f'批量设定本组账号的职责分组（{len(_v15)} 个）…')
        _v21.setEnabled(bool(_v15))
        for _v20 in _v22:
            _v21.addAction(_v20, lambda _c=False, ts=list(_v15), rname=_v20: self._set_accounts_group(ts, rname))
        _v21.addSeparator()
        _v21.addAction('自定义职责分组…', lambda ts=list(_v15): self._prompt_custom_pool_group(ts))
        _v18.addSeparator()
        _v1 = _v18.addAction(f'全选本视图账号（{len(_v15)} 个）', lambda ts=list(_v15): self._check_specific_accounts(ts, True))
        _v1.setEnabled(bool(_v15))
        _v9 = _v18.addAction('取消勾选本视图账号', lambda ts=list(_v15): self._check_specific_accounts(ts, False))
        _v9.setEnabled(bool(_v15))
        _v5 = _v18.addAction(f'批量打开本分组浏览器（{len(_v15)} 个）', lambda ts=list(_v15): self._open_specific_accounts(ts))
        _v5.setEnabled(bool(_v15))
        _v4 = _v18.addAction(f'批量登录本分组账号（{len(_v15)} 个）', lambda ts=list(_v15): self._login_specific_accounts(ts))
        _v4.setEnabled(bool(_v15))
        ws = self.__dict__.get('pool_workspace')
        if ws is not None:
            _v18.addSeparator()
            _v18.addAction('展开本页全部浏览器 ∨', lambda: ws.set_all_clusters_collapsed(False))
            _v18.addAction('折叠本页全部浏览器 ›', lambda: ws.set_all_clusters_collapsed(True))
        _v18.addSeparator()
        _v2 = _v18.addAction(f'删除账号分组「{fk}」（账号归回默认分组，职责不变）' if _v17 else '删除账号分组', lambda: self._confirm_delete_pool_folder(fk))
        _v2.setEnabled(_v12)
        return _v18
    _build_pool_group_menu = _build_pool_folder_menu

    def _check_specific_accounts(self, accounts: list, checked: bool) -> None:
        for _v0 in accounts:
            _v1 = f'{_v0.platform}/{_v0.id}'
            if checked:
                self._pool_checked.add(_v1)
            else:
                self._pool_checked.discard(_v1)
        self._refresh_dynamic(force=True)

    def _open_specific_accounts(self, accounts: list) -> None:
        if not accounts:
            return
        _v0 = self.ctx.open_browsers(accounts)
        if hasattr(self, 'pool_hint'):
            self.pool_hint.setText(f'已排队打开 {_v0} 个浏览器窗口')

    def _login_specific_accounts(self, accounts: list) -> None:
        if not accounts:
            return
        _v0 = self.ctx.login_accounts(accounts, mode='auto')
        if hasattr(self, 'pool_hint'):
            self.pool_hint.setText(f'已排队登录 {_v0} 个账号')

    def _rename_browser_cluster(self, accounts: list, current_title: str) -> None:
        if not accounts:
            return
        _v3, _v2 = QInputDialog.getText(self, '修改浏览器显示名称', f'为该浏览器（共 {len(accounts)} 个平台账号）设置统一浏览器名称：', text=current_title)
        if not _v2 or not _v3.strip():
            return
        _v1 = _v3.strip()
        for _v0 in accounts:
            _v0.browser_name = _v1
            _v0.label = _v1
            self.ctx.pool.update(_v0)
        self._refresh_dynamic(force=True)
        if hasattr(self, 'pool_hint'):
            self.pool_hint.setText(f'已将该浏览器（{len(accounts)} 个平台）统一命名为「{_v1}」')

    def _rename_account_label(self, account) -> None:
        if account is None:
            return
        _v0 = str(account.label or account.browser_name or account.id)
        _v3, _v2 = QInputDialog.getText(self, '修改浏览器/账号显示名称', f'为 {account.platform}/{account.id} 设置易识别的显示名称：', text=_v0)
        if not _v2:
            return
        _v1 = _v3.strip()
        account.label = _v1 or account.id
        self.ctx.pool.update(account)
        self._refresh_dynamic()
        if hasattr(self, 'pool_hint'):
            self.pool_hint.setText(f"已更新显示名称：{getattr(account, 'display_key', account.id)}")

    def _set_all_checked(self, checked: bool) -> None:
        self._pool_checked = {f'{_v0.platform}/{_v0.id}' for _v0 in self._visible_accounts()} if checked else set()
        self._refresh_dynamic()

    def _batch_login(self, all_visible: bool) -> None:
        _v0 = self._visible_accounts() if all_visible else self._checked_accounts()
        if not _v0:
            QMessageBox.information(self, '批量登录', '先勾选账号（或用「全部登录」）')
            return
        _v1 = self.ctx.login_accounts(_v0, mode='auto')
        self.pool_hint.setText(f'已排队登录 {_v1} 个账号（有凭据自动、无凭据转手动）')

    def _batch_open(self, all_visible: bool) -> None:
        _v0 = self._visible_accounts() if all_visible else self._checked_accounts()
        if not _v0:
            QMessageBox.information(self, '批量打开浏览器', '先勾选账号（或用「全部打开浏览器」）')
            return
        _v1 = self.ctx.open_browsers(_v0)
        self.pool_hint.setText(f'已排队打开 {_v1} 个浏览器窗口')

    def _add_account_in_folder(self, folder_key: str='') -> None:
        _v0 = str(folder_key or '')
        _v1 = self.__dict__.get('pool_workspace')
        if _v0 and _v1 is not None and (_v1.current_folder_key() != _v0):
            _v1.select_folder(_v0, emit_signal=True)
        self._add_account()

    def _on_pool_empty_context_menu(self, pos) -> None:
        _v2 = self.__dict__.get('pool_workspace')
        _v0 = _v2.current_folder_key() if _v2 is not None else ''
        _v1 = self._build_pool_blank_menu(_v0)
        _v1.exec(self.pool_empty_state.mapToGlobal(pos))

    def _build_pool_blank_menu(self, folder_key: str=''):
        from PySide6.QtWidgets import QMenu
        ws = self.__dict__.get('pool_workspace')
        _v8 = str(folder_key or (ws.current_folder_key() if ws is not None else '') or '')
        _v10 = self._visible_accounts()
        _v7 = self._checked_accounts()
        _v9 = QMenu(self)
        _v6 = f'+ 添加账号到「{_v8}」…' if _v8 else '+ 添加账号…'
        _v9.addAction(_v6, lambda *_a, target_fk=_v8: self._add_account_in_folder(target_fk))
        _v9.addAction('批量导入凭据…', lambda *_: self._import_credentials())
        _v9.addAction('备份导入…', lambda *_: self._import_backup())
        _v9.addAction('加密备份导出…', lambda *_: self._export_backup())
        _v9.addSeparator()
        _v4 = _v9.addAction(f'全选本页账号（{len(_v10)} 个）', lambda *_: self._set_all_checked(True))
        _v4.setEnabled(bool(_v10))
        _v5 = _v9.addAction('取消勾选', lambda *_: self._set_all_checked(False))
        _v5.setEnabled(bool(_v7))
        if ws is not None:
            _v1 = _v9.addAction('展开本页全部浏览器 ∨', lambda *_: ws.set_all_clusters_collapsed(False))
            _v0 = _v9.addAction('折叠本页全部浏览器 ›', lambda *_: ws.set_all_clusters_collapsed(True))
            _v1.setEnabled(bool(_v10))
            _v0.setEnabled(bool(_v10))
        _v9.addSeparator()
        _v3 = _v9.addAction('全部打开浏览器', lambda *_: self._batch_open(True))
        _v3.setEnabled(bool(_v10))
        _v2 = _v9.addAction('全部登录', lambda *_: self._batch_login(True))
        _v2.setEnabled(bool(_v10))
        _v9.addAction('解锁保险库…', lambda *_: self._unlock_vault())
        _v9.addAction('复制插件 API Token', lambda *_: self._copy_api_token_for_plugin())
        _v9.addSeparator()
        _v9.addAction('新建账号分组…', lambda *_: self._prompt_add_pool_folder())
        return _v9

    def _pool_context_menu(self, pos) -> None:
        self._pool_context_menu_for_table(self.pool_table, pos)

    def _pool_context_menu_for_table(self, table: QTableWidget, pos) -> None:
        from flow_studio.ui.ui_pool_grouped_view import CLUSTER_KEY_ROLE, ROW_KIND_ROLE
        if table is None:
            return
        _v8 = table.rowAt(pos.y())
        if _v8 < 0 or table.item(_v8, 1) is None:
            _v7 = table.property('afs_folder_key')
            _v9 = self.__dict__.get('pool_workspace')
            _v4 = str(_v7) if isinstance(_v7, str) else _v9.current_folder_key() if _v9 is not None else ''
            _v6 = self._build_pool_blank_menu(_v4)
            _v6.exec(table.viewport().mapToGlobal(pos))
            return
        table.selectRow(_v8)
        _v5 = table.item(_v8, 1)
        if _v5.data(ROW_KIND_ROLE) == 'cluster_header':
            _v3 = str(_v5.data(CLUSTER_KEY_ROLE) or '')
            _v1 = str(_v5.data(Qt.ItemDataRole.StatusTipRole) or '')
            _v2 = self._cluster_accounts_at_row(_v8, table)
            if not _v2:
                return
            _v6 = self._build_browser_cluster_menu(_v3, _v1, _v2)
            _v6.exec(table.viewport().mapToGlobal(pos))
            return
        _v0 = self._account_at_row(_v8, table)
        if _v0 is None:
            return
        _v6 = self._build_pool_menu(_v0)
        _v6.exec(table.viewport().mapToGlobal(pos))

    def _build_browser_cluster_menu(self, cluster_key: str, title: str, accounts: list):
        from PySide6.QtWidgets import QMenu
        ws = self.__dict__.get('pool_workspace')
        _v9 = bool(ws is not None and cluster_key in ws.collapsed_clusters)
        _v10 = QMenu(self)
        _v2 = ws.current_folder_key() if ws is not None else ''
        _v10.addAction(f'+ 添加账号到「{_v2}」…' if _v2 else '+ 添加账号…', lambda *_a, target_fk=_v2: self._add_account_in_folder(target_fk))
        _v10.addSeparator()
        if ws is not None:
            _v10.addAction('展开此浏览器平台列表 ∨' if _v9 else '折叠此浏览器平台列表 ›', lambda: ws.toggle_cluster_collapsed(cluster_key))
            _v10.addAction('展开本页全部浏览器 ∨', lambda: ws.set_all_clusters_collapsed(False))
            _v10.addAction('折叠本页全部浏览器 ›', lambda: ws.set_all_clusters_collapsed(True))
            _v10.addSeparator()
        _v10.addAction('修改此浏览器显示名称…', lambda: self._rename_browser_cluster(list(accounts), title))
        _v10.addAction('打开/置前此浏览器窗口', lambda: self.ctx.open_browser(accounts[0], True))
        _v10.addAction(f'批量登录此浏览器全部平台（{len(accounts)} 个）', lambda: self._login_specific_accounts(list(accounts)))
        _v10.addSeparator()
        _v10.addAction(f'勾选此浏览器全部平台（{len(accounts)} 个）', lambda: self._check_specific_accounts(list(accounts), True))
        _v10.addAction('取消勾选此浏览器全部平台', lambda: self._check_specific_accounts(list(accounts), False))
        _v10.addSeparator()
        _v3 = sorted({str(getattr(_v0, 'folder', '') or '默认分组').strip() or '默认分组' for _v0 in accounts})
        _v1 = _v3[0] if len(_v3) == 1 else '多个分组'
        _v6 = _v10.addMenu(f'移动此浏览器（{len(accounts)} 个平台）到账号分组（当前：{_v1}）…')
        for _v5 in self.ctx.pool.list_folders():
            _v4 = _v6.addAction(_v5, lambda _c=False, fn=_v5, ts=list(accounts): self._set_accounts_folder(ts, fn))
            _v4.setCheckable(True)
            _v4.setChecked(len(_v3) == 1 and _v1 == _v5)
        _v6.addSeparator()
        _v6.addAction('新建账号分组并移入…', lambda ts=list(accounts): self._prompt_custom_pool_folder(ts))
        _v8 = _v10.addMenu(f'统一设定此浏览器职责分组（{len(accounts)} 个平台）…')
        for _v7 in self.ctx.pool.list_groups():
            _v8.addAction(_v7, lambda _c=False, gn=_v7, ts=list(accounts): self._set_accounts_group(ts, gn))
        _v8.addSeparator()
        _v8.addAction('自定义职责分组…', lambda ts=list(accounts): self._prompt_custom_pool_group(ts))
        _v10.addSeparator()
        _v10.addAction(f'删除此浏览器下全部平台账号（{len(accounts)} 个）…', lambda ts=list(accounts): self._confirm_and_delete_accounts(ts))
        return _v10

    def _confirm_switch_to_current_browser(self, account) -> None:
        if account is None:
            return
        _v1 = f'{account.platform}/{account.id}'
        _v2 = str(getattr(account, 'plugin_instance_id', '') or '').strip() or '未绑定'
        _v0 = QMessageBox.question(self, '换到当前浏览器', f'确定将账号 {_v1} 迁移绑定到当前浏览器吗？\n\n• 原绑定浏览器实例：{_v2}\n' + ('• 确认后将复制一次性换绑链接，请在 2 分钟内粘贴到目标浏览器的地址栏打开（该账号绑定了专属配置档，不会自动打开页面）；\n' if getattr(account, 'chrome_profile_dir', '') else '• 确认后将签发一次性换绑票据并在当前浏览器打开绑定页面（同时复制一次性链接到剪贴板，也可粘贴到任意目标 Chrome 窗口打开）；\n') + '• 原账号的剩余额度、账号分组、职责分组及已指派任务全部保留不变。', QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes)
        if _v0 != QMessageBox.StandardButton.Yes:
            return
        _v3 = self.ctx.switch_account_to_current_browser(account, open_url=True)
        if _v3.get('reason') == 'account_busy':
            QMessageBox.warning(self, '换到当前浏览器', f'账号 {_v1} 正在执行任务，现在换浏览器会取错图片。\n请等任务完成或先取消任务，再换浏览器。')
            return
        if _v3.get('ok') and hasattr(self, 'pool_hint'):
            self.pool_hint.setText(f'{_v1} 的换绑链接已复制，请在 2 分钟内粘贴到目标浏览器打开' if _v3.get('needs_paste') else f'已为 {_v1} 签发一次性换绑票据并打开页面（链接已复制剪贴板，等待插件握手…）')

    def _build_pool_menu(self, account):
        from PySide6.QtWidgets import QMenu
        _v17 = self.ctx.browser.session_state(account.platform, account.id)
        _v14 = QMenu(self)
        _v18 = self.__dict__.get('pool_workspace')
        _v3 = _v18.current_folder_key() if _v18 is not None else ''
        _v14.addAction(f'+ 添加账号到「{_v3}」…' if _v3 else '+ 添加账号…', lambda *_a, target_fk=_v3: self._add_account_in_folder(target_fk))
        _v14.addSeparator()
        if getattr(account, 'is_attached', False):
            _v13 = getattr(account, 'attach_mode', 'plugin') == 'plugin'
            _v1 = [(f'重连浏览器（当前：{_v17}，' + ('插件通道' if _v13 else f'CDP {account.cdp_port}') + '）', lambda: self.ctx.open_browser(account, True)), ('重新绑定标签', lambda: self.ctx.rebind_attached(account))]
            if _v13:
                _v1.append(('换到当前浏览器…', lambda: self._confirm_switch_to_current_browser(account)))
            _v1.extend([('显示浏览器（置前）', lambda: self.ctx.show_browser(account)), ('隐藏浏览器（复用模式受限）', None), ('断开连接（不关用户浏览器）', lambda: self.ctx.close_browser(account)), None, ('登录账号（自动登录受限，转手动）', lambda: self.ctx.auto_login(account)), ('手动登录（在已有浏览器完成）', lambda: self.ctx.manual_login(account)), None, ('刷新真实点数', self._refresh_points), ('诊断探针', self._probe), None, ('复制账号标识', lambda: self._copy_text(f'{account.platform}/{account.id}')), ('修改显示名称…', lambda: self._rename_account_label(account)), ('复制插件 API Token', self._copy_api_token_for_plugin), None, ('删除此账号', lambda: self._confirm_and_delete_accounts([account]))])
        else:
            _v1 = [(f'启动浏览器（当前：{_v17}）', lambda: self.ctx.open_browser(account, True)), ('显示浏览器', lambda: self.ctx.show_browser(account)), ('隐藏浏览器', lambda: self.ctx.hide_browser(account)), ('关闭浏览器', lambda: self.ctx.close_browser(account)), None, ('登录账号（自动）', lambda: self.ctx.auto_login(account)), ('手动登录', lambda: self.ctx.manual_login(account)), None, ('编辑凭据（账号/密码/二步验证）', self._edit_credential), ('刷新真实点数', self._refresh_points), ('诊断探针', self._probe), None, ('复制账号标识', lambda: self._copy_text(f'{account.platform}/{account.id}')), ('修改显示名称…', lambda: self._rename_account_label(account)), ('复制插件 API Token', self._copy_api_token_for_plugin), None, ('删除此账号', lambda: self._confirm_and_delete_accounts([account]))]
        _v2 = self._checked_accounts()
        if len(_v2) > 1:
            _v1.append((f'删除已勾选账号（{len(_v2)} 个）', self._batch_delete_accounts))
        for _v5 in _v1:
            if _v5 is None:
                _v14.addSeparator()
            elif _v5[1] is None:
                _v0 = _v14.addAction(_v5[0])
                _v0.setEnabled(False)
            else:
                _v14.addAction(_v5[0], _v5[1])
        _v14.addSeparator()
        _v12 = _v2 if len(_v2) > 1 and account in _v2 else [account]
        _v4 = str(getattr(account, 'folder', '') or '默认分组').strip() or '默认分组'
        _v8 = _v14.addMenu(f'移动到账号分组（当前：{_v4}）')
        _v15 = self.ctx.pool.list_folders() if hasattr(self.ctx.pool, 'list_folders') else ['默认分组']
        for _v7 in _v15:
            _v6 = _v8.addAction(_v7, lambda _c=False, fn=_v7, ts=list(_v12): self._set_accounts_folder(ts, fn))
            _v6.setCheckable(True)
            _v6.setChecked(_v4 == _v7)
        _v8.addSeparator()
        _v8.addAction('新建账号分组并移入…', lambda ts=list(_v12): self._prompt_custom_pool_folder(ts))
        _v11 = _v14.addMenu(f"设定职责分组（当前：{account.group or '未分组'}）")
        _v16 = self.ctx.pool.list_groups() if hasattr(self.ctx.pool, 'list_groups') else ['生词组', '刷图组', '未分组']
        for _v10 in _v16:
            _v9 = _v11.addAction(_v10, lambda _c=False, gn=_v10, ts=list(_v12): self._set_accounts_group(ts, gn))
            _v9.setCheckable(True)
            _v9.setChecked((account.group or '未分组') == _v10)
        _v11.addSeparator()
        _v11.addAction('自定义职责分组…', lambda ts=list(_v12): self._prompt_custom_pool_group(ts))
        return _v14

    def _threadsafe_set_clipboard(self, text: str) -> bool:
        from PySide6.QtCore import QThread
        if not text:
            return False
        _v0 = QGuiApplication.instance()
        if _v0 is None:
            return False
        if QThread.currentThread() == _v0.thread():
            self._copy_text(text)
            return True
        if hasattr(self, '_clipboard_request'):
            safe_emit(self._clipboard_request, str(text))
            return True
        return False

    def _threadsafe_set_sensitive_clipboard(self, secret: str) -> bool:
        from PySide6.QtCore import QThread, QTimer
        from flow_studio.ui.ui_widgets import copy_sensitive_text
        if not secret:
            return False
        _v0 = QGuiApplication.instance()
        if _v0 is None:
            return False
        flash_cb = getattr(self, '_flash_copied', None)
        if QThread.currentThread() == _v0.thread():
            return copy_sensitive_text(str(secret), flash_cb)
        QTimer.singleShot(0, _v0, lambda s=str(secret): copy_sensitive_text(s, flash_cb))
        return True

    def _copy_api_token_for_plugin(self) -> None:
        from flow_studio.ui.ui_widgets import copy_sensitive_text
        _v0 = str(self.ctx.config.get('api.token', '') or '')
        if _v0:
            copy_sensitive_text(_v0, getattr(self, '_flash_copied', None))
            if hasattr(self, 'pool_hint'):
                self.pool_hint.setText('已复制 API Token（不留剪贴板历史）：点浏览器右上角插件图标粘贴保存即可连通')

    def _maybe_copy_token_on_auth_error(self, err_or_msg) -> bool:
        from flow_studio.ui.ui_widgets import set_clipboard_sensitive_text
        _v0 = getattr(err_or_msg, 'code', '')
        _v1 = str(err_or_msg or '')
        if _v0 == 'auth_failed' or 'HTTP 401' in _v1 or '复制到剪贴板' in _v1:
            _v2 = str(self.ctx.config.get('api.token', '') or '').strip()
            if _v2:
                return set_clipboard_sensitive_text(_v2)
        return False

    def _on_menu_feedback(self, title: str, msg: str, ok: bool) -> None:
        if not ok:
            self._maybe_copy_token_on_auth_error(msg)
        if hasattr(self, 'pool_hint'):
            self.pool_hint.setText(f'{title}：{msg.splitlines()[0]}')
        if not ok:
            QMessageBox.warning(self, title, msg)

    def delete_accounts(self, accounts, *, purge_local_data: bool=False) -> dict:
        _v4 = self.ctx.remove_accounts(accounts, purge_local_data=purge_local_data)
        for _v0 in _v4.get('removed', []):
            self._pool_checked.discard(_v0)
        self._refresh_dynamic()
        if hasattr(self, 'totp_panel'):
            self.totp_panel.set_account(self._selected_account())
        _v3 = _v4.get('removed', [])
        _v5 = _v4.get('skipped_busy', [])
        _v2 = []
        if _v3:
            _v2.append(f'已删除 {len(_v3)} 个账号')
        if _v5:
            _v2.append(f"跳过忙碌运行中 {len(_v5)} 个：{', '.join(_v5)}")
        _v1 = '；'.join(_v2) or '未删除任何账号'
        if hasattr(self, 'pool_hint'):
            self.pool_hint.setText(_v1)
        if hasattr(self, 'statusBar') and self.statusBar() is not None:
            self.statusBar().showMessage(_v1, 4000)
        return _v4

    def _delete_selected_account(self) -> None:
        _v0 = self._selected_or_cluster_accounts()
        if not _v0:
            _v0 = self._checked_accounts()
        if not _v0:
            QMessageBox.information(self, '删除账号', '请先在账号表中选中或勾选要删除的浏览器/账号。')
            return
        self._confirm_and_delete_accounts(_v0)

    def _batch_delete_accounts(self) -> None:
        _v0 = self._checked_accounts()
        if not _v0:
            QMessageBox.information(self, '批量删除账号', '请先勾选要删除的账号。')
            return
        self._confirm_and_delete_accounts(_v0)

    def _confirm_and_delete_accounts(self, accounts) -> None:
        from PySide6.QtWidgets import QCheckBox
        _v9 = []
        _v8 = set()
        for _v0 in list(accounts or []):
            if _v0 is None:
                continue
            _v4 = f'{_v0.platform}/{_v0.id}'
            if _v4 not in _v8:
                _v8.add(_v4)
                _v9.append(_v0)
        if not _v9:
            return
        _v5 = [f'• {_v0.platform}/{_v0.id}' + (f'（{_v0.label}）' if _v0.label and _v0.label != _v0.id else '') for _v0 in _v9[:8]]
        if len(_v9) > 8:
            _v5.append(f'… 等共 {len(_v9)} 个账号')
        _v1 = QMessageBox(self)
        _v1.setIcon(QMessageBox.Icon.Warning)
        _v1.setWindowTitle('确认删除账号')
        _v1.setText(f'确定从账号池删除以下 {len(_v9)} 个账号吗？\n\n' + '\n'.join(_v5) + '\n\n（正在运行任务的账号会自动保留不被强删）')
        _v6 = QCheckBox('同时清除本软件保存的凭据与独立浏览器缓存目录（不影响系统原 Chrome）', _v1)
        _v6.setChecked(True)
        _v1.setCheckBox(_v6)
        _v3 = _v1.addButton('确认删除', QMessageBox.ButtonRole.DestructiveRole)
        _v2 = _v1.addButton('取消', QMessageBox.ButtonRole.RejectRole)
        _v1.setDefaultButton(_v2)
        _v1.setEscapeButton(_v2)
        _v1.exec()
        if _v1.clickedButton() is not _v3:
            return
        _v7 = self.delete_accounts(_v9, purge_local_data=_v6.isChecked())
        if _v7.get('skipped_busy'):
            QMessageBox.warning(self, '部分忙碌账号未删除', '以下账号当前正在执行任务，已自动跳过保护：\n' + '\n'.join(_v7['skipped_busy']) + '\n\n请先停止或等待对应任务完成后再删除。')

    def _add_attached_profiles(self, platform, profiles, base_port: int, attach_mode: str='cdp', *, auto_infer_platform: bool=False) -> int:
        from flow_studio.core.account_pool import Account, new_account_defaults
        from flow_studio.platforms import get_meta, registered_platforms
        from flow_studio.ui.ui_chrome_profiles import infer_platform_from_profile_name
        _v15 = str(attach_mode or 'cdp').strip().lower()
        if _v15 not in ('cdp', 'plugin'):
            _v15 = 'cdp'
        _v27 = [_v13.id for _v13 in registered_platforms() if _v13.capabilities.requires_account]
        _v4: dict[str, set[str]] = {}
        _v26 = {int(_v0.cdp_port) for _v0 in self.ctx.pool.list() if getattr(_v0, 'is_attached', False) and int(_v0.cdp_port or 0) > 0}

        def _home_url_for(plat_id: str) -> str:
            try:
                _v0 = get_meta(plat_id)
                return str(self.ctx.config.get(f'platforms.{plat_id}.url', '') or '') or _v0.home_url
            except Exception:
                return ''
        _v7 = []
        _v14 = []
        _v17 = int(base_port)
        _v16 = getattr(self.ctx, 'next_account_id', self.ctx.pool.next_account_id)
        for _v21 in profiles:
            _v20 = str(_v21.get('name') or '').strip()
            _v8 = str(platform or 'flow')
            if auto_infer_platform and _v20:
                _v11 = infer_platform_from_profile_name(_v20, _v27)
                if _v11:
                    _v8 = _v11
            _v18 = _v4.setdefault(_v8, set())
            _v3 = _v16(_v8, extra_reserved=_v18)
            _v18.add(_v3)
            while _v17 in _v26 and _v17 < 65535:
                _v17 += 1
            _v19 = _v17 if _v15 == 'cdp' else 0
            if _v15 == 'cdp':
                _v26.add(_v19)
                _v17 = _v19 + 1
            _v23 = str(_v21.get('user_data_dir', '') or '')
            _v22 = str(_v21.get('dir', '') or '')
            _v10 = _home_url_for(_v8)
            _v12 = _v10
            if _v15 == 'plugin' and _v10:
                from flow_studio.core import attach as attach_mod
                _v6 = getattr(self.ctx, 'extension_bridge', None)
                _v1 = f'{_v8}/{_v3}'
                _v5 = _v6.authorize_account_rebind(_v1) if _v6 is not None and hasattr(_v6, 'authorize_account_rebind') else ''
                _v12 = attach_mod.append_fs_account_param(_v10, _v1, bind_token=_v5)
            _v24 = self.ctx.launch_attached_profile(_v19 or int(base_port), _v23, _v22, url=_v12, attach_mode=_v15)
            _v9 = str(_v24.get('effective_user_data_dir') or _v23)
            _v2 = Account(id=_v3, platform=_v8, label=_v20 or _v3, folder=self._active_target_folder_for_new_account(), email=_v21.get('email', ''), source='attached', cdp_port=_v19, attach_mode=_v15, chrome_profile_dir=_v22, chrome_user_data_dir=_v9, browser_name=_v20, **new_account_defaults(_v8, self.ctx.config.get))
            self.ctx.pool.add(_v2)
            _v7.append(_v2)
            _v25 = f'端口 {_v19}' if _v15 == 'cdp' else '插件通道'
            _v14.append(f"【{_v8.upper()}】{_v21.get('name')}（{_v8}/{_v3}，{_v25}）：" + (_v24.get('message') or '已接入' if _v24.get('ok') else _v24.get('message', '未接入')))
        self.pool_hint.setText(f'已建 {len(_v7)} 个复用浏览器账号，右键「重连浏览器」可重新接入')
        QMessageBox.information(self, '复用 Chrome 配置档', '\n'.join(_v14))
        return len(_v7)

    def _add_account_base_form(self, form):
        from types import SimpleNamespace
        from flow_studio.ui.ui_widgets import LabeledComboBox, PasswordLineEdit
        _v5 = LabeledComboBox([(f'{_v3.name} ({_v3.id})', _v3.id) for _v3 in registered_platforms() if _v3.capabilities.requires_account], tooltip='账号平台（Codex 为 CLI 平台，无账号池，终端 codex login 登录）', category='平台')
        _v5.set_value(self.platform_combo.currentData() or 'flow')
        form.addRow('平台', _v5)
        _v6 = LabeledComboBox([('自养账号（独立 profile）', 'managed'), ('复用已有浏览器（选配置档）', 'attached')], tooltip='账号来源', category='来源')
        _v6.setToolTip('复用模式：插件通道（主推，已打开已登录浏览器装插件直接复用）或 CDP 调试端口接入；指纹/代理跟随该浏览器，不能隐藏窗口，关闭只断开连接。调度/冷却/积分/收藏/下载照常。')
        form.addRow('账号来源', _v6)
        _v2 = QLineEdit()
        _v2.setClearButtonEnabled(True)
        _v2.setPlaceholderText('备注名（可空，默认用邮箱/编号）')
        form.addRow('备注名', _v2)
        _v0 = QLineEdit()
        _v0.setClearButtonEnabled(True)
        _v0.setPlaceholderText('登录邮箱（自动登录必填）')
        _v0.setToolTip('自动登录用的账号邮箱；手动登录可不填')
        form.addRow('账号（邮箱）', _v0)
        _v4 = PasswordLineEdit()
        _v4.setToolTip('登录密码，加密存保险库（眼睛按钮显隐）')
        form.addRow('密码', _v4)
        totp_edit = PasswordLineEdit()
        totp_edit.setToolTip('二步验证 TOTP 密钥 base32；无 2FA 留空')
        form.addRow('二步验证密钥', totp_edit)
        preview = QLabel('无 2FA')
        form.addRow('验证码预览', preview)

        def refresh_preview():
            _v0 = totp_edit.text().strip()
            if not _v0:
                preview.setText('无 2FA')
                return
            try:
                from flow_studio.core.login_manager import totp as totp_code
                preview.setText(f'当前验证码 {totp_code(_v0)}')
            except Exception:
                preview.setText('⚠ 密钥不合法')
        totp_edit.textChanged.connect(lambda *_: refresh_preview())
        _v1 = QLabel('凭据加密存入保险库；保险库未解锁时会先引导解锁。')
        form.addRow(_v1)
        return SimpleNamespace(platform_combo=_v5, source_combo=_v6, label_edit=_v2, email_edit=_v0, password_edit=_v4, totp_edit=totp_edit, preview=preview, hint=_v1)

    def _add_account_attach_form(self, form, f) -> None:
        from flow_studio.ui.ui_widgets import LabeledComboBox
        _v2 = QHBoxLayout()
        _v12 = QSpinBox()
        _v12.setRange(1, 65535)
        _v12.setValue(int(self.ctx.config.get('browser.attach_default_port', 9222)))
        _v12.setToolTip('已有浏览器的 CDP 调试端口（仅本机）')
        _v11 = QLabel('CDP 端口')
        _v2.addWidget(_v11)
        _v2.addWidget(_v12)
        _v14 = QPushButton('自动探测端口')
        _v14.setToolTip('扫描常用端口上已开的 CDP 浏览器')
        _v10 = QPushButton('一键启动带调试端口的 Chrome')
        _v10.setToolTip('使用全新空白独立目录启动 Chrome 并开调试端口（绝不复制系统默认配置档的 Cookie 与密码）；在该独立窗口中单独登录目标生图站点后长期复用')
        _v9 = QPushButton('复制启动命令')
        _v9.setToolTip('复制空白独立目录启动命令文本，可存为快捷方式脚本')
        _v13 = QPushButton('选择 Chrome 配置档…')
        _v13.setToolTip('枚举本机 Chrome 配置档并以插件通道打开复用（无需调试端口、绝不复制任何用户配置档文件）')
        _v2.addWidget(_v13)
        _v2.addWidget(_v14)
        _v2.addWidget(_v10)
        _v2.addWidget(_v9)
        _v3 = QWidget()
        _v3.setLayout(_v2)
        _v1 = LabeledComboBox([('插件通道（主推：配套插件直接复用，无需调试端口、不复制配置档）', 'plugin'), ('CDP 调试端口（仅限空白独立目录或多开/指纹浏览器）', 'cdp')], tooltip='复用通道', category='通道')
        form.addRow('复用通道', _v1)
        _v7 = QHBoxLayout()
        _v7.setContentsMargins(0, 0, 0, 0)
        _v4 = QLineEdit(str(self.ctx.config.get('browser.attach_chrome_path', '') or ''))
        _v4.setClearButtonEnabled(True)
        _v4.setPlaceholderText('留空自动探测（可自定义外装 Chrome 程序或 macOS .app）')
        _v6 = QPushButton('选择程序…')
        _v6.setToolTip('手动指定外装 Chrome / Chromium 安装程序（macOS 支持选 .app）')
        _v7.addWidget(_v4, 1)
        _v7.addWidget(_v6)
        _v8 = QWidget()
        _v8.setLayout(_v7)
        _v5 = QLabel('浏览器程序')
        form.addRow(_v5, _v8)
        _v18 = QHBoxLayout()
        _v18.setContentsMargins(0, 0, 0, 0)
        _v15 = QLineEdit(str(self.ctx.config.get('browser.chrome_user_data_dir', '') or ''))
        _v15.setClearButtonEnabled(True)
        _v15.setPlaceholderText('留空自动探测（找不到 User Data 时可手动选择配置档目录）')
        _v17 = QPushButton('选择目录…')
        _v17.setToolTip('手动选择 Chrome User Data 根目录或自定义独立配置档目录')
        _v18.addWidget(_v15, 1)
        _v18.addWidget(_v17)
        _v19 = QWidget()
        _v19.setLayout(_v18)
        _v16 = QLabel('配置档目录')
        form.addRow(_v16, _v19)
        form.addRow(_v3)
        _v0 = QLabel('主推「插件通道」：已安装 extension/ 配套插件的浏览器打开已登录生图网页即会自动发现入池，也可点「选择 Chrome 配置档…」按配置档建号；全程强 Token 鉴权、仅限 3 个生图平台白名单域名、零调试端口暴露、绝不复制任何 Cookie 或密码文件。')
        _v0.setWordWrap(True)
        form.addRow(_v0)
        f.attach_widget = _v3
        f.attach_hint = _v0
        f.attach_mode_combo = _v1
        f.chrome_exe_label = _v5
        f.chrome_exe_widget = _v8
        f.chrome_exe_edit = _v4
        f.chrome_exe_pick = _v6
        f.udd_label = _v16
        f.udd_widget = _v19
        f.udd_edit = _v15
        f.udd_pick = _v17
        f.port_label = _v11
        f.port_spin = _v12
        f.scan_btn = _v14
        f.launch_btn = _v10
        f.copy_cmd_btn = _v9
        f.profile_btn = _v13

    def _add_account_wire(self, dlg, f) -> list:
        from PySide6.QtWidgets import QDialog

        def refresh_source():
            from flow_studio.core.attach import CDP_SECURITY_NOTE
            _v0 = f.source_combo.currentData() == 'attached'
            _v2 = f.attach_mode_combo.currentData() or 'plugin' if _v0 else 'plugin'
            _v1 = _v0 and _v2 == 'cdp'
            f.attach_widget.setVisible(_v0)
            f.attach_hint.setVisible(_v0)
            f.attach_mode_combo.setVisible(_v0)
            for _v3 in (f.chrome_exe_label, f.chrome_exe_widget, f.udd_label, f.udd_widget):
                _v3.setVisible(_v0)
            for _v3 in (f.port_label, f.port_spin, f.scan_btn, f.launch_btn, f.copy_cmd_btn):
                _v3.setVisible(_v1)
            f.profile_btn.setVisible(_v0 and (not _v1))
            if _v0:
                f.attach_hint.setText('CDP 通道仅限空白独立目录或自建多开/指纹浏览器端口：为保护全站 Cookie 与保存的密码，系统默认 Chrome 配置档禁止复制或开启 CDP 端口（日常已登录浏览器请切回上方「插件通道」）。\n' + CDP_SECURITY_NOTE if _v1 else '主推「插件通道」：已安装 extension/ 配套插件的浏览器打开已登录生图网页即会自动发现入池，也可点「选择 Chrome 配置档…」按配置档建号；全程强 Token 鉴权、仅限 3 个生图平台白名单域名、零调试端口暴露、绝不复制任何 Cookie 或密码文件。')
            for _v3 in (f.email_edit, f.password_edit, f.totp_edit, f.preview):
                _v3.setEnabled(not _v0)
            f.hint.setText('复用模式无需填凭据：登录态直接通过配套插件或独立调试浏览器复用。' if _v0 else '凭据加密存入保险库；保险库未解锁时会先引导解锁。')
        selected_profiles: list[dict] = []
        f.manual_platform_locked = False
        _auto_setting_plat = {'busy': False}
        valid_plat_ids = [_v0.id for _v0 in registered_platforms() if _v0.capabilities.requires_account]

        def _update_selected_profiles_hint() -> None:
            if not selected_profiles:
                return
            from flow_studio.platforms import get_meta
            from flow_studio.ui.ui_chrome_profiles import infer_platform_from_profile_name
            _v0 = str(f.platform_combo.currentData() or 'flow')
            try:
                _v1 = f'{get_meta(_v0).name} ({_v0})'
            except Exception:
                _v1 = _v0
            _v2 = '、'.join((str(_v3.get('name') or '') for _v3 in selected_profiles))
            if not f.manual_platform_locked and len(selected_profiles) > 1:
                _v5 = [infer_platform_from_profile_name(_v3.get('name', ''), valid_plat_ids) or _v0 for _v3 in selected_profiles]
                if len(set(_v5)) > 1:
                    _v4 = '、'.join((f"{_v3.get('name')}→{pl.upper()}" for _v3, pl in zip(selected_profiles, _v5)))
                    f.hint.setText(f'已选 {len(selected_profiles)} 个配置档（按名称智能匹配平台：{_v4}；如需统一指定单一平台请在第一行手动切换「平台」）')
                    return
            f.hint.setText(f'已选 {len(selected_profiles)} 个配置档：{_v2} → 目标平台：【{_v1}】（确定后打开对应网页；如需其他平台请在第一行切换「平台」）')

        def _on_platform_manually_changed(*_):
            if not _auto_setting_plat['busy']:
                f.manual_platform_locked = True
            _update_selected_profiles_hint()
        f.platform_combo.changed.connect(_on_platform_manually_changed)

        def _save_custom_chrome_exe(raw_val: str) -> str:
            from flow_studio.core import attach as attach_mod
            _v0 = str(raw_val or '').strip()
            if _v0:
                _v0 = attach_mod.resolve_browser_executable(_v0)
                if f.chrome_exe_edit.text() != _v0:
                    f.chrome_exe_edit.setText(_v0)
            self.ctx.config.set('browser.attach_chrome_path', _v0)
            return _v0

        def _save_custom_udd(raw_val: str) -> str:
            _v0 = str(raw_val or '').strip()
            self.ctx.config.set('browser.chrome_user_data_dir', _v0)
            return _v0
        f.chrome_exe_edit.editingFinished.connect(lambda: _save_custom_chrome_exe(f.chrome_exe_edit.text()))
        f.udd_edit.editingFinished.connect(lambda: _save_custom_udd(f.udd_edit.text()))

        def on_pick_chrome_exe():
            import sys as _sys
            from PySide6.QtWidgets import QFileDialog
            _v1 = f.chrome_exe_edit.text().strip() or ('/Applications' if _sys.platform == 'darwin' else '')
            _v0 = ''
            if _sys.platform == 'darwin':
                _v0 = QFileDialog.getExistingDirectory(dlg, '选择外装 Chrome / Chromium .app 应用包', _v1)
                if not _v0:
                    _v0, _ = QFileDialog.getOpenFileName(dlg, '选择浏览器可执行文件', _v1)
            else:
                _v0, _ = QFileDialog.getOpenFileName(dlg, '选择外装 Chrome 可执行程序', _v1)
            if _v0:
                _save_custom_chrome_exe(_v0)
        f.chrome_exe_pick.clicked.connect(on_pick_chrome_exe)

        def on_pick_udd_dir() -> str:
            from PySide6.QtWidgets import QFileDialog
            _v0 = QFileDialog.getExistingDirectory(dlg, '选择 Chrome User Data 或自定义配置档目录', f.udd_edit.text().strip() or '')
            if _v0:
                f.udd_edit.setText(_v0)
                _save_custom_udd(_v0)
                selected_profiles.clear()
            return _v0
        f.udd_pick.clicked.connect(lambda *_: on_pick_udd_dir())

        def on_pick_profiles():
            from flow_studio.core import attach as attach_mod
            from flow_studio.ui.ui_chrome_profiles import ChromeProfilePicker, infer_platform_from_profile_name
            _save_custom_chrome_exe(f.chrome_exe_edit.text())
            _v2 = _save_custom_udd(f.udd_edit.text())
            _v7 = attach_mod.list_chrome_profiles(_v2 or None)
            if not _v7:
                _v0 = QMessageBox(dlg)
                _v0.setIcon(QMessageBox.Icon.Information)
                _v0.setWindowTitle('未探测到 Chrome 配置档')
                _v0.setText('未在默认位置找到 Chrome User Data 配置档目录。\n可点击「手动选择配置档目录…」指定外装 Chrome 的配置档文件夹。')
                _v5 = _v0.addButton('手动选择配置档目录…', QMessageBox.ButtonRole.AcceptRole)
                _v0.addButton('取消', QMessageBox.ButtonRole.RejectRole)
                _v0.exec()
                if _v0.clickedButton() is _v5:
                    _v1 = on_pick_udd_dir()
                    if _v1:
                        _v7 = attach_mod.list_chrome_profiles(_v1)
                if not _v7:
                    return
            _v6 = ChromeProfilePicker(_v7, dlg)
            _v6.set_checked([_v4['dir'] for _v4 in selected_profiles])
            if _v6.exec() == QDialog.DialogCode.Accepted:
                selected_profiles[:] = _v6.selected_profiles()
                if selected_profiles:
                    if not f.manual_platform_locked:
                        _v3 = {infer_platform_from_profile_name(_v4.get('name', ''), valid_plat_ids) for _v4 in selected_profiles} - {''}
                        if len(_v3) == 1:
                            _v8 = next(iter(_v3))
                            _auto_setting_plat['busy'] = True
                            try:
                                f.platform_combo.set_value(_v8)
                            finally:
                                _auto_setting_plat['busy'] = False
                    _update_selected_profiles_hint()
        f.profile_btn.clicked.connect(on_pick_profiles)

        def on_mode_changed(*_):
            if (f.attach_mode_combo.currentData() or 'plugin') == 'cdp':
                selected_profiles.clear()
            refresh_source()
        f.attach_mode_combo.changed.connect(on_mode_changed)

        def on_source_changed(*_):
            refresh_source()
        f.source_combo.changed.connect(on_source_changed)
        refresh_source()

        def on_scan():
            f.scan_btn.setEnabled(False)
            f.scan_btn.setText('探测中…')
            self._cdp_scan_ctx = (dlg, f.port_spin, f.scan_btn)
            run_in_background(self.ctx.scan_cdp_browsers, self._on_cdp_scan_done)
        f.scan_btn.clicked.connect(on_scan)

        def on_launch():
            f.launch_btn.setEnabled(False)
            f.launch_btn.setText('启动中…')
            self._cdp_launch_ctx = (dlg, f.launch_btn)
            port = f.port_spin.value()
            run_in_background(lambda: self.ctx.launch_attached_chrome(port), self._on_cdp_launch_done)
        f.launch_btn.clicked.connect(on_launch)

        def on_copy_cmd():
            from flow_studio.core import attach as attach_mod
            _v1 = attach_mod.find_chrome_executable(str(self.ctx.config.get('browser.attach_chrome_path', '') or '')) or 'chrome.exe'
            _v2 = self.ctx.dirs.data_dir / 'attached_profiles' / f'port_{f.port_spin.value()}'
            _v0 = attach_mod.chrome_launch_command(_v1, f.port_spin.value(), _v2)
            self._copy_text(attach_mod.launch_script_text(_v0))
            QMessageBox.information(dlg, '复制启动命令', '已复制：存为 .bat 双击即可带调试端口启动 Chrome。')
        f.copy_cmd_btn.clicked.connect(on_copy_cmd)
        return selected_profiles

    def _add_account_submit(self, f, selected_profiles) -> None:
        from flow_studio.core.account_pool import Account, new_account_defaults
        _v10 = f.platform_combo.currentData() or 'flow'
        _v2 = f.attach_mode_combo.currentData() or 'plugin'
        if f.source_combo.currentData() == 'attached' and selected_profiles:
            self._add_attached_profiles(_v10, selected_profiles, f.port_spin.value(), attach_mode=_v2, auto_infer_platform=not getattr(f, 'manual_platform_locked', True))
            self._refresh_dynamic()
            return
        _v6 = f.email_edit.text().strip()
        _v9 = f.password_edit.text()
        _v12 = f.totp_edit.text().strip()
        _v8 = getattr(self.ctx, 'next_account_id', self.ctx.pool.next_account_id)
        _v1 = _v8(_v10)
        _v4 = new_account_defaults(_v10, self.ctx.config.get)
        _v11 = f.source_combo.currentData() or 'managed'
        _v3 = f.port_spin.value() if _v11 == 'attached' and _v2 == 'cdp' else 0
        _v0 = Account(id=_v1, platform=_v10, label=f.label_edit.text().strip() or _v6 or _v1, folder=self._active_target_folder_for_new_account(), email=_v6, source=_v11, cdp_port=_v3, attach_mode=_v2, **_v4)
        self.ctx.pool.add(_v0)
        if _v11 == 'attached':
            _v7 = f'CDP {_v3}' if _v2 == 'cdp' else '插件通道'
            self.pool_hint.setText(f'已添加复用浏览器账号 {_v10}/{_v1}（{_v7}），右键「重连浏览器」检查连通性；登录态复用已有会话')
        elif _v6 or _v9 or _v12:
            if not self.ctx.vault.unlocked:
                self._unlock_vault()
            if self.ctx.vault.unlocked:
                try:
                    self.ctx.update_credential(_v10, _v1, _v6, _v9, _v12)
                    self.pool_hint.setText(f'已添加 {_v10}/{_v1}，凭据已加密保存，可右键「登录账号（自动）」')
                except ValueError as _v5:
                    QMessageBox.warning(self, '凭据未保存', f'账号已添加，但凭据校验失败：{_v5}\n可右键「编辑凭据」修正后保存。')
            else:
                QMessageBox.information(self, '凭据未保存', '保险库未解锁，账号已添加但凭据未保存；解锁后右键「编辑凭据」补填。')
        self._refresh_dynamic()

    def _add_account(self) -> None:
        from PySide6.QtWidgets import QDialog, QDialogButtonBox
        _v1 = QDialog(self)
        _v1.setWindowTitle('添加账号')
        _v3 = QFormLayout(_v1)
        _v2 = self._add_account_base_form(_v3)
        self._add_account_attach_form(_v3, _v2)
        _v4 = self._add_account_wire(_v1, _v2)
        _v0 = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        _v0.accepted.connect(_v1.accept)
        _v0.rejected.connect(_v1.reject)
        _v3.addRow(_v0)
        if _v1.exec() != QDialog.DialogCode.Accepted:
            return
        self._add_account_submit(_v2, _v4)

    def _password_dialog(self, title: str, label: str):
        from PySide6.QtWidgets import QDialog, QDialogButtonBox
        from flow_studio.ui.ui_widgets import PasswordLineEdit
        _v1 = QDialog(self)
        _v1.setWindowTitle(title)
        _v3 = QVBoxLayout(_v1)
        _v3.addWidget(QLabel(label))
        _v2 = PasswordLineEdit()
        _v2.setToolTip('口令默认隐藏，点右侧眼睛可显示核对')
        _v3.addWidget(_v2)
        _v0 = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        _v0.accepted.connect(_v1.accept)
        _v0.rejected.connect(_v1.reject)
        _v3.addWidget(_v0)
        _v4 = _v1.exec() == QDialog.DialogCode.Accepted
        return (_v2.text(), _v4)

    def _unlock_vault(self) -> None:
        _v2, _v1 = self._password_dialog('解锁保险库', '主口令（首次设置请牢记，丢失无法恢复）')
        if _v1 and _v2:
            try:
                _v3 = getattr(self.ctx, 'unlock_vault', None)
                if _v3 is not None:
                    _v3(_v2)
                else:
                    self.ctx.vault.unlock(_v2)
                QMessageBox.information(self, '保险库', '已解锁')
            except ValueError as _v0:
                QMessageBox.warning(self, '解锁失败', str(_v0))

    def _on_drop_pool_files(self, paths: list[str], _text: str, _event=None) -> None:
        for _v0 in paths:
            if Path(_v0).suffix.lower() == '.enc':
                self._import_backup(_v0)
            else:
                self.import_credential_file(_v0)

    def import_credential_file(self, path: str) -> int:
        try:
            _v5 = Path(path).read_text(encoding='utf-8-sig', errors='replace')
        except OSError as _v1:
            QMessageBox.warning(self, '导入凭据', f'读取失败：{_v1}')
            return 0
        _v6 = _v5
        if Path(path).suffix.lower() == '.json':
            try:
                _v0 = json.loads(_v5)
            except json.JSONDecodeError as _v1:
                QMessageBox.warning(self, '导入凭据', f'JSON 解析失败：{_v1}')
                return 0
            _v4 = []
            _v2 = _v0 if isinstance(_v0, list) else [{'email': _v3, **(_v7 or {})} for _v3, _v7 in _v0.items()] if isinstance(_v0, dict) else []
            for item in _v2:
                if isinstance(item, dict) and item.get('email'):
                    _v4.append('\t'.join((str(item.get(_v3, '')) for _v3 in ('email', 'password', 'totp_secret'))))
            _v6 = '\n'.join(_v4)
        return self._import_credentials(_v6)

    def _import_credentials(self, text: str | None=None) -> int:
        if not isinstance(text, str):
            text = None
        if not self.ctx.vault.unlocked:
            QMessageBox.information(self, '提示', '先解锁保险库')
            return 0
        if text is None:
            text, _v6 = QInputDialog.getMultiLineText(self, '批量导入凭据', '每行：邮箱 密码 [2FA密钥]（支持表格粘贴，也可把 txt/csv/json 文件拖到账号表）')
            if not _v6 or not text.strip():
                return 0
        _v8 = self.platform_combo.currentData() or 'flow'
        from flow_studio.core.login_manager import parse_account_lines
        _v3 = {_v0.email for _v0 in self.ctx.pool.list(_v8)}
        _v7 = [_v4.email for _v4 in parse_account_lines(text) if _v4.email in _v3]
        _v5 = 'overwrite'
        if _v7:
            _v1 = QMessageBox.question(self, '账号已存在', f'{len(_v7)} 个账号已存在（如 {_v7[0]}）。\n选「是」覆盖已有凭据（新密码生效）；选「否」合并：已存在账号保留旧密码（及旧 2FA），新密码不生效，只补空字段，如需更新密码请选覆盖。取消则中止导入。', QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel)
            if _v1 == QMessageBox.StandardButton.Cancel:
                return 0
            _v5 = 'overwrite' if _v1 == QMessageBox.StandardButton.Yes else 'merge'
        _v2 = self.ctx.import_credentials(text, _v8, mode=_v5)
        QMessageBox.information(self, '导入完成', f'导入 {_v2} 个账号凭据')
        self._refresh_dynamic()
        return _v2

    def _edit_credential(self) -> None:
        _v0 = self._selected_account()
        if _v0 is None:
            QMessageBox.information(self, '编辑凭据', '先选中一个账号')
            return
        if not self.ctx.vault.unlocked:
            QMessageBox.information(self, '编辑凭据', '先解锁保险库')
            return
        from PySide6.QtWidgets import QDialog, QDialogButtonBox
        from flow_studio.ui.ui_widgets import PasswordLineEdit
        _v2 = self.ctx.vault.get_credential(f'{_v0.platform}/{_v0.id}') or {}
        _v3 = QDialog(self)
        _v3.setWindowTitle(f'编辑凭据 {_v0.platform}/{_v0.id}')
        _v6 = QFormLayout(_v3)
        _v5 = QLineEdit(_v2.get('email', _v0.email))
        _v5.setClearButtonEnabled(True)
        _v5.setToolTip('登录邮箱')
        _v6.addRow('邮箱', _v5)
        _v7 = PasswordLineEdit(_v2.get('password', ''))
        _v7.setToolTip('登录密码（眼睛按钮显隐）')
        _v6.addRow('密码', _v7)
        totp_edit = PasswordLineEdit(_v2.get('totp_secret', ''))
        totp_edit.setToolTip('TOTP 密钥 base32；清空 = 无 2FA')
        _v6.addRow('TOTP 密钥', totp_edit)
        preview = QLabel('')
        _v6.addRow('验证码预览', preview)

        def refresh_preview():
            _v0 = totp_edit.text().strip()
            if not _v0:
                preview.setText('无 2FA')
                return
            try:
                from flow_studio.core.login_manager import totp as totp_code
                preview.setText(f'当前验证码 {totp_code(_v0)}')
            except Exception:
                preview.setText('⚠ 密钥不合法')
        totp_edit.textChanged.connect(lambda *_: refresh_preview())
        refresh_preview()
        _v1 = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        _v1.accepted.connect(_v3.accept)
        _v1.rejected.connect(_v3.reject)
        _v6.addRow(_v1)
        if _v3.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self.ctx.update_credential(_v0.platform, _v0.id, _v5.text().strip(), _v7.text(), totp_edit.text())
        except ValueError as _v4:
            QMessageBox.warning(self, '保存失败', str(_v4))
            return
        self.totp_panel.set_account(_v0)
        self.statusBar().showMessage('凭据已保存（加密落盘）', 3000)
        self._refresh_dynamic()

    def _manual_login(self) -> None:
        _v0 = self._selected_account()
        if _v0:
            self.ctx.manual_login(_v0)

    def _auto_login(self) -> None:
        _v0 = self._selected_account()
        if _v0:
            self.ctx.auto_login(_v0)

    def _refresh_points(self) -> None:
        account = self._selected_account()
        if not account:
            self.pool_hint.setText('先选中一个账号再刷新真实点数')
            return
        self.pool_hint.setText(f'正在读取 {account.platform}/{account.id} 真实点数…')
        points_sig = self._points_result
        self.ctx.browser.submit(self.ctx.browser.refresh_points(account.platform, account.id, estimate=account.points), on_done=lambda err, res: safe_emit(points_sig, err, res, account))

    def _on_points_done(self, err, res, account) -> None:
        if err is not None or not res:
            _v0 = self._maybe_copy_token_on_auth_error(err)
            _v5 = '；已自动将 API Token 复制到剪贴板' if _v0 else ''
            self.pool_hint.setText(f'真实点数读取失败：{err}（保留台账估算{_v5}）')
            return
        _v4 = str(res.get('source') or '')
        _v2 = res.get('points')
        _v1 = {'real_balance': '头像菜单真实读数', 'page_text': '页面真实读数', 'real_reading': '平台真实读数', 'ledger_estimate': '台账估算（探测未读到）'}
        if _v4 == 'ledger_estimate' or _v2 is None:
            self.pool_hint.setText(f'{account.id} 未读到真实点数，保留台账估算 {account.points:.0f} 点（来源 ledger_estimate）')
            return
        _v3 = res.get('quota') or {}
        if _v3:
            self.ctx.pool.correct_quota(account, _v3)
        else:
            self.ctx.pool.correct_points(account, float(_v2), source=_v4)
        self.pool_hint.setText(f'{account.id} 真实点数 {float(_v2):.0f} 点已校准台账（来源 {_v4}：{_v1.get(_v4, _v4)}）')
        self._refresh_dynamic()

    def _probe(self) -> None:
        _v0 = self._selected_account()
        if not _v0:
            self.pool_hint.setText('先选中一个账号再运行诊断探针')
            return
        self.pool_hint.setText('探针运行中（只读定位，不点击不提交）…')
        probe_sig = self._probe_result
        self.ctx.browser.submit(self.ctx.browser.probe(_v0.platform, _v0.id), on_done=lambda err, res: safe_emit(probe_sig, err, res))

    def _on_probe_done(self, err, res) -> None:
        if err is not None or not res:
            _v0 = self._maybe_copy_token_on_auth_error(err)
            _v1 = '\n（已自动将当前主程序 API Token 复制到剪贴板，直接点浏览器插件图标 Ctrl+V 粘贴保存即可！）' if _v0 else ''
            self.pool_hint.setText(f'探针失败：{err}')
            QMessageBox.warning(self, '诊断探针', f'探针失败：{err}{_v1}')
            return
        from flow_studio.core.probe_report import format_probe_report, probe_summary
        self.pool_hint.setText(probe_summary(res))
        self._show_probe_report(format_probe_report(res))

    def _show_probe_report(self, text: str) -> None:
        from PySide6.QtWidgets import QDialog
        _v2 = QDialog(self)
        _v2.setWindowTitle('诊断探针报告')
        _v2.resize(720, 560)
        _v3 = QVBoxLayout(_v2)
        _v6 = QPlainTextEdit(text)
        _v6.setReadOnly(True)
        _v6.setToolTip('完整命中报告；复制或保存后发回即可按报告校准，报告不含凭据')
        _v3.addWidget(_v6)
        _v4 = QHBoxLayout()
        _v1 = QPushButton('复制报告')
        _v1.setToolTip('复制完整报告到剪贴板')
        _v1.clicked.connect(lambda: QGuiApplication.clipboard().setText(text))
        _v5 = QPushButton('保存报告…')
        _v5.setToolTip('保存为文本文件')
        _v5.clicked.connect(lambda: self._save_probe_report(text))
        _v0 = QPushButton('关闭')
        _v0.clicked.connect(_v2.close)
        _v4.addWidget(_v1)
        _v4.addWidget(_v5)
        _v4.addStretch(1)
        _v4.addWidget(_v0)
        _v3.addLayout(_v4)
        self._probe_dialog = _v2
        _v2.show()

    def _save_probe_report(self, text: str) -> None:
        from PySide6.QtWidgets import QFileDialog
        _v1, _ = QFileDialog.getSaveFileName(self, '保存探针报告', 'probe_report.txt', '文本文件 (*.txt);;全部文件 (*)')
        if not _v1:
            return
        try:
            Path(_v1).write_text(text, encoding='utf-8')
        except OSError as _v0:
            QMessageBox.warning(self, '保存探针报告', f'保存失败：{_v0}')
            return
        self.pool_hint.setText(f'探针报告已保存：{_v1}')

    def _export_backup(self) -> None:
        if QMessageBox.warning(self, '导出警告', '备份包包含全部账号凭据与配置，等于全账号钥匙。\n请用强口令加密并妥善保管，勿外传。继续？', QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        _v3, _v1 = self._password_dialog('备份口令', '设置备份口令')
        if _v1 and _v3:
            try:
                _v2 = self.ctx.export_backup(_v3)
            except (ValueError, OSError) as _v0:
                QMessageBox.warning(self, '导出备份', str(_v0))
                return
            QMessageBox.information(self, '已导出', str(_v2))

    def _import_backup(self, path: str | None=None) -> int:
        if not isinstance(path, str) or not path:
            from PySide6.QtWidgets import QFileDialog
            path, _ = QFileDialog.getOpenFileName(self, '选择加密备份包', '', '备份包 (*.enc);;全部文件 (*)')
            if not path:
                return 0
        _v18, _v15 = self._password_dialog('备份口令', '输入备份口令')
        if not _v15 or not _v18:
            return 0
        try:
            _v16 = self.ctx.import_backup_file(_v18, path)
        except Exception as _v9:
            QMessageBox.warning(self, '备份导入', f'解密失败（口令错误或文件损坏）：{_v9}')
            return 0
        _v1 = _v16.get('accounts') or []
        _v6 = _v16.get('credentials') or {}
        _v8 = _v16.get('database') or {}
        _v20 = _v8.get('naming_schemes') or {}
        _v23 = _v8.get('secrets') or {}
        _v21 = _v8.get('secret_ciphertexts') or {}
        if QMessageBox.question(self, '确认导入备份', f'备份含 {len(_v1)} 个账号、{len(_v6)} 份凭据、{len(_v20)} 个命名方案。\n同名账号/凭据将被覆盖，配置与任务台账不覆盖。继续？') != QMessageBox.StandardButton.Yes:
            return 0
        from flow_studio.core.account_pool import Account
        _v19 = 0
        _v27 = set(Account.__dataclass_fields__)
        for _v7 in _v1:
            if not isinstance(_v7, dict) or not _v7.get('id'):
                continue
            _v0 = Account(**{_v12: _v26 for _v12, _v26 in _v7.items() if _v12 in _v27})
            _v5 = f'{_v0.platform}/{_v0.id}'
            if self.ctx.vault.unlocked:
                _v0.has_credentials = _v5 in _v6 or _v5 in self.ctx.vault.keys()
            else:
                _v11 = self.ctx.pool.get(_v0.platform, _v0.id)
                _v0.has_credentials = bool(_v11 and _v11.has_credentials)
            self.ctx.pool.update(_v0)
            _v19 += 1
        _v4 = 0
        if _v6 and self.ctx.vault.unlocked:
            _v4 = self.ctx.vault.set_credentials({_v13: _v3 for _v13, _v3 in _v6.items() if isinstance(_v3, dict)})
        elif _v6:
            QMessageBox.information(self, '备份导入', '保险库未解锁，凭据未恢复；解锁后重新导入即可补上。')
        for _v14, _v25 in _v20.items():
            self.ctx.db.set_naming_scheme(str(_v14), str(_v25))
        _v22 = 0
        _v24 = 0
        if _v23 and self.ctx.vault.unlocked:
            for _v13, _v28 in _v23.items():
                self.ctx.db.set_secret(str(_v13), str(_v28), self.ctx.vault)
                _v22 += 1
        elif _v23 or _v21:
            if not self.ctx.vault.unlocked:
                _v24 = len(_v23 or _v21)
                QMessageBox.information(self, '备份导入', '保险库未解锁，加密字段未恢复；解锁后重新导入即可补上。')
            else:
                import base64
                for _v13, _v10 in _v21.items():
                    try:
                        _v2 = base64.b64decode(_v10)
                        _v17 = _decrypt_backup_secret(self.ctx.vault, str(_v13), _v2)
                    except (ValueError, TypeError):
                        _v24 += 1
                        _log.warning('备份中存在本地不可解的加密项，已跳过', exc_info=True)
                        continue
                    self.ctx.db.set_secret(str(_v13), _v17, self.ctx.vault)
                    _v22 += 1
        if _v24:
            self.pool_hint.setText(f'备份导入：{_v24} 条加密字段未恢复（未解锁或原机 DEK 密文不可解）')
        QMessageBox.information(self, '备份导入', f'已恢复 {_v19} 个账号、{_v4} 份凭据、{_v22} 条加密字段、{len(_v20)} 个命名方案')
        self._refresh_dynamic()
        return _v19
