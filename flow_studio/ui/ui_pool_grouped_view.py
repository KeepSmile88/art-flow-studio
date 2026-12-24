#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import time
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget
from flow_studio.core.account_pool import DEFAULT_ACCOUNT_FOLDER, BrowserCluster, account_matches_group, browser_cluster_key_of, cluster_accounts_by_browser, format_cooldown_remaining
from flow_studio.platforms import registered_platforms
from flow_studio.ui import themes
from flow_studio.ui.column_specs import POOL_COLUMN_SPEC, TableColumnManager
from flow_studio.ui.ui_widgets import PersistentSplitter, keep_button_text_visible
ROW_KIND_ROLE = int(Qt.ItemDataRole.UserRole) + 11
CLUSTER_KEY_ROLE = int(Qt.ItemDataRole.UserRole) + 12
CLUSTER_ACCOUNTS_ROLE = int(Qt.ItemDataRole.UserRole) + 13
POOL_HEADERS = ['选', '账号', '平台', '分组', '状态', '浏览器', '积分', '每日额度', '距上次使用', '冷却差值', '成功/失败', '备注']

def _platform_badge_name(platform_id: str) -> str:
    _v1 = str(platform_id or '').strip().lower()
    _v0 = {'gpt': 'GPT', 'flow': 'FLOW', 'claude': 'CLAUDE', 'gemini': 'GEMINI', 'aistudio': 'AI STUDIO', 'arena': 'ARENA', 'muse': 'MUSE', 'vidu': 'VIDU'}
    return _v0.get(_v1, _v1.upper() or 'UNKNOWN')

class PoolGroupedWorkspace(QWidget):
    folder_selected = Signal(str)
    folder_list_context_requested = Signal(object)
    add_folder_clicked = Signal()
    rename_folder_clicked = Signal()
    move_folder_up_clicked = Signal()
    move_folder_down_clicked = Signal()

    def __init__(self, host, ctx, parent: QWidget | None=None) -> None:
        super().__init__(parent)
        self._init_ui(host, ctx)

    def _init_ui(self, host, ctx) -> None:
        self.host = host
        self.ctx = ctx
        self.tables_by_folder: dict[str, QTableWidget] = {}
        self.col_managers: dict[str, TableColumnManager] = {}
        self._syncing_cols = False
        self._current_folder_key = ''
        _v1 = ctx.config.get('ui.pool_collapsed_browsers', [])
        self.collapsed_clusters: set[str] = {str(_v2) for _v2 in _v1 if _v2} if isinstance(_v1, list) else set()
        _v0 = QVBoxLayout(self)
        _v0.setContentsMargins(0, 0, 0, 0)
        _v0.setSpacing(4)
        self.h_splitter = PersistentSplitter(ctx.config, 'ui.pool_group_hsplitter_sizes', [236, 860], orientation=Qt.Orientation.Horizontal)
        self._build_left_folder_panel()
        self._build_right_stack_panel()
        self.h_splitter.addWidget(self.left_panel)
        self.h_splitter.addWidget(self.right_panel)
        self.h_splitter.setStretchFactor(0, 0)
        self.h_splitter.setStretchFactor(1, 1)
        self.h_splitter.finish()
        _v0.addWidget(self.h_splitter, stretch=1)
        self.ensure_folder_tables([''] + list(ctx.pool.list_folders()))
        self.select_folder('', emit_signal=False)

    @property
    def tables_by_group(self) -> dict[str, QTableWidget]:
        return self.tables_by_folder

    def _build_left_folder_panel(self) -> None:
        self.left_panel = QWidget(self)
        self.left_panel.setMinimumWidth(190)
        _v5 = QVBoxLayout(self.left_panel)
        _v5.setContentsMargins(0, 0, 4, 0)
        _v5.setSpacing(6)
        _v4 = QHBoxLayout()
        _v4.setContentsMargins(2, 0, 2, 0)
        _v3 = QLabel('📂 账号分组')
        _v3.setToolTip('按批次管理大量账号/浏览器（如：第1批、第2批、默认分组）；\n每个账号分组内可同时包含「生词组」「刷图组」等不同职责的浏览器与插件通道。')
        _v2 = _v3.font()
        _v2.setBold(True)
        _v3.setFont(_v2)
        _v4.addWidget(_v3)
        _v4.addStretch(1)
        _v5.addLayout(_v4)
        _v1 = QHBoxLayout()
        _v1.setContentsMargins(0, 0, 0, 0)
        _v1.setSpacing(4)
        self.btn_add_grp = QPushButton('+ 新建')
        self.btn_add_grp.setToolTip('新建账号管理分组（例如：第1批 / 第2批 / 主力机房A）')
        self.btn_ren_grp = QPushButton('改名')
        self.btn_ren_grp.setToolTip('修改当前选中账号分组的名称（组内账号自动同步，不影响职责分组）')
        self.btn_up_grp = QPushButton('↑')
        self.btn_up_grp.setToolTip('将当前账号分组向上移动一位')
        self.btn_dn_grp = QPushButton('↓')
        self.btn_dn_grp.setToolTip('将当前账号分组向下移动一位')
        for _v0 in (self.btn_add_grp, self.btn_ren_grp, self.btn_up_grp, self.btn_dn_grp):
            keep_button_text_visible(_v0)
            _v1.addWidget(_v0)
        self.btn_add_grp.clicked.connect(lambda *_: self.add_folder_clicked.emit())
        self.btn_ren_grp.clicked.connect(lambda *_: self.rename_folder_clicked.emit())
        self.btn_up_grp.clicked.connect(lambda *_: self.move_folder_up_clicked.emit())
        self.btn_dn_grp.clicked.connect(lambda *_: self.move_folder_down_clicked.emit())
        _v5.addLayout(_v1)
        self.search_edit = QLineEdit()
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setPlaceholderText('🔍 搜索浏览器 / 职责 / 备注…')
        self.search_edit.setToolTip('在大规模账号池中按浏览器名、平台、职责分组（生词/刷图）、账号分组或备注即时过滤')
        self.search_edit.textChanged.connect(lambda *_: self.host._refresh_dynamic(force=True))
        _v5.addWidget(self.search_edit)
        self.folder_list = QListWidget()
        self.group_list = self.folder_list
        self.folder_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.folder_list.customContextMenuRequested.connect(lambda pos: self.folder_list_context_requested.emit(pos))
        self.folder_list.currentItemChanged.connect(self._on_list_current_changed)
        self.folder_list.setToolTip('点击切换右侧对应账号分组（如 第1批 / 第2批）的独立表格；\n右键分组可新建、重命名、上下移动、整批迁移账号、批量设职责或删除分组。')
        _v5.addWidget(self.folder_list, stretch=1)

    def _build_right_stack_panel(self) -> None:
        self.right_panel = QWidget(self)
        _v3 = QVBoxLayout(self.right_panel)
        _v3.setContentsMargins(4, 0, 0, 0)
        _v3.setSpacing(4)
        _v2 = QHBoxLayout()
        _v2.setContentsMargins(2, 0, 2, 0)
        _v2.setSpacing(6)
        self.current_group_banner = QLabel('📂 全部账号')
        _v1 = self.current_group_banner.font()
        _v1.setBold(True)
        self.current_group_banner.setFont(_v1)
        _v2.addWidget(self.current_group_banner)
        _v2.addStretch(1)
        self.btn_expand_all = QPushButton('全部展开 ∨')
        self.btn_expand_all.setToolTip('展开当前账号分组下所有浏览器的平台子列表')
        self.btn_collapse_all = QPushButton('全部折叠 ›')
        self.btn_collapse_all.setToolTip('收起所有浏览器子列表，仅保留简洁浏览器头行（适合百号巡检）')
        for _v0 in (self.btn_expand_all, self.btn_collapse_all):
            keep_button_text_visible(_v0)
            _v2.addWidget(_v0)
        self.btn_expand_all.clicked.connect(lambda *_: self.set_all_clusters_collapsed(False))
        self.btn_collapse_all.clicked.connect(lambda *_: self.set_all_clusters_collapsed(True))
        _v3.addLayout(_v2)
        self.stack = QStackedWidget(self.right_panel)
        self._right_vbox = _v3
        self._empty_widget: QWidget | None = None
        _v3.addWidget(self.stack, stretch=1)

    def attach_empty_state(self, widget: QWidget) -> None:
        self._empty_widget = widget
        self._right_vbox.addWidget(widget, stretch=1)
        widget.setVisible(False)

    def current_folder_key(self) -> str:
        return self._current_folder_key

    def current_group_key(self) -> str:
        return self._current_folder_key

    def current_table(self) -> QTableWidget:
        _v0 = self.tables_by_folder.get(self._current_folder_key)
        if _v0 is not None:
            return _v0
        _v1 = self.stack.currentWidget()
        if isinstance(_v1, QTableWidget):
            return _v1
        return next(iter(self.tables_by_folder.values()))

    def _create_single_table(self, folder_key: str) -> QTableWidget:
        _v2 = QTableWidget(0, len(POOL_HEADERS), self.stack)
        _v2.setProperty('afs_folder_key', folder_key)
        _v2.setHorizontalHeaderLabels(POOL_HEADERS)
        _v2.verticalHeader().setVisible(False)
        _v2.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        _v2.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        _v2.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        _v2.customContextMenuRequested.connect(lambda pos, t=_v2: self.host._pool_context_menu_for_table(t, pos))
        _v2.itemChanged.connect(lambda item, t=_v2: self.host._on_pool_item_changed_for_table(t, item))
        _v2.cellClicked.connect(lambda row, col, t=_v2: self._on_table_cell_clicked(t, row, col))
        _v2.itemSelectionChanged.connect(lambda t=_v2: self._on_table_selection_changed(t))
        _v0 = float(self.ctx.config.get('ui.font_size', 10) or 10)
        _v1 = TableColumnManager(_v2, POOL_COLUMN_SPEC, self.ctx.config, 'ui.pool_column_widths_v14', font_points=_v0)
        _v2.horizontalHeader().sectionResized.connect(lambda idx, _old, new_sz, src_f=folder_key: self._sync_column_resize(src_f, idx, new_sz))
        self.col_managers[folder_key] = _v1
        _v2.setToolTip('点击「account N - 浏览器名  ∨」父行可折叠/展开该浏览器下的 GPT/FLOW 等平台子项；\n每个平台子项可独立设置职责分组（生词组/刷图组）；勾选父行一键全选该浏览器全部平台；\n右键父行或子行可移动账号分组（第1批/第2批…）或设定职责分组；支持拖入凭据/备份文件。')
        self.host._wire_pool_table_behaviors(_v2)
        self.stack.addWidget(_v2)
        self.tables_by_folder[folder_key] = _v2
        return _v2

    def _sync_column_resize(self, source_folder: str, col_idx: int, new_size: int) -> None:
        if self._syncing_cols:
            return
        _v3 = self.col_managers.get(source_folder)
        if _v3 is None or _v3._applying:
            return
        self._syncing_cols = True
        try:
            for _v1, _v4 in self.tables_by_folder.items():
                if _v1 == source_folder:
                    continue
                _v2 = self.col_managers.get(_v1)
                if _v2 is not None and 0 <= col_idx < len(_v2.names):
                    _v0 = _v2.names[col_idx]
                    if not _v2.spec[_v0]['stretch'] and _v2.spec[_v0]['resizable']:
                        _v2._base_widths[_v0] = float(new_size) / _v2.scale
                        _v4.setColumnWidth(col_idx, new_size)
        finally:
            self._syncing_cols = False

    def ensure_folder_tables(self, folder_keys: list[str]) -> None:
        _v4 = [''] + [_v1 for _v1 in folder_keys if _v1]
        _v5 = set(_v4)
        for _v2 in _v4:
            if _v2 not in self.tables_by_folder:
                self._create_single_table(_v2)
        for _v0 in list(self.tables_by_folder.keys()):
            if _v0 not in _v5:
                _v3 = self.tables_by_folder.pop(_v0)
                self.col_managers.pop(_v0, None)
                self.stack.removeWidget(_v3)
                _v3.deleteLater()
        if self._current_folder_key not in self.tables_by_folder:
            self._current_folder_key = ''
        self.stack.setCurrentWidget(self.tables_by_folder[self._current_folder_key])
    ensure_group_tables = ensure_folder_tables

    def rename_folder_table_key(self, old_name: str, new_name: str) -> None:
        if old_name not in self.tables_by_folder or old_name == new_name:
            return
        _v1 = self.tables_by_folder.pop(old_name)
        _v0 = self.col_managers.pop(old_name, None)
        if new_name in self.tables_by_folder:
            self.stack.removeWidget(_v1)
            _v1.deleteLater()
        else:
            _v1.setProperty('afs_folder_key', new_name)
            self.tables_by_folder[new_name] = _v1
            if _v0 is not None:
                self.col_managers[new_name] = _v0
        if self._current_folder_key == old_name:
            self._current_folder_key = new_name
        self.stack.setCurrentWidget(self.tables_by_folder[self._current_folder_key])
    rename_group_table_key = rename_folder_table_key

    def select_folder(self, folder_key: str, *, emit_signal: bool=True) -> None:
        _v0 = str(folder_key or '')
        if _v0 not in self.tables_by_folder:
            _v0 = ''
        self._current_folder_key = _v0
        self.stack.setCurrentWidget(self.tables_by_folder[_v0])
        self.folder_list.blockSignals(True)
        try:
            for _v1 in range(self.folder_list.count()):
                _v2 = self.folder_list.item(_v1)
                if _v2 is not None and str(_v2.data(Qt.ItemDataRole.UserRole) or '') == _v0:
                    self.folder_list.setCurrentRow(_v1)
                    break
        finally:
            self.folder_list.blockSignals(False)
        self._update_folder_action_buttons_state()
        if emit_signal:
            self.folder_selected.emit(_v0)
    select_group = select_folder

    def _on_list_current_changed(self, current: QListWidgetItem | None, _prev) -> None:
        if current is None:
            return
        _v0 = str(current.data(Qt.ItemDataRole.UserRole) or '')
        if _v0 not in self.tables_by_folder:
            self.ensure_folder_tables([''] + list(self.ctx.pool.list_folders()))
        self._current_folder_key = _v0 if _v0 in self.tables_by_folder else ''
        self.stack.setCurrentWidget(self.tables_by_folder[self._current_folder_key])
        self._update_folder_action_buttons_state()
        self.folder_selected.emit(self._current_folder_key)

    def _update_folder_action_buttons_state(self) -> None:
        _v1 = self._current_folder_key
        _v2 = list(self.ctx.pool.list_folders())
        _v4 = bool(_v1)
        _v0 = _v4 and _v1 != DEFAULT_ACCOUNT_FOLDER
        _v3 = _v2.index(_v1) if _v1 in _v2 else -1
        self.btn_ren_grp.setEnabled(_v0)
        self.btn_up_grp.setEnabled(_v4 and _v3 > 0)
        self.btn_dn_grp.setEnabled(_v4 and 0 <= _v3 < len(_v2) - 1)

    def _on_table_selection_changed(self, table: QTableWidget) -> None:
        if table is not self.current_table():
            return
        if hasattr(self.host, 'totp_panel'):
            self.host.totp_panel.set_account(self.host._selected_account())

    def _persist_collapsed_state(self) -> None:
        self.ctx.config.set('ui.pool_collapsed_browsers', sorted(self.collapsed_clusters))

    def toggle_cluster_collapsed(self, cluster_key: str) -> None:
        if not cluster_key:
            return
        if cluster_key in self.collapsed_clusters:
            self.collapsed_clusters.discard(cluster_key)
        else:
            self.collapsed_clusters.add(cluster_key)
        self._persist_collapsed_state()
        self._apply_collapsed_visibility_on_table(self.current_table())

    def set_all_clusters_collapsed(self, collapsed: bool, *, table: QTableWidget | None=None) -> None:
        _v4 = table or self.current_table()
        _v2: list[str] = []
        for _v3 in range(_v4.rowCount()):
            _v1 = _v4.item(_v3, 1)
            if _v1 is not None and _v1.data(ROW_KIND_ROLE) == 'cluster_header':
                _v0 = str(_v1.data(CLUSTER_KEY_ROLE) or '')
                if _v0:
                    _v2.append(_v0)
        if collapsed:
            self.collapsed_clusters.update(_v2)
        else:
            for _v0 in _v2:
                self.collapsed_clusters.discard(_v0)
        self._persist_collapsed_state()
        self._apply_collapsed_visibility_on_table(_v4)

    def _apply_collapsed_visibility_on_table(self, table: QTableWidget) -> None:
        table.blockSignals(True)
        try:
            _v0 = False
            for _v7 in range(table.rowCount()):
                _v5 = table.item(_v7, 1)
                if _v5 is None:
                    continue
                _v6 = _v5.data(ROW_KIND_ROLE)
                if _v6 == 'cluster_header':
                    _v4 = str(_v5.data(CLUSTER_KEY_ROLE) or '')
                    _v3 = str(_v5.data(Qt.ItemDataRole.StatusTipRole) or '')
                    _v0 = _v4 in self.collapsed_clusters
                    _v1 = '▸' if _v0 else '▾'
                    _v2 = '›' if _v0 else '∨'
                    _v5.setText(f'{_v1}  {_v3}    {_v2}')
                    table.setRowHidden(_v7, False)
                elif _v6 == 'platform_child':
                    table.setRowHidden(_v7, _v0)
        finally:
            table.blockSignals(False)

    def _on_table_cell_clicked(self, table: QTableWidget, row: int, col: int) -> None:
        if col == 0 or row < 0:
            return
        _v1 = table.item(row, 1)
        if _v1 is None or _v1.data(ROW_KIND_ROLE) != 'cluster_header':
            return
        _v0 = str(_v1.data(CLUSTER_KEY_ROLE) or '')
        self.toggle_cluster_collapsed(_v0)

    def refresh_all(self, *, platform_filter: str='', role_group_filter: str='', theme_id: str='pastel') -> None:
        _v8 = list(self.ctx.pool.list_folders())
        self.ensure_folder_tables([''] + _v8)
        _v6 = self.ctx.pool.list(platform_filter or None, group=role_group_filter or '')
        _v9 = cluster_accounts_by_browser(self.ctx.pool.list())
        _v10 = {_v4.cluster_key: _v4.seq for _v4 in _v9}
        self._refresh_sidebar_items(_v8, _v6)
        _v14 = time.time()
        _v16: dict[str, bool] = {}
        for _v13 in registered_platforms():
            _v15 = self.ctx.pool.recommend(_v13.id, 0, group=role_group_filter or '')
            if _v15:
                _v16[f'{_v15.platform}/{_v15.id}'] = True
        _v12 = self.search_edit.text().strip().lower()
        _v2 = self._current_folder_key
        _v21 = [_v0 for _v0 in _v6 if not _v2 or (str(getattr(_v0, 'folder', '') or DEFAULT_ACCOUNT_FOLDER).strip() or DEFAULT_ACCOUNT_FOLDER) == _v2]
        if _v12:
            _v21 = [_v0 for _v0 in _v21 if self._account_matches_keyword(_v0, _v12, _v10)]
        _v3 = self.tables_by_folder[_v2]
        _v5 = cluster_accounts_by_browser(_v21, global_seq_map=_v10)
        self._populate_clustered_table(_v3, _v5, now=_v14, recommended=_v16, theme_id=theme_id, show_folder_tag=not _v2)
        _v7 = '全部账号' if not _v2 else f'账号分组「{_v2}」'
        _v20 = f'（职责筛选：{role_group_filter}）' if role_group_filter else ''
        _v19: dict[str, int] = {}
        for _v1 in _v21:
            _v17 = str(_v1.group or '未分组').strip() or '未分组'
            _v19[_v17] = _v19.get(_v17, 0) + 1
        _v18 = '  |  职责分布：' + ' · '.join((f'{k} {v}' for k, v in _v19.items())) if _v19 else ''
        self.current_group_banner.setText(f'📂 {_v7}{_v20}  ·  {len(_v5)} 个浏览器 / {len(_v21)} 个平台账号{_v18}')
        _v11 = len(_v21) > 0
        self.stack.setVisible(_v11)
        if self._empty_widget is not None:
            self._empty_widget.setVisible(not _v11)
        self._update_folder_action_buttons_state()

    def _account_matches_keyword(self, a, keyword: str, seq_map: dict[str, int]) -> bool:
        _v0 = browser_cluster_key_of(a)
        _v2 = f"account {seq_map.get(_v0, '')}"
        _v1 = ' '.join([_v2, a.id, a.platform, _platform_badge_name(a.platform), str(a.label or ''), str(a.browser_name or ''), str(a.email or ''), str(getattr(a, 'folder', '') or DEFAULT_ACCOUNT_FOLDER), str(a.group or ''), str(a.note or ''), str(getattr(a, 'plugin_instance_id', '') or '')]).lower()
        return keyword in _v1

    def _refresh_sidebar_items(self, folders: list[str], filtered_accounts: list) -> None:
        _v2: dict[str, int] = {'': len(filtered_accounts)}
        _v3: dict[str, set[str]] = {'': set()}
        _v15: dict[str, dict[str, int]] = {'': {}}
        for _v5 in folders:
            _v2[_v5] = 0
            _v3[_v5] = set()
            _v15[_v5] = {}
        for _v0 in filtered_accounts:
            _v5 = str(getattr(_v0, 'folder', '') or DEFAULT_ACCOUNT_FOLDER).strip() or DEFAULT_ACCOUNT_FOLDER
            _v12 = str(_v0.group or '未分组').strip() or '未分组'
            _v1 = browser_cluster_key_of(_v0)
            _v3[''].add(_v1)
            _v15[''][_v12] = _v15[''].get(_v12, 0) + 1
            _v2[_v5] = _v2.get(_v5, 0) + 1
            _v3.setdefault(_v5, set()).add(_v1)
            _v15.setdefault(_v5, {})[_v12] = _v15.setdefault(_v5, {}).get(_v12, 0) + 1
        _v4 = [('', '全部账号')] + [(_v5, _v5) for _v5 in folders]
        self.folder_list.blockSignals(True)
        try:
            while self.folder_list.count() > len(_v4):
                self.folder_list.takeItem(self.folder_list.count() - 1)
            for _v6, (_v5, _v8) in enumerate(_v4):
                _v10 = len(_v3.get(_v5, set()))
                _v9 = _v2.get(_v5, 0)
                _v11 = '🌐' if not _v5 else '🗂️' if _v5 == DEFAULT_ACCOUNT_FOLDER else '📁'
                _v16 = f'{_v11} {_v8}  ({_v10}/{_v9})'
                _v14 = _v15.get(_v5) or {}
                _v13 = '职责分布：' + ' / '.join((f'{k} {v}个' for k, v in _v14.items())) if _v14 else '职责分布：暂无账号'
                _v17 = f'账号分组「{_v8}」：共 {_v10} 个物理浏览器，{_v9} 个平台子账号\n{_v13}\n（括号内为：浏览器数 / 平台账号数；右键可新建/改名/移动/删除账号分组）'
                _v7 = self.folder_list.item(_v6)
                if _v7 is None:
                    _v7 = QListWidgetItem(_v16)
                    self.folder_list.addItem(_v7)
                elif _v7.text() != _v16:
                    _v7.setText(_v16)
                _v7.setData(Qt.ItemDataRole.UserRole, _v5)
                _v7.setToolTip(_v17)
                if _v5 == self._current_folder_key:
                    self.folder_list.setCurrentRow(_v6)
        finally:
            self.folder_list.blockSignals(False)

    def _populate_clustered_table(self, table: QTableWidget, clusters: list[BrowserCluster], *, now: float, recommended: dict[str, bool], theme_id: str, show_folder_tag: bool=False) -> None:
        _v11 = themes.palette(theme_id)
        _v6 = QColor(_v11.get('header_bg') or _v11.get('alt_row') or '#ede7f6')
        _v7 = QBrush(_v6)
        _v4 = QBrush()
        _v14 = QColor(_v11.get('accent') or '#6a3fb5')
        _v10 = QColor(_v11['ok'])
        _v16 = QColor(_v11['text'])
        _v9 = QColor(_v11.get('muted') or _v11['text'])
        _v2: set[str] = getattr(self.host, '_pool_checked', set())
        _v5: list[tuple[str, BrowserCluster, object]] = []
        for _v3 in clusters:
            _v5.append(('cluster_header', _v3, None))
            for _v0 in _v3.accounts:
                _v5.append(('platform_child', _v3, _v0))
        _v1 = getattr(table, '_column_alignments', {})
        _v13 = getattr(self.host, 'font_size', 10) / 10.0
        _v15 = round(28 * getattr(self.host, 'pool_zoom', 1.0) * _v13)
        table.blockSignals(True)
        try:
            table.setRowCount(len(_v5))
            for _v12, (_v8, _v3, _v0) in enumerate(_v5):
                table.setRowHeight(_v12, _v15 + (2 if _v8 == 'cluster_header' else 0))
                if _v8 == 'cluster_header':
                    self._render_cluster_header_row(table, _v12, _v3, checked_set=_v2, header_brush=_v7, ok_color=_v10, txt_color=_v16, muted_color=_v9, alignments=_v1, show_folder_tag=show_folder_tag)
                    table.setRowHidden(_v12, False)
                else:
                    self._render_platform_child_row(table, _v12, _v3, _v0, now=now, recommended=recommended, checked_set=_v2, clear_brush=_v4, rec_color=_v14, ok_color=_v10, txt_color=_v16, alignments=_v1)
                    table.setRowHidden(_v12, _v3.cluster_key in self.collapsed_clusters)
        finally:
            table.blockSignals(False)

    def _render_cluster_header_row(self, table: QTableWidget, r: int, cl: BrowserCluster, *, checked_set: set[str], header_brush: QBrush, ok_color: QColor, txt_color: QColor, muted_color: QColor, alignments: dict, show_folder_tag: bool=False) -> None:
        _v27 = [f'{_v0.platform}/{_v0.id}' for _v0 in cl.accounts]
        _v19 = sum((1 for k in _v27 if k in checked_set))
        if _v19 == 0:
            _v8 = Qt.CheckState.Unchecked
        elif _v19 == len(_v27):
            _v8 = Qt.CheckState.Checked
        else:
            _v8 = Qt.CheckState.PartiallyChecked
        _v17 = cl.cluster_key in self.collapsed_clusters
        _v2 = '▸' if _v17 else '▾'
        _v3 = '›' if _v17 else '∨'
        _v4 = cl.header_text
        _v14 = f'{_v2}  {_v4}    {_v3}'
        _v22 = ' / '.join((_platform_badge_name(_v0.platform) for _v0 in cl.accounts))
        _v23 = sorted({str(_v0.group or '未分组').strip() or '未分组' for _v0 in cl.accounts})
        _v24 = _v23[0] if len(_v23) == 1 else '/'.join(_v23[:2]) + (f'+{len(_v23) - 2}' if len(_v23) > 2 else '')
        _v13 = sorted({str(getattr(_v0, 'folder', '') or DEFAULT_ACCOUNT_FOLDER).strip() or DEFAULT_ACCOUNT_FOLDER for _v0 in cl.accounts})
        _v21 = 0
        _v15 = 0
        _v6 = 0
        _v10 = 0
        for _v0 in cl.accounts:
            _v5 = self.ctx.browser.session_state(_v0.platform, _v0.id) if hasattr(self.ctx, 'browser') else '未启动'
            if _v5 == '已连接' or str(_v5).startswith('运行中'):
                _v21 += 1
            if _v0.status == 'busy':
                _v6 += 1
            elif _v0.status in ('cooldown', 'rate_limited'):
                _v10 += 1
            elif _v0.status == 'idle' and _v0.logged_in:
                _v15 += 1
        _v25 = []
        if _v15:
            _v25.append(f'空闲{_v15}')
        if _v6:
            _v25.append(f'运行{_v6}')
        if _v10:
            _v25.append(f'冷却{_v10}')
        _v26 = '·'.join(_v25) if _v25 else f'共{len(cl.accounts)}号'
        _v1 = all((not _v0.is_attached and (self.ctx.browser.session_state(_v0.platform, _v0.id) if hasattr(self.ctx, 'browser') else '未启动') == '未启动' for _v0 in cl.accounts))
        if _v21 > 0:
            _v9 = f'在线 {_v21}/{len(cl.accounts)}'
        elif _v1:
            _v9 = '未启动'
        else:
            _v9 = f'未连接 (0/{len(cl.accounts)})'
        _v16 = sorted({str(getattr(_v0, 'plugin_instance_id', '') or '').strip() for _v0 in cl.accounts if getattr(_v0, 'plugin_instance_id', '')})
        _v12 = f"[{'/'.join(_v13)}] · " if show_folder_tag else ''
        _v20 = _v12 + (f"实例 {', '.join(_v16)} · 点击展开/折叠" if _v16 else f'包含 {len(cl.accounts)} 个平台 · 点击展开/折叠')
        _v29 = ['', _v14, f'{len(cl.accounts)} 平台', _v24, _v26, _v9, '—', _v22, '—', '—', f'{sum((_v0.success_count for _v0 in cl.accounts))}/{sum((_v0.fail_count for _v0 in cl.accounts))}', _v20]
        for _v7, _v28 in enumerate(_v29):
            _v18 = table.item(r, _v7)
            if _v18 is None:
                _v18 = QTableWidgetItem(str(_v28))
                table.setItem(r, _v7, _v18)
            elif _v18.text() != str(_v28):
                _v18.setText(str(_v28))
            _v18.setBackground(header_brush)
            _v11 = _v18.font()
            _v11.setBold(_v7 in (1, 2, 5))
            _v18.setFont(_v11)
            if _v7 in alignments:
                _v18.setTextAlignment(alignments[_v7])
            if _v7 == 0:
                _v18.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
                _v18.setCheckState(_v8)
                _v18.setData(ROW_KIND_ROLE, 'cluster_header')
                _v18.setData(CLUSTER_KEY_ROLE, cl.cluster_key)
                _v18.setData(CLUSTER_ACCOUNTS_ROLE, _v27)
                _v18.setToolTip(f'勾选/取消勾选「{_v4}」下的全部 {len(_v27)} 个平台账号')
            elif _v7 == 1:
                _v18.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                _v18.setData(Qt.ItemDataRole.UserRole, None)
                _v18.setData(ROW_KIND_ROLE, 'cluster_header')
                _v18.setData(CLUSTER_KEY_ROLE, cl.cluster_key)
                _v18.setData(CLUSTER_ACCOUNTS_ROLE, _v27)
                _v18.setData(Qt.ItemDataRole.StatusTipRole, _v4)
                _v18.setForeground(QBrush(txt_color))
                _v18.setToolTip(f"浏览器：{_v4}\n账号分组：{' / '.join(_v13)}\n包含职责：{' / '.join(_v23)}\n包含平台：{_v22}\n子账号：{', '.join(_v27)}\n左键点击：折叠/展开平台子项；右键：移动账号分组 / 统一设职责 / 整浏览器管理")
            elif _v7 == 5:
                _v18.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                _v18.setForeground(QBrush(ok_color if _v21 > 0 else muted_color))
            else:
                _v18.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                _v18.setForeground(QBrush(txt_color if _v7 in (2, 3, 4, 7) else muted_color))

    def _render_platform_child_row(self, table: QTableWidget, r: int, cl: BrowserCluster, a, *, now: float, recommended: dict[str, bool], checked_set: set[str], clear_brush: QBrush, rec_color: QColor, ok_color: QColor, txt_color: QColor, alignments: dict) -> None:
        _v15 = f'{a.platform}/{a.id}'
        _v8 = a.cooldown_delta_min(now)
        if a.is_new() or not a.last_used_at:
            _v9 = '新账号'
        elif _v8 >= 0:
            _v9 = f'已超 {_v8:.0f} 分'
        else:
            _v9 = f'还差 {format_cooldown_remaining(a.cooldown_until - now)}'
        _v22 = '从未' if not a.last_used_at else f'{(now - a.last_used_at) / 60:.0f} 分钟前'
        if a.buckets:
            _v19 = f'，{(a.refresh_at - now) / 3600:.1f}h 后重置' if a.refresh_at > now else ''
            _v17 = f'错峰 {a.offpeak_left}/{a.offpeak_daily} 条 · 登录分 {a.daily_login_balance:.0f}{_v19}'
            _v18 = self.ctx.pool.ineligible_reason(a, 0, now)
            _v16 = a.note or (_v18 if a.status not in ('idle', 'cooldown') else '')
        else:
            if getattr(a, 'unlimited', False):
                _v17 = '不限额（按网页真实限流冷却）'
            else:
                _v17 = f'生图限额 {a.daily_points:.0f} 张/日' if a.platform == 'gpt' else f'每日 {a.daily_points:.0f} 点'
            _v16 = a.note
        _v5 = self.ctx.browser.session_state(a.platform, a.id) if hasattr(self.ctx, 'browser') else '未启动'
        _v1 = a.attached_browser_display() if hasattr(a, 'attached_browser_display') else ''
        _v4 = f'{_v5} · {_v1}' if a.is_attached and _v1 else _v5
        _v21 = sum((1 for x in cl.accounts if x.platform == a.platform))
        _v2 = _platform_badge_name(a.platform)
        _v12 = cl.accounts[-1] is a
        _v3 = '└─' if _v12 else '├─'
        _v7 = f'    {_v3} {_v2}' + (f' ({a.id})' if _v21 > 1 else '')
        if _v15 in recommended:
            _v7 += '  ★推荐'
        _v0 = str(getattr(a, 'folder', '') or DEFAULT_ACCOUNT_FOLDER).strip() or DEFAULT_ACCOUNT_FOLDER
        _v20 = str(a.group or '未分组').strip() or '未分组'
        _v25 = ['', _v7, a.platform + (' · 复用' if a.is_attached else ''), _v20, a.status, _v4, f'{a.points_label}（{a.points_source}）', _v17, _v22, _v9, f'{a.success_count}/{a.fail_count}', _v16 or f'{_v15}']
        for _v6, _v24 in enumerate(_v25):
            _v14 = table.item(r, _v6)
            if _v14 is None:
                _v14 = QTableWidgetItem(str(_v24))
                table.setItem(r, _v6, _v14)
            elif _v14.text() != str(_v24):
                _v14.setText(str(_v24))
            _v14.setBackground(clear_brush)
            _v10 = _v14.font()
            _v10.setBold(_v15 in recommended and _v6 == 1)
            _v14.setFont(_v10)
            if _v6 in alignments:
                _v14.setTextAlignment(alignments[_v6])
            if _v6 == 0:
                _v14.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
                _v14.setData(ROW_KIND_ROLE, 'platform_child')
                _v14.setData(CLUSTER_KEY_ROLE, cl.cluster_key)
                _v14.setCheckState(Qt.CheckState.Checked if _v15 in checked_set else Qt.CheckState.Unchecked)
                _v14.setToolTip(f'勾选 {_v15}（可批量登录/打开浏览器/移动账号分组/设定职责分组）')
            elif _v6 == 1:
                _v14.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                _v14.setData(Qt.ItemDataRole.UserRole, _v15)
                _v14.setData(ROW_KIND_ROLE, 'platform_child')
                _v14.setData(CLUSTER_KEY_ROLE, cl.cluster_key)
                _v23 = [f'所属浏览器：{cl.header_text}', f'账号分组：{_v0}', f'职责分组：{_v20}', f'账号标识：{_v15}']
                if a.label and a.label != a.id:
                    _v23.append(f'显示名称：{a.label}')
                if _v1:
                    _v23.append(f'浏览器名：{_v1}')
                if a.email:
                    _v23.append(f'关联邮箱：{a.email}')
                if getattr(a, 'plugin_instance_id', ''):
                    _v23.append(f'插件实例：{a.plugin_instance_id}')
                _v14.setToolTip('\n'.join(_v23))
                _v14.setForeground(QBrush(rec_color if _v15 in recommended else txt_color))
            elif _v6 == 3:
                _v14.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                _v14.setToolTip(f'当前调度职责分组：{_v20}\n所属账号管理分组：{_v0}\n（右键可分别调整『账号分组』与『职责分组』）')
                _v14.setForeground(QBrush(rec_color if _v15 in recommended else txt_color))
            elif _v6 == 5:
                _v14.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                _v13 = _v5 == '已连接' or str(_v5).startswith('运行中')
                _v11 = rec_color if _v15 in recommended else ok_color if _v13 else txt_color
                _v14.setForeground(QBrush(_v11))
                _v14.setToolTip(f'当前连接：{_v4}')
            else:
                _v14.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                _v14.setForeground(QBrush(rec_color if _v15 in recommended else txt_color))
__all__ = ['CLUSTER_ACCOUNTS_ROLE', 'CLUSTER_KEY_ROLE', 'POOL_HEADERS', 'PoolGroupedWorkspace', 'ROW_KIND_ROLE', 'account_matches_group']
