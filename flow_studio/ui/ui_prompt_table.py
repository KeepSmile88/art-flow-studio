#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import json
from pathlib import Path
import qtawesome as qta
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPixmap
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QStyledItemDelegate, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget
from flow_studio.common import prompt_rows as pr
from flow_studio.platforms import registered_platforms
from flow_studio.ui import themes
from flow_studio.ui.ui_drop import IMAGE_EXTS, enable_drop
from flow_studio.ui.ui_widgets import WideComboBox
from flow_studio.ui.ui_zoom import CtrlWheelZoom, ZoomPersister, clamp_zoom, zoom_after
COLUMNS = ['序号', '状态', '收藏', '批次', '平台', '分组', '模式', '模型', '时长', '分辨率', '下载分辨率', '宽高比', '数量', '参考图', '尾帧图', 'Prompt', 'QC 规则', '操作']
FIELD_COLS = {'模式': 'mode', '模型': 'model', '时长': 'duration', '分辨率': 'resolution', '下载分辨率': 'download_resolution', '宽高比': 'aspect', '数量': 'count'}
COL = {name: i for i, name in enumerate(COLUMNS)}
ROW_HEIGHT = 30
STATE_COLORS = {False: {'草稿': '#9e9e9e', '排队': '#3d7bd9', '运行': '#2e9e5b', '待收藏下载': '#ef8f00', '切图/QC': '#7e57c2', '待复核': '#d97706', '完成': '#2e7d32', '失败': '#c62828'}, True: {'草稿': '#9e9e9e', '排队': '#6ab0f5', '运行': '#4cc38a', '待收藏下载': '#ffb74d', '切图/QC': '#b39ddb', '待复核': '#fbbf24', '完成': '#66bb6a', '失败': '#ef5350'}}

class _ComboDelegate(QStyledItemDelegate):

    def __init__(self, table_widget: 'PromptTableWidget', kind: str):
        super().__init__(table_widget.table)
        self.host = table_widget
        self.kind = kind

    def createEditor(self, parent, option, index):
        _v0 = WideComboBox(parent)
        _v0.addItems(self.host.options_for(self.kind, index.row()))
        _v1 = self.host.disabled_options(self.kind, index.row())
        _v4 = _v0.model()
        for _v2 in range(_v0.count()):
            if _v0.itemText(_v2) in _v1:
                _v3 = _v4.item(_v2)
                if _v3 is not None:
                    _v3.setEnabled(False)
        return _v0

    def setEditorData(self, editor, index):
        editor.setCurrentText(index.data() or '')

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText())

class PromptEditDialog(QDialog):

    def __init__(self, prompt: str, parent=None, readonly: bool=False):
        super().__init__(parent)
        self._init_ui(prompt, parent, readonly)

    def _init_ui(self, prompt: str, parent=None, readonly: bool=False):
        from flow_studio.ui.prompt_lab_dialog import PromptHealthBar, PromptIssueHighlighter
        self._readonly = bool(readonly)
        self.setWindowTitle('编辑 Prompt' if not readonly else '查看 Prompt')
        self.resize(780, 580)
        _v1 = QVBoxLayout(self)
        self.editor = QPlainTextEdit()
        self.editor.setPlainText(prompt)
        self.editor.setReadOnly(readonly)
        self._issue_highlighter = PromptIssueHighlighter(self.editor.document())
        self.editor.textChanged.connect(self._count)
        _v1.addWidget(self.editor)
        self.health_bar = PromptHealthBar(self, on_open_lab=lambda _txt: self._open_lab_from_dialog(), on_apply_cleaned=self._apply_cleaned_in_dialog, compact=readonly)
        _v1.addWidget(self.health_bar)
        self.count_label = QLabel('')
        _v1.addWidget(self.count_label)
        _v0 = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        _v0.accepted.connect(self.accept)
        _v0.rejected.connect(self.reject)
        _v1.addWidget(_v0)
        self._count()

    def _apply_cleaned_in_dialog(self, cleaned: str) -> None:
        if not self._readonly:
            self.editor.setPlainText(cleaned)

    def _open_lab_from_dialog(self) -> None:
        _v0 = self.parent()
        if _v0 is not None and hasattr(_v0, 'open_prompt_lab_window_direct'):
            _v1 = _v0.open_prompt_lab_window_direct(prompt_text=self.editor.toPlainText())
            if not self._readonly and _v1 is not None:
                _v1.prompt_applied.connect(self._on_lab_applied_to_dialog)

    def _on_lab_applied_to_dialog(self, text: str, as_new_row: bool) -> None:
        if not self._readonly and (not as_new_row) and self.isVisible():
            self.editor.setPlainText(text)

    def _count(self) -> None:
        if getattr(self, '_counting', False):
            return
        self._counting = True
        try:
            _v3 = self.editor.toPlainText()
            _v0 = [_v1 for _v1 in _v3.splitlines() if _v1.strip()]
            self.count_label.setText(f'{len(_v3)} 字 · {len(_v0)} 段')
            if hasattr(self, 'health_bar'):
                _v2 = self.health_bar.update_prompt(_v3)
                if hasattr(self, '_issue_highlighter'):
                    self._issue_highlighter.set_issue_spans(_v2.get('issue_spans') or [])
        finally:
            self._counting = False

    def prompt(self) -> str:
        return self.editor.toPlainText()

class PromptTableWidget(QWidget):
    rows_changed = Signal()

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self._init_ui(ctx)

    def _init_ui(self, ctx):
        self.rows: list[pr.PromptRow] = []
        self._row_index: dict[str, int] = {}
        self._collapsed: set[str] = set()
        self._dismissed_task_ids: set[str] = set()
        self._building = False
        self.refresh_prompt_health_bar()
        self._undo_stack: list = []
        self._redo_stack: list = []
        self.zoom = 1.0
        self._sheet_importing = False
        self._thumb_cache: dict[tuple, QIcon] = {}
        self._theme_id = 'pastel'
        _v6 = QVBoxLayout(self)
        _v6.setContentsMargins(0, 0, 0, 0)
        _v6.setSpacing(4)
        from flow_studio.ui.ui_widgets import CollapsibleGroupBox
        self.toolbar_box = CollapsibleGroupBox('任务操作 · 批量设置 · 筛选工具栏（点左侧勾选框或双击标题可折叠收起）', ctx.config, 'ui.batch_toolbar_collapsed')
        _v7 = QVBoxLayout(self.toolbar_box)
        _v7.setContentsMargins(8, 6, 8, 6)
        _v7.setSpacing(6)
        _v7.addWidget(self._build_toolbar())
        _v7.addWidget(self._build_filter_bar())
        self.toolbar_box.sync_children_visibility()
        _v6.addWidget(self.toolbar_box)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        for _v0, _v2 in {'状态': '草稿→排队→运行→完成/失败，提交后实时回写', '收藏': '单击星标标记/取消收藏；收藏优先下载，可只下载收藏（Flow）', '批次': '任务所属批次组名（同批次行支持一键折叠/展开）', '平台': '生成平台：flow 图片 / vidu 视频 / gpt 生图或图生词', '分组': '指定认领的账号池浏览器职责分组（不限 / 生词组 / 刷图组 / 自定义分组）', '模式': '生成模式（生图 / 图生词 / 生视频 / 文生·图生·参考生视频）', '模型': '当前平台与模式对应的生成模型', '时长': '视频生成时长（生图与图生词模式自动留空显示 —）', '分辨率': '平台生成分辨率（Vidu 540P~4K）', '下载分辨率': '下载档位 original/1k/2k/4k；平台不支持的档位置灰', '宽高比': '输出画面宽高比（如 9:16 竖屏 / 16:9 横屏 / 1:1）', '数量': '单条提示词并发产出张数', 'Prompt': '双击编辑完整 Prompt（长文本整段保存不拆行）', '参考图': '双击选择参考图（图生/参考生用，首帧）', '尾帧图': '双击选择尾帧图（首尾帧模式，Flow/Vidu；右键可清除；无尾帧行为不变）', 'QC 规则': 'AI 质检判定规则（QC 开启时生效）', '操作': '复制行 / 上移 / 下移 / 删除行（Ctrl+Z 可撤销）'}.items():
            _v1 = self.table.horizontalHeaderItem(COL[_v0])
            if _v1 is not None:
                _v1.setToolTip(_v2)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        _v4 = self.table.horizontalHeader()
        from flow_studio.ui.column_specs import PROMPT_COLUMN_SPEC, TableColumnManager
        self.column_manager = TableColumnManager(self.table, PROMPT_COLUMN_SPEC, ctx.config, 'ui.prompt_column_widths_v14', font_points=float(ctx.config.get('ui.font_size', 10) or 10))
        _v4.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        _v4.customContextMenuRequested.connect(self._column_menu)
        self.table.verticalHeader().setVisible(False)
        self.table.setItemDelegateForColumn(COL['平台'], _ComboDelegate(self, 'platform'))
        self.table.setItemDelegateForColumn(COL['分组'], _ComboDelegate(self, 'account_group'))
        for _v3, _v5 in FIELD_COLS.items():
            self.table.setItemDelegateForColumn(COL[_v3], _ComboDelegate(self, _v5))
        self.table.cellDoubleClicked.connect(self._on_double_click)
        self.table.cellClicked.connect(self._on_cell_clicked)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._row_context_menu)
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.itemSelectionChanged.connect(lambda: self.refresh_prompt_health_bar())
        self.table.currentCellChanged.connect(lambda *_a: self.refresh_prompt_health_bar())
        _v6.addWidget(self.table, stretch=1)
        from flow_studio.ui.ui_interaction import EmptyState
        self.empty_state = EmptyState('fa5s.inbox', '还没有任务行', '粘贴 Excel/Sheets 表格导入，或拖入 txt/csv 文件，或先新增一行手动填写；文件菜单可载入示例数据。', action_text='新增一行')
        self.empty_state.action_btn.clicked.connect(lambda *_: self.add_rows([pr.PromptRow(batch_name=self._default_batch())]))
        self.empty_state.setVisible(False)
        _v6.addWidget(self.empty_state, stretch=1)
        from flow_studio.ui.prompt_lab_dialog import PromptHealthBar
        self.prompt_health_bar = PromptHealthBar(self, on_open_lab=lambda _txt: self.open_prompt_lab_for_selection(), on_apply_cleaned=self._apply_cleaned_to_active_row)
        _v6.addWidget(self.prompt_health_bar)
        _v6.addWidget(self._build_submit_bar())
        self._font_points = float(ctx.config.get('ui.font_size', 10) or 10)
        self._theme_id = str(ctx.config.get('general.theme', 'pastel'))
        self.zoom = clamp_zoom(float(ctx.config.get('ui.prompt_zoom', 1.0)))
        self._zoom_persister = ZoomPersister(ctx.config, 'ui.prompt_zoom', self)
        self._wheel_zoom = CtrlWheelZoom(lambda steps: self.set_zoom(zoom_after(self.zoom, steps)), self)
        self.table.viewport().installEventFilter(self._wheel_zoom)
        self.table.setToolTip('可把图片拖到某一行设为参考图；把 txt/csv/tsv 表格文件拖进来批量导入任务行')
        enable_drop(self.table, {'image', 'file'}, self._on_drop_files, extensions=IMAGE_EXTS | {'.txt', '.csv', '.tsv'}, hint='松开：图片设参考图 / 表格文件导入行', on_reject=lambda msg: QMessageBox.warning(self, '拖拽', msg), viewport=True)
        self._apply_zoom()
        self.last_preflight = None
        self._cooldown_timer = QTimer(self)
        self._cooldown_timer.setInterval(1000)
        self._cooldown_timer.timeout.connect(self._tick_cooldown_countdown)
        self._cooldown_timer.start()
        self.rebuild()

    def row_height(self) -> int:
        return round(ROW_HEIGHT * self.zoom * getattr(self, '_font_points', 10) / 10)

    def set_font_points(self, points: float) -> None:
        points = max(8.0, min(20.0, float(points)))
        if points == getattr(self, '_font_points', 10):
            return
        self._font_points = points
        self._apply_zoom()

    def set_zoom(self, zoom: float) -> None:
        zoom = clamp_zoom(zoom)
        if zoom == self.zoom:
            return
        self.zoom = zoom
        self._apply_zoom()
        self._zoom_persister.schedule(zoom)

    def _apply_zoom(self) -> None:
        _v0 = self.table.font()
        _v2 = max(9, round(13 * self.zoom * getattr(self, '_font_points', 10) / 10))
        _v0.setPixelSize(_v2)
        self.table.setFont(_v0)
        self.table.setStyleSheet(f'font-size: {_v2}px;')
        self.table.horizontalHeader().setStyleSheet(f'font-size: {_v2}px;')
        self.table.verticalHeader().setDefaultSectionSize(self.row_height())
        for _v3 in range(self.table.rowCount()):
            _v1 = self.table.item(_v3, 0) is not None and str(self.table.item(_v3, 0).data(Qt.ItemDataRole.UserRole) or '').startswith('group:')
            self.table.setRowHeight(_v3, round(24 * self.zoom * getattr(self, '_font_points', 10) / 10) if _v1 else self.row_height())

    def set_theme(self, theme_id: str) -> None:
        self._theme_id = theme_id
        for _v4 in self.rows:
            self._paint_row(_v4)
        from PySide6.QtWidgets import QToolButton
        _v1 = themes.palette(theme_id)['text']
        for _v5 in range(self.table.rowCount()):
            _v2 = self.table.cellWidget(_v5, COL['操作'])
            if _v2 is None:
                continue
            for _v0 in _v2.findChildren(QToolButton):
                _v3 = _v0.property('icon_name')
                if _v3:
                    _v0.setIcon(qta.icon(_v3, color=_v1))
        if hasattr(self, 'keyword_edit') and self.keyword_edit.text().strip():
            self.rebuild()

    def _build_toolbar(self):
        from flow_studio.ui.ui_widgets import LabeledComboBox, keep_button_text_visible, section_row
        _v8 = QWidget()
        _v13 = QVBoxLayout(_v8)
        _v13.setContentsMargins(0, 0, 0, 0)
        _v13.setSpacing(4)
        _v15, _v4 = section_row('任务')
        _v13.addWidget(_v15)
        self.batch_edit = QLineEdit()
        self.batch_edit.setPlaceholderText('批次名（新行/导入默认）')
        self.batch_edit.setFixedWidth(190)
        self.batch_edit.setClearButtonEnabled(True)
        _v4.addWidget(self.batch_edit)
        for _v9, _v10, _v14 in [('fa5s.plus', '新增行', lambda: self.add_rows([pr.PromptRow(batch_name=self._default_batch())])), ('fa5s.paste', '粘贴导入', self.paste_from_clipboard), ('fa5s.table', 'Sheets 导入', self._import_sheet), ('fa5s.copy', '复制选中', self.duplicate_selected), ('fa5s.trash', '删除选中', self.delete_selected), ('fa5s.layer-group', '套用模板', self.apply_template_dialog), ('fa5s.video', '运镜预设', self.apply_camera_dialog), ('fa5s.book', '模板库', self.open_template_manager), ('fa5s.flask', 'Prompt 实验室', self.open_prompt_lab_for_selection)]:
            _v5 = QPushButton(qta.icon(_v9), _v10)
            _v5.setToolTip({'新增行': '在表格末尾加一行空白任务', '粘贴导入': '批量粘贴：空行分隔多组/TSV 多列/JSON 数组，自动新建多行，Prompt 填内容、其他列用默认配置；长 Prompt 整段不拆', 'Sheets 导入': '填 Google Sheets 链接，按表头映射填表', '复制选中': '复制选中的行生成新草稿（含历史/失败行，可再编辑）', '删除选中': '删除选中的任务行（含草稿、失败与已完成行，Ctrl+Z 可撤销；运行中任务受保护）', '套用模板': '选提示词模板填变量，批量套用到选中行（替换/追加，可撤销）', '运镜预设': '把运镜短语（推近/摇移/一镜到底等）追加到选中行，已含不重复追加', '模板库': '管理提示词模板与运镜预设（增删改，存本地 JSON）', 'Prompt 实验室': '打开《Prompt 实验室》：128K+ 长上下文注意力与冲突体检、多版本高亮 Diff、多选行爆款共性骨架提炼'}.get(_v10, _v10))
            keep_button_text_visible(_v5)
            _v5.clicked.connect(lambda _checked=False, _slot=_v14: _slot())
            _v4.addWidget(_v5)
        _v6, _v4 = section_row('批量设置')
        _v13.addWidget(_v6)
        self.bulk_platform = LabeledComboBox([('不改', '')] + [(_v11.name, _v11.id) for _v11 in registered_platforms()], tooltip='批量改选中行的平台（不改=保持原样）', category='平台')
        _v4.addWidget(self.bulk_platform)
        self.bulk_aspect = LabeledComboBox([('不改', ''), ('9:16', '9:16'), ('16:9', '16:9'), ('1:1', '1:1'), ('4:3', '4:3'), ('3:4', '3:4')], tooltip='批量改选中行的宽高比', category='比例')
        _v4.addWidget(self.bulk_aspect)
        self.bulk_count = LabeledComboBox([('不改', ''), ('x1', 'x1'), ('x2', 'x2'), ('x3', 'x3'), ('x4', 'x4')], tooltip='批量改选中行的生成数量（Flow 生图 x1-x4；不支持该数量的平台/模式行明确提示不静默改）', category='数量')
        _v4.addWidget(self.bulk_count)
        self.bulk_download_resolution = LabeledComboBox([('不改', ''), ('原图', 'original'), ('1k', '1k'), ('2k', '2k'), ('4k', '4k')], tooltip='批量下载分辨率（平台不支持的档位提交时会明确报错）', category='分辨率')
        _v4.addWidget(self.bulk_download_resolution)
        self.bulk_mode = LabeledComboBox([('不改', ''), ('生图', '生图'), ('图生词', '图生词'), ('生视频', '生视频'), ('文生视频', '文生视频'), ('图生视频', '图生视频'), ('参考生视频', '参考生视频')], tooltip='批量改选中行模式（Flow 生图/生视频、Vidu 文生/图生/参考生视频、GPT 生图/图生词；模型随模式联动）', category='模式')
        _v4.addWidget(self.bulk_mode)
        self.bulk_group = LabeledComboBox([('不改', None), ('不限', ''), ('生词组', '生词组'), ('刷图组', '刷图组'), ('未分组', '未分组')], tooltip='批量为选中任务指定浏览器职责分组（如将图生词指派给生词组，生图指派给刷图组）', category='分组')
        _v4.addWidget(self.bulk_group)
        self.bulk_model = WideComboBox()
        self.bulk_model.setEditable(True)
        self.bulk_model.addItem('')
        _v2 = set()
        for _v12 in registered_platforms():
            for _v0 in _v12.mode_names():
                for _v1 in _v12.models_for(_v0):
                    if _v1 not in _v2:
                        _v2.add(_v1)
                        self.bulk_model.addItem(_v1)
        self.bulk_model.setFixedWidth(118)
        self.bulk_model.lineEdit().setPlaceholderText('模型：不改')
        self.bulk_model.setToolTip('批量模型（可手填，空=不改）')
        _v4.addWidget(self.bulk_model)
        self.bulk_naming_scheme = WideComboBox()
        self.bulk_naming_scheme.setEditable(True)
        self.bulk_naming_scheme.addItem('')
        from flow_studio.common import output_naming
        self.bulk_naming_scheme.addItems(list(output_naming.NAMING_PRESETS))
        _v7 = self.ctx.config.get('output.naming_schemes', {}) or {}
        if isinstance(_v7, dict):
            self.bulk_naming_scheme.addItems(list(_v7))
        self.bulk_naming_scheme.setFixedWidth(142)
        self.bulk_naming_scheme.lineEdit().setPlaceholderText('命名方案：不改')
        self.bulk_naming_scheme.setToolTip('批量命名方案（空=不改）')
        _v4.addWidget(self.bulk_naming_scheme)
        from flow_studio.ui.ui_widgets import LabeledComboBox as _LCB
        self.bulk_assign = _LCB([('不改', None), ('自动轮换', '')], tooltip='手动指定选中行用哪个浏览器（指定后不自动轮换；不可用时按设置排队等待或回退自动）', category='浏览器')
        _v4.addWidget(self.bulk_assign)
        _v3 = QPushButton('应用到选中')
        _v3.setToolTip('把批量设置的平台/宽高比/下载分辨率/模型/命名方案应用到选中的行')
        keep_button_text_visible(_v3)
        _v3.clicked.connect(self.apply_bulk)
        _v4.addWidget(_v3)
        return _v8

    def _build_filter_bar(self):
        from PySide6.QtWidgets import QCheckBox
        from flow_studio.ui.ui_widgets import LabeledComboBox, keep_button_text_visible, section_row, style_button
        _v2, _v0 = section_row('筛选')
        self.state_filter = LabeledComboBox([('全部状态', '')] + [(_v5, _v5) for _v5 in pr.ROW_STATES], tooltip='按状态筛选', category='状态')
        self.state_filter.currentIndexChanged.connect(lambda *_: self.rebuild())
        _v0.addWidget(self.state_filter)
        self.group_filter = LabeledComboBox([('全部分组', ''), ('不限分组', '__ungrouped__'), ('生词组', '生词组'), ('刷图组', '刷图组'), ('未分组', '未分组')], tooltip='按任务的浏览器职责分组筛选', category='分组')
        self.group_filter.currentIndexChanged.connect(lambda *_: self.rebuild())
        _v0.addWidget(self.group_filter)
        self.keyword_edit = QLineEdit()
        self.keyword_edit.setPlaceholderText('关键词搜索（Prompt/批次/模型/错误）')
        self.keyword_edit.setFixedWidth(230)
        self.keyword_edit.setClearButtonEnabled(True)
        self._keyword_timer = QTimer(self)
        self._keyword_timer.setSingleShot(True)
        self._keyword_timer.setInterval(250)
        self._keyword_timer.timeout.connect(self.rebuild)
        self.keyword_edit.textChanged.connect(lambda *_: self._keyword_timer.start())
        _v0.addWidget(self.keyword_edit)
        self.favorites_only = QCheckBox('仅收藏')
        self.favorites_only.setToolTip('只显示已标记收藏的行')
        self.favorites_only.toggled.connect(lambda *_: self.rebuild())
        _v0.addWidget(self.favorites_only)
        for _v3, _v4, _v7, _v6 in [('fa5s.star', '批量收藏', '把选中行标记收藏（已提交同步台账）', lambda: self.set_favorites_selected(True)), ('fa5s.star-half-alt', '取消收藏', '把选中行取消收藏', lambda: self.set_favorites_selected(False)), ('fa5s.download', '下载收藏', '手动批量下载已收藏且已生成的 Flow 结果（不重跑生成、不重复扣积分）', self.download_favorites), ('fa5s.file-export', '导出收藏', '把收藏清单复制到剪贴板（TSV）', self.export_favorites)]:
            _v1 = style_button(QPushButton(qta.icon(_v3), _v4))
            _v1.setToolTip(_v7)
            keep_button_text_visible(_v1)
            _v1.clicked.connect(lambda _checked=False, _slot=_v6: _slot())
            _v0.addWidget(_v1)
        self.count_label = QLabel('0 行')
        self.count_label.setContentsMargins(6, 0, 4, 0)
        _v0.addWidget(self.count_label)
        return _v2

    def _build_submit_bar(self):
        from flow_studio.ui.ui_widgets import AutoHideLabel, keep_button_text_visible, section_row, style_button
        _v3 = QWidget()
        _v6 = QVBoxLayout(_v3)
        _v6.setContentsMargins(0, 0, 0, 0)
        _v6.setSpacing(4)
        _v9, _v1 = section_row('提交')
        _v6.addWidget(_v9)
        _v8 = style_button(QPushButton(qta.icon('fa5s.play'), '提交全部草稿'), 'primary')
        _v8.setToolTip('把全部草稿行提交到任务队列开始生成')
        _v8.clicked.connect(lambda: self.submit_rows(None))
        _v10 = style_button(QPushButton(qta.icon('fa5s.check'), '提交选中'))
        _v10.setToolTip('只提交选中的行，其余草稿保留')
        _v10.clicked.connect(lambda: self.submit_rows(self.selected_rows()))
        self.force_start_btn = style_button(QPushButton(qta.icon('fa5s.bolt'), '立即开始（忽略冷却）'))
        self.force_start_btn.setToolTip('无视账号冷却时间立即开始选中行（或当前排队等待冷却的任务）：\n自动清零目标浏览器冷却倒计时并立即唤醒调度执行')
        self.force_start_btn.clicked.connect(lambda: self.start_rows_ignore_cooldown())
        for _v4, _v5, _v11, _v7 in [('fa5s.pause-circle', '暂停任务', '暂停选中任务（可改参数后继续）', lambda: self._collab_selected('pause')), ('fa5s.play-circle', '继续任务', '恢复选中的暂停任务', lambda: self._collab_selected('resume')), ('fa5s.ban', '取消任务', '取消选中任务（运行中在步骤边界生效）', lambda: self._collab_selected('cancel')), ('fa5s.check-circle', '审核通过下载', '人工审核门：批准已生成任务补下载', lambda: self._collab_selected('approve')), ('fa5s.hand-paper', '人工接管', '接管选中任务账号的浏览器（弹出窗口，自动化让行）', lambda: self._collab_selected('takeover')), ('fa5s.undo', '交还账号', '交还接管的账号，自动化继续', lambda: self._collab_selected('release')), ('fa5s.wrench', '异常后继续', '异常人工处理后一键继续（已提交只补下载原结果）', lambda: self._collab_selected('manual_resume'))]:
            _v2 = style_button(QPushButton(qta.icon(_v4), _v5))
            _v2.setToolTip(_v11)
            keep_button_text_visible(_v2)
            _v2.clicked.connect(lambda _checked=False, _slot=_v7: _slot())
            _v1.addWidget(_v2)
        self.pause_btn = style_button(QPushButton(qta.icon('fa5s.pause'), '暂停/继续'))
        self.pause_btn.setToolTip('暂停调度新任务（正在跑的任务不受影响），再点继续')
        self.pause_btn.clicked.connect(self._toggle_pause)
        for _v0 in (self.force_start_btn, self.pause_btn, _v10, _v8):
            keep_button_text_visible(_v0)
            _v1.addWidget(_v0)
        self.log_label = AutoHideLabel('')
        self.log_label.setWordWrap(True)
        self.log_label.setContentsMargins(72, 0, 4, 0)
        self.log_label.hide()
        _v6.addWidget(self.log_label)
        return _v3

    def _toggle_pause(self) -> None:
        if self.ctx.engine.paused:
            self.ctx.engine.resume()
        else:
            self.ctx.engine.pause()

    def _default_batch(self) -> str:
        return self.batch_edit.text().strip() or 'batch'

    def _defaults(self) -> dict:
        _v3 = registered_platforms()[0] if registered_platforms() else None
        _v0 = self.ctx.config
        _v1 = {'batch_name': self._default_batch(), 'platform': str(_v0.get('generation.default_platform', '') or (_v3.id if _v3 else 'flow')), 'model': next(iter(_v3.models), '') if _v3 else '', 'aspect': '9:16'}
        for _v2 in ('mode', 'model', 'aspect', 'duration', 'resolution', 'count', 'download_resolution', 'naming_scheme', 'qc_rules'):
            _v4 = _v0.get(f'generation.default_{_v2}', '')
            if _v4:
                _v1[_v2] = str(_v4)
        return _v1

    def _meta_for(self, platform: str):
        _v0 = registered_platforms()
        return next((m for m in _v0 if m.id == platform), _v0[0] if _v0 else None)

    def options_for(self, kind: str, table_row: int) -> list[str]:
        _v5 = registered_platforms()
        if kind == 'platform':
            return [_v3.id for _v3 in _v5]
        if kind == 'account_group':
            _v7 = getattr(self.ctx, 'pool', None)
            _v2 = getattr(_v7, 'list_groups', None)
            _v1 = _v2() if callable(_v2) else ['生词组', '刷图组', '未分组']
            return ['不限'] + [_v0 for _v0 in _v1 if _v0 != '不限']
        _v8 = self._row_at(table_row)
        _v4 = self._meta_for(_v8.platform if _v8 else '')
        if _v4 is None:
            return []
        _v9 = {'mode': _v8.mode if _v8 else '', 'model': _v8.model if _v8 else ''}
        _v6 = _v4.options_for(kind, _v9)
        if _v6:
            return list(_v6)
        if kind == 'model':
            return _v4.models_for(_v9['mode'])
        if kind == 'aspect':
            return list(_v4.capabilities.aspects)
        return ['']

    def disabled_options(self, kind: str, table_row: int) -> set:
        if kind != 'download_resolution':
            return set()
        _v1 = self._row_at(table_row)
        _v0 = self._meta_for(_v1.platform if _v1 else '')
        if _v0 is None:
            return set()
        from flow_studio.platforms.base import DOWNLOAD_RESOLUTIONS
        _v2 = set(_v0.supported_download_resolutions())
        return {_v3 for _v3 in DOWNLOAD_RESOLUTIONS if _v3 not in _v2}

    def apply_mode_linkage(self, row: pr.PromptRow) -> str:
        _v1 = self._meta_for(row.platform)
        if _v1 is None:
            return ''
        _v4 = []
        _v2 = _v1.normalize_mode(row.mode, {'model': row.model})
        if row.mode != _v2:
            row.mode = _v2
        _v3 = _v1.models_for(_v2)
        if _v3 and row.model not in _v3:
            _v4.append(f"模型 {row.model or '（空）'} 不属于{_v2}，已回退 {_v1.default_model_for(_v2)}")
            row.model = _v1.default_model_for(_v2)
        _v6 = {'mode': _v2, 'model': row.model}
        for key in ('duration', 'aspect', 'resolution', 'count'):
            _v5 = _v1.linkage_options(key, _v6)
            if not _v5:
                if key == 'duration':
                    row.duration = ''
                continue
            if getattr(row, key) not in _v5:
                _v0 = next((f.get('default') for f in _v1.fields if f.get('key') == key), '')
                setattr(row, key, _v0 if _v0 in _v5 else _v5[0])
        return '；'.join(_v4)

    def apply_platform_defaults(self, row: pr.PromptRow, force: bool=False) -> None:
        _v2 = self._meta_for(row.platform)
        if _v2 is None:
            return
        if force:
            row.mode = _v2.default_mode or _v2.mode_names()[0]
            row.model = _v2.default_model_for(row.mode)
        for _v0 in _v2.fields:
            _v1 = _v0['key']
            if hasattr(row, _v1) and (force or not getattr(row, _v1)):
                setattr(row, _v1, str(_v0.get('default', '')))
        _v3 = self.apply_mode_linkage(row)
        if _v3:
            self.log_label.setText(_v3)

    def add_rows(self, new_rows: list[pr.PromptRow]) -> None:
        for _v0 in new_rows:
            self.apply_platform_defaults(_v0)
        self.rows.extend(new_rows)
        self.rebuild()
        self.rows_changed.emit()

    def selected_rows(self) -> list[pr.PromptRow]:
        _v1 = []
        for _v0 in self.table.selectionModel().selectedRows():
            _v2 = self._row_at(_v0.row())
            if _v2:
                _v1.append(_v2)
        return _v1

    def _row_at(self, table_row: int) -> pr.PromptRow | None:
        _v0 = self.table.item(table_row, COL['序号'])
        if _v0 is None:
            return None
        row_id = _v0.data(Qt.ItemDataRole.UserRole)
        return next((r for r in self.rows if r.row_id == row_id), None)

    def _snapshot(self) -> dict:
        return {'rows': [{**_v0.to_draft(), '_readonly': bool(_v0.readonly)} for _v0 in self.rows], 'dismissed': sorted(self._dismissed_task_ids)}

    def _restore_snapshot(self, snap) -> None:
        if isinstance(snap, dict):
            _v3 = snap.get('rows') or []
            _v5: list[pr.PromptRow] = []
            for _v0 in _v3:
                _v1 = dict(_v0)
                _v6 = bool(_v1.pop('_readonly', False))
                _v7 = pr.PromptRow.from_draft(_v1)
                _v7.readonly = _v6
                _v5.append(_v7)
            self.rows = _v5
            self._dismissed_task_ids = {str(_v8) for _v8 in snap.get('dismissed') or [] if str(_v8).strip()}
        else:
            _v4 = [_v2 for _v2 in self.rows if _v2.readonly]
            self.rows = [pr.PromptRow.from_draft(_v0) for _v0 in snap] + _v4
        self.rebuild()
        self.rows_changed.emit()

    def push_undo(self) -> None:
        self._undo_stack.append(self._snapshot())
        del self._undo_stack[:-50]
        self._redo_stack.clear()

    def undo(self) -> bool:
        if not self._undo_stack:
            self.log_label.setText('没有可撤销的操作')
            return False
        self._redo_stack.append(self._snapshot())
        self._restore_snapshot(self._undo_stack.pop())
        self.log_label.setText('已撤销（Ctrl+Shift+Z 重做）')
        return True

    def redo(self) -> bool:
        if not self._redo_stack:
            self.log_label.setText('没有可重做的操作')
            return False
        self._undo_stack.append(self._snapshot())
        self._restore_snapshot(self._redo_stack.pop())
        self.log_label.setText('已重做')
        return True

    def clear_drafts(self) -> int:
        _v0 = [_v1 for _v1 in self.rows if not _v1.readonly and _v1.state == '草稿']
        if not _v0:
            return 0
        self.push_undo()
        self.rows = [_v1 for _v1 in self.rows if _v1 not in _v0]
        self.rebuild()
        self.rows_changed.emit()
        return len(_v0)

    def clear_sample_rows(self) -> int:
        _v1 = [_v0 for _v0 in self.rows if not _v0.readonly and _v0.batch_name == '示例']
        if not _v1:
            return 0
        self.push_undo()
        self.rows = [_v0 for _v0 in self.rows if _v0 not in _v1]
        self.rebuild()
        self.rows_changed.emit()
        return len(_v1)

    def export_view_tsv(self) -> str:
        _v3 = pr.filter_rows(self.rows, self.state_filter.currentData() or '', self.keyword_edit.text(), favorites_only=bool(getattr(self, 'favorites_only', None) and self.favorites_only.isChecked()), account_group=str(self.group_filter.currentData() if hasattr(self, 'group_filter') else ''))
        _v0 = ['批次\t平台\t模型\t宽高比\t下载分辨率\tPrompt\t尾帧图\tQC 规则\t状态']
        for _v2 in _v3:
            _v1 = '"' + _v2.prompt.replace('"', '""') + '"'
            _v0.append('\t'.join([_v2.batch_name, _v2.platform, _v2.model, _v2.aspect, _v2.download_resolution, _v1, _v2.end_image, _v2.qc_rules, _v2.state]))
        return '\n'.join(_v0)

    def copy_view_to_clipboard(self) -> int:
        from flow_studio.ui.ui_widgets import copy_text
        _v1 = self.export_view_tsv()
        copy_text(_v1)
        _v0 = max(0, len(_v1.splitlines()) - 1)
        self.log_label.setText(f'已复制当前视图 {_v0} 行到剪贴板')
        return _v0

    def duplicate_selected(self) -> None:
        import copy
        _v1 = []
        for _v2 in self.selected_rows():
            _v0 = copy.deepcopy(_v2)
            _v0.row_id = pr.PromptRow().row_id
            _v0.readonly = False
            _v0.source = '手动'
            _v0.state, _v0.task_id, _v0.account_id, _v0.error = ('草稿', '', '', '')
            _v1.append(_v0)
        if _v1:
            self.add_rows(_v1)

    def _is_row_running(self, r: pr.PromptRow) -> bool:
        if r.state in ('运行', '切图/QC'):
            return True
        if r.task_id and getattr(self.ctx, 'ledger', None) is not None:
            _v0 = self.ctx.ledger.get(r.task_id)
            if _v0 is not None and _v0.state in ('RUNNING', 'DOWNLOADED', 'SPLIT', 'QC_PENDING'):
                return True
        return False

    def delete_rows(self, rows_to_delete, *, confirm_threshold: int=10) -> int:
        _v9: list[pr.PromptRow] = []
        _v6: set[str] = set()
        for _v4 in list(rows_to_delete or []):
            if _v4 is not None and _v4.row_id not in _v6:
                _v6.add(_v4.row_id)
                _v9.append(_v4)
        if not _v9:
            self.log_label.setText('请先选中要删除的任务行')
            return 0
        _v0 = [_v4 for _v4 in _v9 if not self._is_row_running(_v4)]
        _v5 = [_v4 for _v4 in _v9 if self._is_row_running(_v4)]
        if not _v0:
            self.log_label.setText(f'选中的 {len(_v5)} 行正在运行中，请先点击「取消任务」停止后再删除')
            return 0
        if len(_v0) >= confirm_threshold:
            from flow_studio.ui.ui_interaction import confirm_danger
            if not confirm_danger(self, '批量删除', '将从表格删除选中的任务行（已落盘图片保留在磁盘，可按 Ctrl+Z 撤销）。', count=len(_v0), undoable=True):
                return 0
        self.push_undo()
        _v3 = getattr(self.ctx, 'ledger', None)
        _v2 = getattr(self.ctx, 'engine', None)
        for _v4 in _v0:
            if not _v4.task_id:
                continue
            self._dismissed_task_ids.add(_v4.task_id)
            if _v3 is not None and _v2 is not None:
                _v8 = _v3.get(_v4.task_id)
                if _v8 is not None and _v8.state in ('PENDING', 'GENERATED', 'MANUAL_REVIEW'):
                    try:
                        _v2.cancel_task(_v4.task_id, actor='human')
                    except Exception:
                        pass
        _v1 = {_v4.row_id for _v4 in _v0}
        self.rows = [_v4 for _v4 in self.rows if _v4.row_id not in _v1]
        self.rebuild()
        self.rows_changed.emit()
        _v7 = f'（已跳过 {len(_v5)} 行运行中任务）' if _v5 else ''
        self.log_label.setText(f'已删除 {len(_v0)} 行（Ctrl+Z 撤销）{_v7}')
        return len(_v0)

    def delete_selected(self) -> None:
        self.delete_rows(self.selected_rows(), confirm_threshold=10)

    def clear_failed_rows(self) -> int:
        _v0 = [_v1 for _v1 in self.rows if _v1.state == '失败']
        if not _v0:
            self.log_label.setText('当前没有失败行需要清理')
            return 0
        return self.delete_rows(_v0, confirm_threshold=20)

    def clear_completed_rows(self) -> int:
        _v0 = [_v1 for _v1 in self.rows if _v1.state == '完成']
        if not _v0:
            self.log_label.setText('当前没有已完成行需要清理')
            return 0
        return self.delete_rows(_v0, confirm_threshold=20)

    def move_row(self, row: pr.PromptRow, delta: int) -> None:
        _v0 = self.rows.index(row)
        _v1 = _v0 + delta
        if 0 <= _v1 < len(self.rows):
            self.rows[_v0], self.rows[_v1] = (self.rows[_v1], self.rows[_v0])
            self.rebuild()
            self.rows_changed.emit()

    def apply_bulk(self) -> None:
        _v13 = self.bulk_platform.value()
        _v9 = self.bulk_model.currentText().strip()
        _v2 = str(self.bulk_aspect.value() or '').strip()
        _v7 = str(self.bulk_download_resolution.value() or '').strip()
        _v10 = self.bulk_naming_scheme.currentText().strip()
        _v6 = str(self.bulk_mode.value() or '')
        _v4 = str(self.bulk_count.value() or '')
        _v3 = self.bulk_assign.value()
        _v5 = self.bulk_group.value() if hasattr(self, 'bulk_group') else None
        _v16 = []
        if self.selected_rows():
            self.push_undo()
        for _v15 in self.selected_rows():
            if _v15.readonly:
                continue
            if _v13 and _v13 != _v15.platform:
                _v15.platform = _v13
                self.apply_platform_defaults(_v15, force=True)
            if _v6:
                _v8 = self._meta_for(_v15.platform)
                if _v8 is not None and _v6 in _v8.mode_names():
                    _v15.mode = _v6
                else:
                    _v16.append(f'{_v15.platform} 不支持模式 {_v6}')
            if _v9:
                _v15.model = _v9
            _v11 = self.apply_mode_linkage(_v15)
            if _v11 and _v6:
                _v16.append(_v11)
            if _v2:
                _v15.aspect = _v2
            if _v4:
                _v8 = self._meta_for(_v15.platform)
                _v12 = _v8.linkage_options('count', {'mode': _v15.mode, 'model': _v15.model}) if _v8 is not None else []
                if _v4 in (_v12 or []):
                    _v15.count = _v4
                else:
                    _v16.append(f'{_v15.platform} {_v15.mode} 不支持数量 {_v4}')
            if _v7:
                _v8 = self._meta_for(_v15.platform)
                if _v8 is not None and _v7 not in _v8.supported_download_resolutions():
                    _v16.append(f'{_v15.platform} 不支持 {_v7}')
                else:
                    _v15.download_resolution = _v7
            if _v10:
                _v15.naming_scheme = _v10
            if _v5 is not None:
                _v15.account_group = str(_v5).strip()
            if _v3 is not None:
                if _v3 == '':
                    _v15.assigned_account_id = ''
                else:
                    _v14, _v0, _v1 = _v3.partition('/')
                    if _v14 != _v15.platform:
                        _v16.append(f'{_v15.platform} 行不能指定 {_v3}（平台不符）')
                    else:
                        _v15.assigned_account_id = _v1
        if _v16:
            QMessageBox.warning(self, '批量设置', '以下行未应用（不静默降级/错配）：\n' + '\n'.join(sorted(set(_v16))))
        self.rebuild()
        self.rows_changed.emit()

    def paste_image_from_clipboard(self) -> bool:
        _v0 = QApplication.clipboard().image()
        if _v0.isNull():
            return False
        _v5 = [_v3 for _v3 in self.selected_rows() if not _v3.readonly]
        if not _v5:
            QMessageBox.information(self, '贴图', '先选中一行，再 Ctrl+V 把剪贴板图片贴为该行参考图')
            return False
        import time as _time
        _v1 = self.ctx.dirs.data_dir / 'clipboard_refs'
        _v1.mkdir(parents=True, exist_ok=True)
        _v2 = _v1 / f'clip_{int(_time.time() * 1000)}.png'
        if not _v0.save(str(_v2)):
            QMessageBox.warning(self, '贴图', '剪贴板图片保存失败')
            return False
        _v4 = _v5[0]
        _v4.ref_images = list(_v4.ref_images) + [str(_v2)]
        self._paint_row(_v4)
        self.rows_changed.emit()
        self.log_label.setText(f'参考图已贴入：{_v2.name}')
        return True

    def paste_from_clipboard(self) -> int:
        if not QApplication.clipboard().image().isNull() and (not QApplication.clipboard().text().strip()):
            return 1 if self.paste_image_from_clipboard() else 0
        _v3 = QApplication.clipboard().text()
        _v2, _v0 = pr.parse_paste(_v3, self._defaults())
        if not _v2:
            QMessageBox.information(self, '粘贴导入', '剪贴板里没有可粘贴的 Prompt。\n支持：空行分隔多组（每组一个 Prompt）、Excel/Sheets TSV 多列（可带表头）、JSON 数组；自动新建多行，其他列用默认配置填充。')
            return 0
        self.add_rows(_v2)
        _v1 = {'json': 'JSON', 'tsv': '表格', 'groups': '空行分隔多组', 'single': '单组'}.get(_v0, _v0)
        self.log_label.setText(f'粘贴导入（{_v1}）：新建 {len(_v2)} 行，Prompt 已填充、其他列用默认配置')
        return len(_v2)

    def _import_sheet(self) -> None:
        from PySide6.QtWidgets import QInputDialog
        if getattr(self, '_sheet_importing', False):
            self.log_label.setText('Sheets 正在拉取中，请稍候…')
            return
        _v0, _v1 = QInputDialog.getText(self, 'Google Sheets 导入', '表格链接（公开/链接共享；多列按表头映射填表）')
        if not _v1 or not _v0.strip():
            return
        self._fetch_sheet_async(_v0.strip())

    def _fetch_sheet_async(self, link: str) -> None:
        from flow_studio.services import sheets_import
        from flow_studio.ui.ui_widgets import run_in_background
        self._sheet_importing = True
        self.log_label.setText('正在拉取 Google Sheets…（界面可继续操作）')
        run_in_background(lambda: sheets_import.fetch_rows(link, config_get=self.ctx.config.get), self._on_sheet_fetched)

    def _on_sheet_fetched(self, matrix, error) -> None:
        self._sheet_importing = False
        if error is not None:
            QMessageBox.warning(self, '导入失败', str(error))
            self.log_label.setText(f'Sheets 导入失败：{error}')
            return
        _v0 = pr.rows_from_matrix(matrix, self._defaults(), source='表格')
        if _v0:
            self.add_rows(_v0)
            self.log_label.setText(f'Sheets 导入：新建 {len(_v0)} 行')
        else:
            QMessageBox.information(self, '导入', '表格里没有可识别的 Prompt 行')

    def _on_drop_files(self, paths: list[str], _text: str, event=None) -> None:
        _v2 = [_v3 for _v3 in paths if Path(_v3).suffix.lower() in IMAGE_EXTS]
        _v6 = [_v3 for _v3 in paths if _v3 not in _v2]
        for _v4 in _v6:
            try:
                _v7 = Path(_v4).read_text(encoding='utf-8-sig', errors='replace')
            except OSError as _v1:
                QMessageBox.warning(self, '拖拽导入', f'{Path(_v4).name} 读取失败：{_v1}')
                continue
            _v5, _v0 = pr.parse_paste(_v7, self._defaults())
            if _v5:
                self.add_rows(_v5)
                self.log_label.setText(f'拖拽导入 {Path(_v4).name}：{len(_v5)} 行')
            else:
                QMessageBox.information(self, '拖拽导入', f'{Path(_v4).name} 里没有可识别的 Prompt 行')
        if _v2:
            self.drop_ref_images(_v2, event)

    def drop_ref_images(self, images: list[str], event=None) -> bool:
        _v2 = None
        if event is not None and hasattr(event, 'position'):
            _v4 = self.table.rowAt(int(event.position().y()))
            if _v4 >= 0:
                _v2 = self._row_at(_v4)
        if _v2 is None:
            _v3 = self.selected_rows()
            _v2 = _v3[0] if _v3 else None
        if _v2 is not None and _v2.readonly:
            QMessageBox.information(self, '拖拽', '该行是已提交任务（只读），不能改参考图')
            return False
        if _v2 is None:
            _v2 = pr.PromptRow(batch_name=self._default_batch())
            self.add_rows([_v2])
        _v0 = list(_v2.ref_images)
        for _v1 in images:
            if _v1 not in _v0:
                _v0.append(_v1)
        _v2.ref_images = _v0
        self._paint_row(_v2)
        self.rows_changed.emit()
        self.log_label.setText(f'参考图已设置：{len(_v0)} 张（拖拽）')
        return True

    def keyPressEvent(self, event) -> None:
        from flow_studio.ui.ui_interaction import ime_composing
        _v1 = event.modifiers()
        _v0 = bool(_v1 & Qt.KeyboardModifier.ControlModifier)
        _v2 = bool(_v1 & Qt.KeyboardModifier.ShiftModifier)
        if _v0 and event.key() == Qt.Key.Key_Z:
            self.redo() if _v2 else self.undo()
            return
        if _v0 and event.key() == Qt.Key.Key_Y:
            self.redo()
            return
        if _v0 and event.key() == Qt.Key.Key_A and self.table.hasFocus():
            self.table.selectAll()
            return
        if event.key() == Qt.Key.Key_Delete and self.table.hasFocus() and (not ime_composing()):
            self.delete_selected()
            return
        if event.key() == Qt.Key.Key_Escape and self.keyword_edit.text():
            self.keyword_edit.clear()
            return
        if event.matches(QKeySequence.StandardKey.Paste) and self.table.hasFocus():
            self.paste_from_clipboard()
            return
        super().keyPressEvent(event)

    def _on_cell_clicked(self, tr: int, col: int) -> None:
        if col != COL['收藏']:
            return
        _v0 = self._row_at(tr)
        if _v0 is not None:
            self.toggle_favorite(_v0)

    def toggle_favorite(self, row: pr.PromptRow) -> None:
        self.set_favorites([row], not row.favorite)

    def set_favorites(self, rows, favorite: bool) -> None:
        rows = list(rows or [])
        for _v0 in rows:
            _v0.favorite = bool(favorite)
            self._paint_row(_v0)
        _v1 = [_v0.task_id for _v0 in rows if _v0.task_id]
        if _v1:
            self.ctx.engine.set_favorites(_v1, favorite)
        if rows:
            self.log_label.setText(f"{('已收藏' if favorite else '已取消收藏')} {len(rows)} 行")
            self.rows_changed.emit()

    def set_favorites_selected(self, favorite: bool) -> None:
        _v0 = self.selected_rows()
        if not _v0:
            self.log_label.setText('先选中要收藏的行')
            return
        self.set_favorites(_v0, favorite)

    def download_favorites(self) -> list[str]:
        _v0 = self.ctx.engine.download_favorites(platform='flow')
        self.log_label.setText(f'收藏补下载入队 {len(_v0)} 个' if _v0 else '没有已收藏且待下载的 Flow 结果')
        self.sync_from_ledger()
        return _v0

    def export_favorites(self) -> str:
        _v1 = self.ctx.engine.export_favorites()
        _v2 = ['id\tplatform\tstate\tbatch\traw_path\tprompt']
        for _v0 in _v1:
            _v2.append('\t'.join([_v0['id'], _v0['platform'], _v0['state'], _v0['batch_name'], _v0['raw_path'], _v0['prompt'].replace('\t', ' ').replace('\n', ' ')]))
        _v3 = '\n'.join(_v2)
        QApplication.clipboard().setText(_v3)
        self.log_label.setText(f'已复制收藏清单 {len(_v1)} 条到剪贴板')
        return _v3

    def _collab_selected(self, action: str) -> None:
        _v3 = [_v2 for _v2 in self.selected_rows() if _v2.task_id]
        if not _v3:
            self.log_label.setText('先选中已提交的任务行')
            return
        _v1 = self.ctx.engine
        _v0 = 0
        _v4 = 0
        for _v2 in _v3:
            _v5 = self.ctx.ledger.get(_v2.task_id)
            if _v5 is None:
                continue
            if action == 'pause':
                _v1.pause_task(_v2.task_id, actor='human')
            elif action == 'resume':
                _v1.resume_task(_v2.task_id, actor='human')
            elif action == 'cancel':
                if _v5.state in ('FAILED', 'APPROVED'):
                    _v4 += 1
                    continue
                _v1.cancel_task(_v2.task_id, actor='human')
            elif action == 'approve':
                _v0 += len(_v1.approve_download(task_ids=[_v2.task_id], actor='human'))
                continue
            elif action == 'takeover':
                if _v5.account_id:
                    _v1.takeover_account(_v5.platform, _v5.account_id)
            elif action == 'release':
                if _v5.account_id:
                    _v1.release_account(_v5.platform, _v5.account_id)
            elif action == 'manual_resume':
                _v1.resume_after_manual(_v2.task_id, actor='human')
            _v0 += 1
        if action == 'cancel' and _v4 and (not _v0):
            self.log_label.setText(f'所选 {_v4} 个任务已是终态（失败/完成），无需取消；要重跑请用「立即开始」或右键「强制重新生成」')
        else:
            self.log_label.setText(f'人工干预 {action}：{_v0} 个' + (f'（另 {_v4} 个已是终态已跳过）' if _v4 else ''))
        self.sync_from_ledger()

    def submit_rows(self, rows: list[pr.PromptRow] | None) -> list[str]:
        from flow_studio.common.app_meta import is_preview_stub, show_native_core_required_dialog
        if is_preview_stub(getattr(self.ctx, 'engine', None)):
            show_native_core_required_dialog(self, '批量生图 / 生视频调度引擎')
            return []
        if getattr(self, '_submitting_in_progress', False):
            return []
        self._submitting_in_progress = True
        try:
            _v3 = [_v1 for _v1 in (rows if rows is not None else self.rows) if not _v1.readonly and _v1.state in ('草稿', '失败') and _v1.prompt.strip()]
            if not _v3:
                QMessageBox.information(self, '提交', '没有可提交的草稿行')
                return []
            if not self._preflight_ok(_v3):
                return []
            try:
                _v5 = self.ctx.engine.submit_tasks([_v1.to_submit_dict() for _v1 in _v3])
            except ValueError as _v0:
                QMessageBox.warning(self, '提交校验失败', str(_v0))
                return []
            for _v2, _v4 in zip(_v3, _v5):
                _v2.task_id = _v4
                _v2.state = '排队'
                _v2.error = ''
            self.rebuild()
            self.rows_changed.emit()
            return _v5
        finally:
            self._submitting_in_progress = False

    def _is_cli_platform(self, platform_id: str) -> bool:
        _v0 = self._meta_for(platform_id)
        if _v0 is None:
            return False
        return bool(getattr(_v0, 'kind', '') == 'cli' or getattr(_v0, 'is_cli', False) or (not _v0.capabilities.requires_account))

    def _preflight_ok(self, targets) -> bool:
        if not bool(self.ctx.config.get('ui.preflight_on_submit', True)):
            return True
        from flow_studio.ui.ui_interaction import confirm_danger, preflight_accounts
        if isinstance(targets, int):
            _v22 = int(targets)
            _v0 = self.ctx.pool.list()
            if not _v0:
                self.log_label.setText('提示：账号池为空，任务将排队等待添加账号')
                return True
            _v19 = preflight_accounts(_v0)
            self.last_preflight = _v19
            if _v19.ok:
                if _v19.warnings:
                    self.log_label.setText('预检预警：' + '；'.join(_v19.warnings[:2]))
                return True
            return confirm_danger(self, '提交预检', _v19.summary() + f'\n\n当前没有可用账号，{_v22} 个任务提交后将排队等待。仍要提交？', confirm_text='仍要提交')
        _v20 = list(targets)
        _v4 = [_v17 for _v17 in _v20 if not self._is_cli_platform(_v17.platform)]
        if _v20 and (not _v4):
            self.log_label.setText('Codex CLI 生图：无账号池，积分未知，约1-3分钟/张（需已 codex login）')
            return True
        _v22 = len(_v4)
        _v3: list[str] = []
        for _v17 in _v4:
            if _v17.platform not in _v3:
                _v3.append(_v17.platform)
        _v12 = [_v14 for _v14 in _v3 if _v14 in ('flow', 'gpt', 'vidu') and (not self.ctx.pool.list(_v14))]
        if _v12:
            self._wait_plugin_auto_discover(_v12)
        _v6: list[str] = []
        _v2: list[str] = []
        _v1: list[str] = []
        _v10 = []
        for _v15 in _v3:
            _v16 = self.ctx.pool.list(_v15)
            if not _v16:
                _v6.append(_v15)
                continue
            _v10.extend(_v16)
            _v18 = preflight_accounts(_v16)
            self.last_preflight = _v18
            if _v18.warnings:
                _v1.extend(_v18.warnings)
            if not _v18.ok:
                _v2.append(f'[{_v15}] {_v18.summary()}')
        _v5: set[tuple[str, str]] = set()
        for _v17 in _v4:
            _v7 = str(getattr(_v17, 'account_group', '') or '').strip()
            if not _v7 or _v17.platform in _v6:
                continue
            _v11 = (_v17.platform, _v7)
            if _v11 in _v5:
                continue
            _v5.add(_v11)
            _v8 = self.ctx.pool.list(_v17.platform, group=_v7)
            if not _v8:
                _v2.append(f'[{_v17.platform} · 分组:{_v7}] 该职责分组下尚未分配任何账号')
            else:
                _v9 = preflight_accounts(_v8)
                if not _v9.ok:
                    _v2.append(f'[{_v17.platform} · 分组:{_v7}] {_v9.summary()}')
        if _v10 and len(_v3) > 1:
            self.last_preflight = preflight_accounts(_v10)
        elif not _v10:
            self.last_preflight = preflight_accounts([])
        if not _v6 and (not _v2):
            if _v1:
                self.log_label.setText('预检预警：' + '；'.join(_v1[:2]))
            return True
        _v21: list[str] = []
        if _v6:
            _v13 = '、'.join(_v6)
            _v21.append(f'目标平台 [{_v13}] 尚未添加任何账号。')
            if any((_v14 in ('flow', 'gpt', 'vidu') for _v14 in _v6)):
                _v21.append('（若已在浏览器登录该网页：请在 chrome://extensions 点击「AFS 配套插件」右下角刷新按钮 ↻ 并确认插件已连接，即可自动发现入池）')
        if _v2:
            _v21.extend(_v2)
        return confirm_danger(self, '提交预检', '\n'.join(_v21) + f'\n\n涉及的目标平台缺少可用账号，{_v22} 个浏览器任务提交后将排队等待。仍要提交？', confirm_text='仍要提交')

    def _wait_plugin_auto_discover(self, platforms: list[str], timeout_sec: float=2.8) -> None:
        import time as _time
        from PySide6.QtWidgets import QApplication
        from flow_studio.ui.ui_widgets import qt_object_alive
        _v1 = getattr(self.ctx, 'extension_bridge', None)
        if _v1 is None or not getattr(_v1, 'enabled', False):
            return
        _v0 = QApplication.instance()
        if _v0 is None or _v0.platformName() == 'offscreen':
            return
        if not qt_object_alive(self) or not qt_object_alive(self.log_label):
            return
        self.log_label.setText('正在等待浏览器配套插件同步已登录标签…')
        _v2 = _time.monotonic() + timeout_sec
        try:
            while _time.monotonic() < _v2:
                _v0.processEvents()
                if not qt_object_alive(self):
                    return
                if all((self.ctx.pool.list(p) for p in platforms)):
                    return
                _time.sleep(0.12)
        finally:
            if qt_object_alive(self) and qt_object_alive(self.log_label):
                self.log_label.setText('')

    def sync_from_ledger(self) -> None:
        _v0 = getattr(self.ctx.engine, 'drain_staged_prompt_rows', None)
        if callable(_v0):
            _v10 = _v0()
            if _v10:
                _v11: list[pr.PromptRow] = []
                for _v1 in _v10:
                    _v6 = str(_v1.get('platform') or 'flow')
                    _v9 = dict(_v1.get('settings') or {})
                    _v8 = pr.PromptRow(batch_name=str(_v1.get('batch_name') or ''), platform=_v6, account_group=str(_v1.get('account_group') or '刷图组'), ref_images=list(_v1.get('ref_images') or []), end_image=str(_v1.get('end_image') or ''), prompt=str(_v1.get('prompt') or ''), qc_rules=str(_v1.get('qc_rules') or ''), state='草稿', source=str(_v1.get('source') or '大脑'), readonly=False)
                    self.apply_platform_defaults(_v8, _v6)
                    for _v2 in ('mode', 'model', 'duration', 'resolution', 'download_resolution', 'aspect', 'count', 'audio', 'naming_scheme'):
                        if _v9.get(_v2) not in (None, ''):
                            setattr(_v8, _v2, str(_v9[_v2]))
                    _v11.append(_v8)
                if _v11:
                    self.add_rows(_v11)
        _v14 = {_v13.id: _v13 for _v13 in self.ctx.ledger.all()}
        _v3 = {_v7.task_id for _v7 in self.rows if _v7.task_id}
        from datetime import date as _date
        from datetime import datetime as _dt
        _v4 = []
        for _v13 in _v14.values():
            if _v13.id in _v3 or _v13.id in self._dismissed_task_ids:
                continue
            if _v13.state in ('APPROVED', 'FAILED') and (not (_v13.finished_at and _dt.fromtimestamp(_v13.finished_at).date() == _date.today())):
                continue
            _v4.append(pr.PromptRow(batch_name=_v13.batch_name, platform=_v13.platform, mode=str(_v13.settings.get('mode', '')), model=str(_v13.settings.get('model', '')), duration=str(_v13.settings.get('duration', '')), resolution=str(_v13.settings.get('resolution', '')), aspect=str(_v13.settings.get('aspect', '')), count=str(_v13.settings.get('count', '')), audio=str(_v13.settings.get('audio', '')), download_resolution=str(_v13.settings.get('download_resolution', '')), naming_scheme=str(_v13.settings.get('naming_scheme', '')), ref_images=list(_v13.ref_images), end_image=getattr(_v13, 'end_image', ''), prompt=_v13.prompt, favorite=bool(_v13.favorite), qc_rules=_v13.qc_rules, state=pr.ledger_state_to_row(_v13.state), task_id=_v13.id, account_id=_v13.account_id, error=_v13.error, assigned_account_id=getattr(_v13, 'assigned_account_id', ''), account_group=getattr(_v13, 'account_group', ''), source='API', readonly=True))
        if _v4:
            self.rows.extend(_v4)
            self.rebuild()
            return
        for _v7 in self.rows:
            if not _v7.task_id or _v7.task_id not in _v14:
                continue
            _v13 = _v14[_v7.task_id]
            _v5 = pr.ledger_state_to_row(_v13.state)
            if (_v5, _v13.account_id, _v13.error, bool(_v13.favorite)) != (_v7.state, _v7.account_id, _v7.error, _v7.favorite):
                _v7.state, _v7.account_id, _v7.error = (_v5, _v13.account_id, _v13.error)
                _v7.favorite = bool(_v13.favorite)
                _v12 = self.ctx.engine.task_status(_v13.id) or {}
                _v7.controller = _v12.get('account_controller', 'auto')
                self._paint_row(_v7)

    def refresh_assign_options(self) -> None:
        _v5 = getattr(self, 'bulk_assign', None)
        if _v5 is None:
            return
        _v8 = _v5.value()
        _v16 = [('不改', None), ('自动轮换', '')]
        _v17 = getattr(self.ctx, 'pool', None)
        if _v17 is not None:
            for _v2 in _v17.list():
                _v15 = '登录态' if _v2.logged_in else '未登录'
                _v9 = getattr(_v2, 'display_key', '') or f'{_v2.platform}/{_v2.label or _v2.id}'
                _v16.append((f'{_v9}（{_v15}）', f'{_v2.platform}/{_v2.id}'))
        if [_v19 for _v0, _v19 in _v16] == _v5._values:
            return
        _v5.blockSignals(True)
        _v5.combo.clear()
        _v5._labels = [str(_v13) for _v13, _v1 in _v16]
        _v5._values = [_v19 for _v0, _v19 in _v16]
        for _v13, _v21 in _v16:
            _v5.combo.addItem(f'浏览器：{_v13}', _v21)
        _v5.set_value(_v8)
        _v5.blockSignals(False)
        _v18 = _v17.list_groups() if _v17 is not None and hasattr(_v17, 'list_groups') else ['生词组', '刷图组', '未分组']
        _v3 = getattr(self, 'bulk_group', None)
        if _v3 is not None:
            _v6 = _v3.value()
            _v4 = [('不改', None), ('不限', '')] + [(_v10, _v10) for _v10 in _v18]
            if [_v19 for _v0, _v19 in _v4] != _v3._values:
                _v3.blockSignals(True)
                _v3.combo.clear()
                _v3._labels = [str(_v14) for _v14, _v1 in _v4]
                _v3._values = [_v19 for _v0, _v19 in _v4]
                for _v14, _v20 in _v4:
                    _v3.combo.addItem(f'分组：{_v14}', _v20)
                _v3.set_value(_v6)
                _v3.blockSignals(False)
        _v11 = getattr(self, 'group_filter', None)
        if _v11 is not None:
            _v7 = _v11.currentData()
            _v12 = [('全部分组', ''), ('不限分组', '__ungrouped__')] + [(_v10, _v10) for _v10 in _v18]
            if [_v19 for _v0, _v19 in _v12] != _v11._values:
                _v11.blockSignals(True)
                _v11.combo.clear()
                _v11._labels = [str(_v14) for _v14, _v1 in _v12]
                _v11._values = [_v19 for _v0, _v19 in _v12]
                for _v14, _v20 in _v12:
                    _v11.combo.addItem(f'分组：{_v14}', _v20)
                _v11.set_value(_v7)
                _v11.blockSignals(False)

    def rebuild(self) -> None:
        self.refresh_assign_options()
        '结构变化时重建（筛选/分组折叠/增删行）；状态更新走 _paint_row。'
        self._building = True
        self.table.clearSpans()
        for _v10 in range(self.table.rowCount()):
            self.table.removeCellWidget(_v10, COL['操作'])
        _v15 = pr.filter_rows(self.rows, self.state_filter.currentData() or '', self.keyword_edit.text(), favorites_only=bool(getattr(self, 'favorites_only', None) and self.favorites_only.isChecked()), account_group=str(self.group_filter.currentData() if hasattr(self, 'group_filter') else ''))
        _v4: dict[str, list[pr.PromptRow]] = {}
        for _v10 in _v15:
            _v4.setdefault(_v10.batch_name, []).append(_v10)
        _v12 = sum((len(v) for v in _v4.values())) + len(_v4)
        self.table.setRowCount(_v12)
        self._row_index = {}
        _v13 = 0
        _v11 = 0
        for _v0, _v8 in _v4.items():
            _v2 = _v0 in self._collapsed
            _v5 = QTableWidgetItem(f"{('▶' if _v2 else '▼')} 批次 {_v0}（{len(_v8)} 行）")
            _v5.setData(Qt.ItemDataRole.UserRole, f'group:{_v0}')
            _v5.setFlags(Qt.ItemFlag.ItemIsEnabled)
            _v3 = _v5.font()
            _v3.setBold(True)
            _v5.setFont(_v3)
            self.table.setItem(_v13, 0, _v5)
            self.table.setSpan(_v13, 0, 1, len(COLUMNS))
            self.table.setRowHeight(_v13, round(24 * self.zoom * getattr(self, '_font_points', 10) / 10))
            _v13 += 1
            if _v2:
                _v11 += len(_v8)
                continue
            for _v10 in _v8:
                _v11 += 1
                self._row_index[_v10.row_id] = _v13
                self._fill_row(_v13, _v11, _v10)
                self.table.setRowHeight(_v13, self.row_height())
                _v13 += 1
        self.table.setRowCount(_v13)
        self.count_label.setText(f'显示 {len(_v15)} / 共 {len(self.rows)} 行')
        if hasattr(self, 'empty_state'):
            self.empty_state.setVisible(not self.rows)
            self.table.setVisible(bool(self.rows))
        _v7 = self.keyword_edit.text().strip().lower()
        if _v7:
            _v9 = themes.palette(self._theme_id)
            for _v14 in range(self.table.rowCount()):
                for _v1 in (COL['批次'], COL['模型'], COL['Prompt']):
                    _v6 = self.table.item(_v14, _v1)
                    if _v6 is not None and _v7 in _v6.text().lower():
                        _v6.setBackground(QColor(_v9['highlight_bg']))
                        _v6.setForeground(QColor(_v9['highlight_text']))
        self._building = False
        self.refresh_prompt_health_bar()

    def _fill_row(self, tr: int, seq: int, r: pr.PromptRow) -> None:

        def item(text: str, editable: bool=True) -> QTableWidgetItem:
            _v1 = QTableWidgetItem(text)
            _v0 = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
            if editable and (not r.readonly):
                _v0 |= Qt.ItemFlag.ItemIsEditable
            _v1.setFlags(_v0)
            return _v1
        _v6 = item(str(seq), editable=False)
        _v6.setData(Qt.ItemDataRole.UserRole, r.row_id)
        self.table.setItem(tr, COL['序号'], _v6)
        self.table.setItem(tr, COL['状态'], item('', editable=False))
        _v2 = item('', editable=False)
        _v2.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table.setItem(tr, COL['收藏'], _v2)
        self.table.setItem(tr, COL['批次'], item(r.batch_name))
        self.table.setItem(tr, COL['平台'], item(r.platform))
        self.table.setItem(tr, COL['分组'], item(r.account_group or '不限'))
        for _v0, _v3 in FIELD_COLS.items():
            self.table.setItem(tr, COL[_v0], item(str(getattr(r, _v3) or '—')))
        _v5 = item('', editable=False)
        self.table.setItem(tr, COL['参考图'], _v5)
        _v1 = item('', editable=False)
        self.table.setItem(tr, COL['尾帧图'], _v1)
        _v4 = item(pr.prompt_summary(r.prompt), editable=False)
        _v4.setToolTip('双击编辑完整 Prompt')
        self.table.setItem(tr, COL['Prompt'], _v4)
        self.table.setItem(tr, COL['QC 规则'], item(r.qc_rules))
        self.table.setCellWidget(tr, COL['操作'], self._ops_widget(r))
        from flow_studio.ui.ui_widgets import align_cell
        for _v0 in range(len(COLUMNS)):
            align_cell(self.table, tr, _v0)
        self._paint_row(r, tr)

    def _thumb_icon(self, path: str) -> QIcon | None:
        try:
            _v5 = Path(path).stat()
            _v2 = (path, _v5.st_mtime_ns, _v5.st_size)
        except OSError:
            return None
        _v0 = self._thumb_cache.get(_v2)
        if _v0 is not None:
            return _v0
        from PySide6.QtGui import QImageReader
        _v3 = QImageReader(path)
        _v4 = _v3.size()
        if _v4.isValid() and (_v4.width() > 72 or _v4.height() > 72):
            _v3.setScaledSize(_v4.scaled(QSize(72, 72), Qt.AspectRatioMode.KeepAspectRatio))
        _v1 = _v3.read()
        if _v1.isNull():
            return None
        _v0 = QIcon(QPixmap.fromImage(_v1).scaled(36, 36, Qt.AspectRatioMode.KeepAspectRatio))
        if len(self._thumb_cache) >= 256:
            self._thumb_cache.clear()
        self._thumb_cache[_v2] = _v0
        return _v0

    def _paint_row(self, r: pr.PromptRow, tr: int | None=None) -> None:
        if tr is None:
            tr = self._row_index.get(r.row_id)
            if tr is None:
                return
        _v22 = self.table.item(tr, COL['状态'])
        if _v22:
            _v23 = r.state
            _v5 = getattr(r, 'controller', '')
            if _v5 == 'human':
                _v23 += ' [人工接管]'
            elif _v5 == 'mcp':
                _v23 += ' [MCP]'
            _v17 = getattr(self.ctx, 'pool', None)
            _v24: list[str] = []
            _v6 = ''
            if r.state == '排队' and r.task_id and hasattr(self.ctx, 'ledger'):
                _v14 = self.ctx.ledger.get(r.task_id)
                _v8 = getattr(self.ctx.engine, '_cooldown_due', None)
                if _v14 is not None and _v14.state == 'PENDING' and callable(_v8):
                    import time as _t_now
                    from flow_studio.core.account_pool import format_cooldown_remaining
                    _v15 = _t_now.time()
                    _v9 = float(_v8(_v14) or 0.0)
                    if _v9 > _v15:
                        _v20 = format_cooldown_remaining(_v9 - _v15)
                        _v6 = f'({_v20})'
                        _v24.append(f'等待冷却剩余：{_v20}（可点「立即开始（忽略冷却）」直接执行）')
            if _v6:
                _v23 += f' {_v6}'
            if r.state == '运行' and r.account_id:
                _v0 = _v17.get(r.platform, r.account_id) if _v17 is not None else None
                _v21 = getattr(_v0, 'display_title', '') if _v0 is not None else r.account_id.replace('account_', '')
                _v23 += ' @' + (_v21[:24] + '…' if len(_v21) > 24 else _v21)
                if _v0 is not None:
                    _v24.append(f'执行浏览器：{_v0.display_key}')
            elif getattr(r, 'assigned_account_id', ''):
                _v1 = _v17.get(r.platform, r.assigned_account_id) if _v17 is not None else None
                _v2 = _v1.label or _v1.id if _v1 is not None else r.assigned_account_id
                _v23 += ' →' + (_v2[:22] + '…' if len(_v2) > 22 else _v2)
                _v12 = _v1.display_key if _v1 is not None else f'{r.platform}/{r.assigned_account_id}'
                _v24.append(f'已指定浏览器：{_v12}')
            if r.state == '失败' and r.error:
                _v23 += f'：{r.error[:24]}'
            if r.error:
                _v24.append(r.error)
            _v22.setText(_v23)
            _v7 = themes.palette(self._theme_id)['dark']
            _v22.setForeground(QColor(STATE_COLORS[_v7].get(r.state, themes.palette(self._theme_id)['text'])))
            _v22.setToolTip('\n'.join(_v24))
        _v11 = self.table.item(tr, COL['收藏'])
        if _v11:
            _v11.setText('★' if r.favorite else '☆')
            _v11.setForeground(QColor('#f2a900' if r.favorite else '#9e9e9e'))
            _v11.setToolTip('已收藏：优先下载，可只下载收藏' if r.favorite else '单击标记收藏（Flow 标记收藏后下载）')
        _v18 = self.table.item(tr, COL['Prompt'])
        if _v18:
            _v18.setText(pr.prompt_summary(r.prompt))
        if not self._building:
            self.refresh_prompt_health_bar()
        _v19 = self.table.item(tr, COL['参考图'])
        if _v19:
            if r.ref_images:
                _v19.setText(Path(r.ref_images[0]).name + (f' +{len(r.ref_images) - 1}' if len(r.ref_images) > 1 else ''))
                _v13 = self._thumb_icon(r.ref_images[0])
                if _v13 is not None:
                    _v19.setIcon(_v13)
                _v19.setToolTip('\n'.join(r.ref_images) + '\n双击更换参考图')
            else:
                _v19.setText('（无）')
                _v19.setToolTip('双击选择参考图')
        _v10 = self.table.item(tr, COL['尾帧图'])
        if _v10:
            if r.end_image:
                _v10.setText(Path(r.end_image).name)
                _v13 = self._thumb_icon(r.end_image)
                if _v13 is not None:
                    _v10.setIcon(_v13)
                _v10.setToolTip(r.end_image + '\n首尾帧模式尾帧；双击更换，右键清除')
            else:
                _v10.setText('（无）')
                _v10.setToolTip('双击选择尾帧图（首尾帧模式）')
        _v16 = self.table.cellWidget(tr, COL['操作'])
        if _v16 is not None:
            from PySide6.QtWidgets import QToolButton
            _v4 = not self._is_row_running(r)
            for _v3 in _v16.findChildren(QToolButton):
                if _v3.property('op_role') == 'delete':
                    _v3.setEnabled(_v4)

    def _ops_widget(self, r: pr.PromptRow) -> QWidget:
        _v3 = QWidget()
        _v5 = QHBoxLayout(_v3)
        _v5.setContentsMargins(2, 0, 2, 0)
        _v5.setSpacing(1)
        _v1 = not self._is_row_running(r)
        for _v6, _v4, _v8, _v2, _v7 in [('copy', 'fa5s.copy', '复制为新草稿行', True, lambda: self._duplicate_one(r)), ('up', 'fa5s.arrow-up', '上移', True, lambda: self.move_row(r, -1)), ('down', 'fa5s.arrow-down', '下移', True, lambda: self.move_row(r, 1)), ('delete', 'fa5s.trash', '删除此行（Ctrl+Z 可撤销）', _v1, lambda: self._delete_one(r))]:
            _v0 = QToolButton()
            _v0.setFixedSize(30, 26)
            _v0.setProperty('icon_name', _v4)
            _v0.setProperty('op_role', _v6)
            _v0.setIcon(qta.icon(_v4, color=themes.palette(self._theme_id)['text']))
            _v0.setToolTip(_v8)
            _v0.setEnabled(_v2)
            _v0.clicked.connect(lambda _checked=False, _slot=_v7: _slot())
            _v5.addWidget(_v0)
        return _v3

    def _duplicate_one(self, r: pr.PromptRow) -> None:
        import copy
        _v0 = copy.deepcopy(r)
        _v0.row_id = pr.PromptRow().row_id
        _v0.readonly = False
        _v0.source = '手动'
        _v0.state, _v0.task_id, _v0.account_id, _v0.error = ('草稿', '', '', '')
        self.rows.insert(self.rows.index(r) + 1, _v0)
        self.rebuild()
        self.rows_changed.emit()

    def _delete_one(self, r: pr.PromptRow) -> None:
        self.delete_rows([r], confirm_threshold=999999)

    def _on_double_click(self, tr: int, col: int) -> None:
        _v6 = self.table.item(tr, COL['序号'])
        _v1 = _v6.data(Qt.ItemDataRole.UserRole) if _v6 else None
        if isinstance(_v1, str) and _v1.startswith('group:'):
            _v0 = _v1[6:]
            self._collapsed.symmetric_difference_update({_v0})
            self.rebuild()
            return
        _v5 = self._row_at(tr)
        if _v5 is None:
            return
        if col == COL['Prompt']:
            self.edit_prompt(_v5)
        elif col == COL['参考图'] and (not _v5.readonly):
            _v4, _ = QFileDialog.getOpenFileNames(self, '选择参考图', '', '图片 (*.png *.jpg *.jpeg *.webp);;全部文件 (*)')
            if _v4:
                _v5.ref_images = _v4
                self._paint_row(_v5)
                self.rows_changed.emit()
        elif col == COL['尾帧图'] and (not _v5.readonly):
            _v2 = self._meta_for(_v5.platform)
            if _v2 is not None and (not _v2.capabilities.supports_end_image):
                QMessageBox.information(self, '尾帧图', f'平台 {_v5.platform} 不支持首尾帧模式（仅 Flow/Vidu 视频任务可设尾帧）')
                return
            _v3, _ = QFileDialog.getOpenFileName(self, '选择尾帧图', '', '图片 (*.png *.jpg *.jpeg *.webp);;全部文件 (*)')
            if _v3:
                _v5.end_image = _v3
                self._paint_row(_v5)
                self.rows_changed.emit()

    def edit_prompt(self, row: pr.PromptRow) -> bool:
        _v3 = None
        if row.readonly and row.task_id:
            _v3 = self.ctx.ledger.get(row.task_id)
            if _v3 is not None and _v3.state not in ('PENDING', 'FAILED'):
                _v3 = None
        _v1 = not row.readonly or _v3 is not None
        _v0 = PromptEditDialog(row.prompt, self, readonly=not _v1)
        if _v0.exec() != QDialog.DialogCode.Accepted or not _v1:
            return False
        _v4 = _v0.prompt()
        if _v3 is None:
            row.prompt = _v4
            self._paint_row(row)
            self.rows_changed.emit()
            return True
        if _v4 == row.prompt:
            return False
        try:
            self.ctx.engine.edit_task(row.task_id, {'prompt': _v4}, actor='human')
        except Exception as _v2:
            QMessageBox.warning(self, '保存 Prompt', f'写回台账失败：{_v2}')
            return False
        row.prompt = _v4
        self._paint_row(row)
        self.rows_changed.emit()
        _v5 = 'Prompt 已更新并写回任务台账'
        if _v3.submitted:
            _v5 += '（该任务此前已提交过，重试只会补下载旧结果；想按新 Prompt 重新出图请右键「强制重新生成」）'
        self.log_label.setText(_v5)
        return True

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._building:
            return
        _v3 = self._row_at(item.row())
        if _v3 is None or _v3.readonly:
            return
        _v0 = item.column()
        _v4 = item.text().strip()
        if _v0 == COL['批次']:
            _v3.batch_name = _v4 or 'batch'
            self.rebuild()
        elif _v0 == COL['平台']:
            if _v4 != _v3.platform:
                _v3.platform = _v4
                self.apply_platform_defaults(_v3, force=True)
            self.rebuild()
        elif _v0 == COL['分组']:
            _v3.account_group = '' if _v4 in ('', '不限', '全部') else _v4
            self.rebuild()
        elif _v0 in (COL[c] for c in FIELD_COLS):
            _v1 = FIELD_COLS[COLUMNS[_v0]]
            setattr(_v3, _v1, '' if _v4 == '—' else _v4)
            if _v1 in ('mode', 'model'):
                _v2 = self.apply_mode_linkage(_v3)
                if _v2:
                    self.log_label.setText(_v2)
                self.rebuild()
        elif _v0 == COL['QC 规则']:
            _v3.qc_rules = _v4
        else:
            return
        self.rows_changed.emit()

    def _template_store(self):
        from flow_studio.ui.ui_prompt_templates import open_template_store
        if getattr(self, '_tpl_store', None) is None:
            self._tpl_store = open_template_store(self.ctx)
        return self._tpl_store

    def _editable_selected(self) -> list[pr.PromptRow]:
        return [_v0 for _v0 in self.selected_rows() if not _v0.readonly]

    def apply_template_to_selected(self, template, values=None, mode: str='replace') -> int:
        from flow_studio.common import prompt_templates as pt
        _v1 = self._editable_selected()
        if not _v1 or template is None:
            return 0
        self.push_undo()
        for _v0 in _v1:
            _v0.prompt = pt.apply_template(_v0.prompt, template, values or {}, mode)
            self._paint_row(_v0)
        self.rows_changed.emit()
        self.log_label.setText(f'已套用模板「{template.name}」到 {len(_v1)} 行（Ctrl+Z 撤销）')
        return len(_v1)

    def append_camera_to_selected(self, preset) -> int:
        from flow_studio.common import prompt_templates as pt
        _v5 = self._editable_selected()
        if not _v5 or preset is None:
            return 0
        _v1 = []
        for _v3 in _v5:
            _v2, _v0 = pt.append_camera(_v3.prompt, preset)
            if _v0:
                _v1.append((_v3, _v2))
        if not _v1:
            self.log_label.setText(f'选中行已含运镜「{preset.name}」，未重复追加')
            return 0
        self.push_undo()
        for _v3, _v2 in _v1:
            _v3.prompt = _v2
            self._paint_row(_v3)
        self.rows_changed.emit()
        _v4 = len(_v5) - len(_v1)
        self.log_label.setText(f'已追加运镜「{preset.name}」到 {len(_v1)} 行' + (f'，{_v4} 行已含跳过' if _v4 else ''))
        return len(_v1)

    def apply_template_dialog(self) -> int:
        _v1 = self._editable_selected()
        if not _v1:
            QMessageBox.information(self, '套用模板', '先选中要套用的行')
            return 0
        from flow_studio.ui.ui_prompt_templates import TemplateApplyDialog
        _v0 = TemplateApplyDialog(self._template_store(), len(_v1), self, sample_prompt=_v1[0].prompt)
        if _v0.exec() != QDialog.DialogCode.Accepted:
            return 0
        return self.apply_template_to_selected(_v0.template(), _v0.values(), _v0.mode())

    def apply_camera_dialog(self) -> int:
        _v1 = self._editable_selected()
        if not _v1:
            QMessageBox.information(self, '运镜预设', '先选中要追加的行')
            return 0
        from flow_studio.ui.ui_prompt_templates import CameraPresetDialog
        _v0 = CameraPresetDialog(self._template_store(), len(_v1), self)
        if _v0.exec() != QDialog.DialogCode.Accepted:
            return 0
        return self.append_camera_to_selected(_v0.preset())

    def open_template_manager(self) -> None:
        from flow_studio.ui.ui_prompt_templates import TemplateManagerDialog
        _v0 = TemplateManagerDialog(self._template_store(), self)
        _v0.exec()
        self._tpl_store = None

    def _row_context_menu(self, pos) -> None:
        _v2 = self.table.rowAt(pos.y())
        _v1 = self._row_at(_v2) if _v2 >= 0 else None
        if _v1 is None:
            return
        if _v1 not in self.selected_rows():
            self.table.selectRow(_v2)
        _v0 = self._build_row_menu(_v1, pos)
        _v0.exec(self.table.viewport().mapToGlobal(pos))

    def assign_rows(self, rows, platform: str, account_id: str) -> tuple[int, int]:
        _v0 = _v4 = 0
        for _v3 in rows:
            if account_id and platform != _v3.platform:
                _v4 += 1
                continue
            _v2 = self.ctx.ledger.get(_v3.task_id) if _v3.task_id else None
            if _v3.readonly:
                if _v2 is not None and _v2.state in ('PENDING', 'FAILED'):
                    try:
                        self.ctx.engine.edit_task(_v3.task_id, {'assigned_account_id': account_id})
                        _v3.assigned_account_id = account_id
                        _v0 += 1
                    except Exception as _v1:
                        _v4 += 1
                        self.log_label.setText(f'台账指定浏览器更新失败：{_v1}')
                else:
                    _v4 += 1
                continue
            _v3.assigned_account_id = account_id
            _v0 += 1
            if _v2 is not None and _v2.state in ('PENDING', 'FAILED'):
                try:
                    self.ctx.engine.edit_task(_v3.task_id, {'assigned_account_id': account_id})
                except Exception as _v1:
                    self.log_label.setText(f'行已改指定，但台账同步失败：{_v1}')
        if _v0:
            self.ctx.engine.kick()
            self.rebuild()
            self.rows_changed.emit()
        _v5 = f'{platform}/{account_id}' if account_id else '自动轮换'
        self.log_label.setText(f'已分配 {_v0} 行到{_v5}' + (f'，{_v4} 行跳过（平台不符/只读）' if _v4 else ''))
        return (_v0, _v4)

    def _tick_cooldown_countdown(self) -> None:
        if self._building:
            return
        _v1 = False
        for _v3 in self.rows:
            if _v3.state == '排队' and _v3.task_id:
                _v1 = True
                self._paint_row(_v3)
        _v0 = self.log_label.text()
        if _v0 and ('冷却中（还差' in _v0 or '退避中（还差' in _v0):
            _v4 = self.ctx.engine.concurrency_snapshot()
            if _v4['queue']:
                _v5 = _v4['queue'][0]['wait_reason']
                _v2 = _v0.split('，队首等待：')[0]
                if '，队首等待：' in _v0:
                    self.log_label.setText(f'{_v2}，队首等待：{_v5}')
            elif not _v1:
                self.log_label.setText('')

    def start_rows(self, rows) -> list[str]:
        _v4 = [_v3 for _v3 in rows if _v3.readonly and _v3.task_id and (_v3.state == '失败')]
        _v5 = [_v3 for _v3 in rows if _v3.readonly and _v3.task_id and (_v3.state in ('排队', '运行'))]
        _v9 = [_v3 for _v3 in rows if not _v3.readonly]
        if not _v9 and (not _v4) and (not _v5):
            self.log_label.setText('没有可直接开始或重试的行')
            return []
        _v6: list[str] = []
        for _v7 in _v4:
            try:
                if self.ctx.engine.retry_task(_v7.task_id, actor='human'):
                    _v7.state = '排队'
                    _v7.error = ''
                    _v6.append(_v7.task_id)
            except Exception as _v1:
                self.log_label.setText(f'重试失败任务出错：{_v1}')
        _v2 = [_v3 for _v3 in _v9 if _v3.task_id and _v3.state in ('排队', '运行')] + _v5
        _v0 = [_v3 for _v3 in _v9 if _v3 not in _v2]
        _v10: list[str] = list(_v6)
        if _v0:
            _v10.extend(self.submit_rows(_v0))
        if _v2 or _v6:
            self.ctx.engine.kick()
        if _v6:
            self.rebuild()
        _v8 = self.ctx.engine.concurrency_snapshot()
        self.log_label.setText(f"直接开始：新提交 {len(_v10)} 行、已排队唤醒 {len(_v2)} 行；并发 {_v8['inflight']}/{_v8['global_cap']}，排队 {len(_v8['queue'])}" + (f"，队首等待：{_v8['queue'][0]['wait_reason']}" if _v8['queue'] else ''))
        return _v10

    def start_rows_ignore_cooldown(self, rows=None) -> list[str]:
        _v0 = list(rows) if rows is not None else self.selected_rows()
        if not _v0:
            _v0 = [_v5 for _v5 in self.rows if _v5.state == '排队' and _v5.task_id]
            if not _v0:
                _v0 = [_v5 for _v5 in self.rows if not _v5.readonly and _v5.state == '草稿']
        if not _v0:
            self.log_label.setText('当前没有排队等待冷却或可提交的任务行')
            return []
        _v3 = [_v5 for _v5 in _v0 if not _v5.readonly and (not _v5.task_id) and (_v5.state == '草稿')]
        _v7: list[str] = []
        if _v3:
            _v7.extend(self.submit_rows(_v3))
        _v8: list[str] = list(_v7)
        for _v5 in _v0:
            if _v5.task_id and _v5.task_id not in _v8 and (_v5.state in ('排队', '失败')):
                _v8.append(_v5.task_id)
        if not _v8:
            self.log_label.setText('所选行已在运行或已完成，无需忽略冷却重开')
            return []
        _v6 = self.ctx.engine.force_start_now(_v8, actor='human')
        self.sync_from_ledger()
        self.rebuild()
        _v1 = _v6.get('cleared_accounts') or []
        _v4 = _v6.get('kicked_tasks') or []
        _v2 = f"已解除 {len(_v1)} 个账号冷却（{', '.join(_v1)}）" if _v1 else '无需解除冷却'
        self.log_label.setText(f'⚡ 立即开始：{_v2}，已唤醒 {len(_v4)} 个任务立即执行')
        return list(_v4)

    def force_regenerate_rows(self, rows) -> list[str]:
        _v2: list[str] = []
        for _v1 in rows or []:
            if not _v1.task_id:
                continue
            try:
                if self.ctx.engine.force_regenerate_task(_v1.task_id, actor='human'):
                    _v1.state = '排队'
                    _v1.error = ''
                    _v2.append(_v1.task_id)
            except Exception as _v0:
                self.log_label.setText(f'强制重新生成失败：{_v0}')
        if _v2:
            self.ctx.engine.force_start_now(_v2, actor='human')
            self.sync_from_ledger()
            self.rebuild()
            self.log_label.setText(f'🔄 已重置并立即重新生成 {len(_v2)} 个任务（放弃补采旧结果）')
        return _v2

    def _build_row_menu(self, row: pr.PromptRow, pos=None) -> QMenu:
        _v18 = QMenu(self)
        _v2 = self.selected_rows()
        targets = _v2 if row in _v2 and len(_v2) > 1 else [row]
        multi = len(targets) > 1
        _v30 = f'（{len(targets)} 行）' if multi else ''
        _v29 = _v18.addAction(f"{('批量直接开始' if multi else '直接开始任务')}{_v30}", lambda: self.start_rows(targets))
        _v29.setToolTip('立即提交执行；超并发上限自动排队')
        _v11 = _v18.addAction(f"⚡ {('批量立即开始（忽略冷却）' if multi else '立即开始（忽略冷却）')}{_v30}", lambda: self.start_rows_ignore_cooldown(targets))
        _v11.setToolTip('无视账号冷却倒计时，清零目标浏览器冷却并立即执行')
        _v24 = [_v22 for _v22 in targets if _v22.task_id and _v22.state in ('失败', '排队')]
        if _v24 and any((self.ctx.ledger.get(_v22.task_id) is not None and self.ctx.ledger.get(_v22.task_id).submitted for _v22 in _v24)):
            _v25 = '🔄 批量强制重新生成' if len(_v24) > 1 else '🔄 强制重新生成（放弃补采原图）'
            _v23 = _v18.addAction(_v25, lambda _rs=list(_v24): self.force_regenerate_rows(_rs))
            _v23.setToolTip('当原页面关闭或前次提交未生效导致「补下载失败」时，放弃找旧图直接重新提交生图')
        _v3 = _v18.addMenu(f"{('批量分配到指定浏览器' if multi else '分配到指定浏览器')}{_v30}")
        _v4 = _v3.addAction('自动轮换（不指定）', lambda: self.assign_rows(targets, '', ''))
        _v4.setCheckable(True)
        _v4.setChecked(all((not _v22.assigned_account_id for _v22 in targets)))
        _v3.addSeparator()
        _v20 = getattr(self.ctx, 'pool', None)
        _v0 = _v20.list() if _v20 is not None else []
        _v19 = {_v22.platform for _v22 in targets}
        _v27 = 0
        for a in _v0:
            if a.platform not in _v19:
                continue
            _v27 += 1
            _v17 = '登录态' if a.logged_in else '未登录'
            _v7 = getattr(a, 'display_key', '') or f'{a.platform}/{a.label or a.id}'
            _v1 = _v3.addAction(f'{_v7}（{_v17}·{a.status}）', lambda _checked=False, p=a.platform, i=a.id: self.assign_rows(targets, p, i))
            _v1.setCheckable(True)
            _v1.setChecked(all((_v22.assigned_account_id == a.id and _v22.platform == a.platform for _v22 in targets)))
        if not _v27:
            _v9 = _v3.addAction('无可用浏览器（先到账号池添加并登录）')
            _v9.setEnabled(False)
        _v16 = _v18.addMenu(f"{('批量设定职责分组' if multi else '设定浏览器职责分组')}{_v30}")
        _v21 = _v20.list_groups() if _v20 is not None and hasattr(_v20, 'list_groups') else ['生词组', '刷图组', '未分组']
        _v14 = [('不限分组（全池自动轮换）', '')] + [(_v12, _v12) for _v12 in _v21]
        for _v15, grp_val in _v14:
            _v13 = _v16.addAction(_v15, lambda _checked=False, gv=grp_val: self.assign_rows_group(targets, gv))
            _v13.setCheckable(True)
            _v13.setChecked(all(((_v22.account_group or '') == grp_val for _v22 in targets)))
        _v16.addSeparator()
        _v16.addAction('自定义分组名称…', lambda: self._prompt_custom_row_group(targets))
        _v26 = [_v22.task_id for _v22 in self.selected_rows() or [row] if _v22.task_id and _v22.state == '待复核']
        if _v26:
            _v18.addSeparator()
            _v18.addAction(f'✅ 一键放行复核通过（{len(_v26)} 个）', lambda _ids=list(_v26): self._approve_review_rows(_ids))
            _v18.addAction(f'✖ 复核淘汰标记失败（{len(_v26)} 个）', lambda _ids=list(_v26): self._reject_review_rows(_ids))
        if row.task_id:
            _v28 = self.ctx.ledger.get(row.task_id)
            if _v28 is not None and getattr(_v28, 'generated_prompts', None):
                _v18.addAction(f'✨ 将拆出的 {len(_v28.generated_prompts)} 条提示词导入刷图组', lambda _ps=list(_v28.generated_prompts), _b=row.batch_name: self._import_generated_prompts_to_brush_group(_ps, _b))
        _v18.addSeparator()
        _v18.addAction('套用提示词模板…', self.apply_template_dialog)
        _v18.addAction('追加运镜预设…', self.apply_camera_dialog)
        _v18.addAction('模板库管理…', self.open_template_manager)
        if multi:
            _v18.addAction(f'🧪 送入 Prompt 实验室提炼共性骨架（{len(targets)} 行）…', lambda _rows=list(targets): self.open_prompt_lab_for_rows(_rows))
        else:
            _v18.addAction('🧪 送入 Prompt 实验室（体检/Diff/共性）…', lambda _r=row: self.open_prompt_lab_for_rows([_r]))
        _v18.addSeparator()
        if row.end_image and (not row.readonly):
            _v18.addAction('清除尾帧图', lambda: self._clear_end_image(row))
        _v31 = self._collect_row_local_images(row)
        if _v31:
            _v18.addAction(f'送入本地无损 2K 放大（{len(_v31)} 张）…', lambda _p=_v31: self._send_images_to_upscaler(_p))
            _v18.addAction(f'送入专业批量调色（{len(_v31)} 张）…', lambda _p=_v31: self._send_images_to_color_studio(_p))
        _v18.addAction(f"复制{('选中行' if multi else '行')}{_v30}", self.duplicate_selected if multi else lambda: self._duplicate_one(row))
        item = self.table.itemAt(pos) if pos is not None else None
        if item is not None:
            from flow_studio.ui.ui_widgets import copy_text
            _v18.addAction('复制单元格', lambda: copy_text(item.text()))
            tr = item.row()
            _v18.addAction('复制整行', lambda: copy_text('\t'.join((self.table.item(tr, c).text() if self.table.item(tr, c) else '' for c in range(self.table.columnCount())))))
        _v18.addSeparator()
        _v6 = f'删除选中行（{len(targets)} 行）' if multi else '删除此行（Del）'
        _v5 = _v18.addAction(_v6, lambda _rows=list(targets): self.delete_rows(_rows, confirm_threshold=10 if multi else 999999))
        if all((self._is_row_running(_v22) for _v22 in targets)):
            _v5.setEnabled(False)
            _v5.setToolTip('任务正在运行中，请先点击下方「取消任务」停止后再删除')
        _v10 = sum((1 for _v22 in self.rows if _v22.state == '失败'))
        _v8 = sum((1 for _v22 in self.rows if _v22.state == '完成'))
        if _v10 > 0:
            _v18.addAction(f'清理全部失败行（{_v10} 行）', self.clear_failed_rows)
        if _v8 > 0:
            _v18.addAction(f'清理全部已完成行（{_v8} 行）', self.clear_completed_rows)
        return _v18

    def _clear_end_image(self, row: pr.PromptRow) -> None:
        row.end_image = ''
        self._paint_row(row)
        self.rows_changed.emit()

    def assign_rows_group(self, rows, group_name: str) -> int:
        _v2 = str(group_name or '').strip()
        _v0 = 0
        for _v3 in rows:
            if not _v3.readonly:
                _v3.account_group = _v2
                _v0 += 1
            if _v3.task_id:
                _v4 = self.ctx.ledger.get(_v3.task_id)
                if _v4 is not None and _v4.state == 'PENDING':
                    try:
                        self.ctx.engine.edit_task(_v3.task_id, {'account_group': _v2})
                        if _v3.readonly:
                            _v3.account_group = _v2
                            _v0 += 1
                    except Exception as _v1:
                        self.log_label.setText(f'分组同步台账失败：{_v1}')
        if _v0:
            self.ctx.engine.kick()
            self.rebuild()
            self.rows_changed.emit()
            self.log_label.setText(f"已将 {_v0} 行设定为分组「{_v2 or '不限'}」")
        return _v0

    def _prompt_custom_row_group(self, rows) -> None:
        from PySide6.QtWidgets import QInputDialog
        _v1, _v0 = QInputDialog.getText(self, '自定义浏览器职责分组', '输入目标账号池分组名称（如：生词组 / 刷图组A）：')
        if _v0:
            self.assign_rows_group(rows, _v1.strip())

    def _approve_review_rows(self, task_ids: list[str]) -> None:
        _v0 = self.ctx.engine.approve_manual_review(task_ids, actor='human')
        self.sync_from_ledger()
        self.log_label.setText(f'已一键放行 {len(_v0)} 个待复核任务入库')

    def _reject_review_rows(self, task_ids: list[str]) -> None:
        _v0 = self.ctx.engine.reject_manual_review(task_ids, actor='human')
        self.sync_from_ledger()
        self.log_label.setText(f'已淘汰 {len(_v0)} 个待复核任务')

    def _import_generated_prompts_to_brush_group(self, prompts: list[str], base_batch: str) -> None:
        _v0 = [pr.PromptRow(batch_name=f'{base_batch}_刷图', platform='flow', account_group='刷图组', prompt=_v1, source='生词裂变') for _v1 in prompts if str(_v1).strip()]
        if _v0:
            self.add_rows(_v0)
            self.log_label.setText(f'已将生词组拆出的 {len(_v0)} 条提示词导入「刷图组」待提交队列')

    def _collect_row_local_images(self, row: pr.PromptRow) -> list[str]:
        from flow_studio.core.local_upscaler import SUPPORTED_IMAGE_EXTS
        _v9 = self.selected_rows()
        _v7 = _v9 if row in _v9 and len(_v9) > 1 else [row]
        _v2 = getattr(self.ctx, 'ledger', None)
        _v1: list[str] = []
        _v8: set[str] = set()
        for _v5 in _v7:
            _v0: list[str] = []
            if getattr(_v5, 'task_id', '') and _v2 is not None:
                _v10 = _v2.get(_v5.task_id)
                if _v10 is not None:
                    _v0.extend(_v10.approved_paths or _v10.split_paths or _v10.raw_paths or ([_v10.raw_path] if _v10.raw_path else []))
            if not _v0 and getattr(_v5, 'ref_images', None):
                _v0.extend(_v5.ref_images)
            for _v6 in _v0:
                if not _v6:
                    continue
                _v4 = Path(str(_v6)).expanduser()
                if _v4.is_file() and _v4.suffix.lower() in SUPPORTED_IMAGE_EXTS:
                    _v3 = str(_v4.resolve())
                    if _v3 not in _v8:
                        _v8.add(_v3)
                        _v1.append(_v3)
        return _v1

    def _send_images_to_upscaler(self, paths: list[str]) -> None:
        _v1 = self.window()
        _v0 = getattr(_v1, 'open_local_upscaler_window', None)
        if callable(_v0):
            _v0(paths)
            self.log_label.setText(f'已送入本地无损 2K 放大队列 {len(paths)} 张')
            return
        from flow_studio.ui.ui_local_upscaler import LocalUpscalerWindow
        _v2 = getattr(self, '_standalone_upscaler', None)
        if _v2 is None:
            _v2 = LocalUpscalerWindow(self.ctx, parent=None)
            self._standalone_upscaler = _v2
        _v2.add_files(paths)
        _v2.show()
        _v2.raise_()
        _v2.activateWindow()

    def _send_images_to_color_studio(self, paths: list[str]) -> None:
        _v1 = self.window()
        _v0 = getattr(_v1, 'open_color_studio_window', None)
        if callable(_v0):
            _v0(paths)
            self.log_label.setText(f'已送入专业批量调色工作台 {len(paths)} 张')
            return
        from flow_studio.ui.color_studio_dialog import ColorStudioWindow
        _v2 = getattr(self, '_standalone_color_studio', None)
        if _v2 is None:
            _v2 = ColorStudioWindow(self.ctx, parent=None)
            self._standalone_color_studio = _v2
        _v2.add_files(paths)
        _v2.show()
        _v2.raise_()
        _v2.activateWindow()

    def _active_prompt_row(self) -> tuple[pr.PromptRow | None, str]:
        _v5 = self.selected_rows()
        if _v5:
            _v1 = _v5[0]
            try:
                _v2 = self.rows.index(_v1) + 1
            except ValueError:
                _v2 = 1
            _v3 = f'行#{_v2} (已选{len(_v5)}行)' if len(_v5) > 1 else f'行#{_v2}'
            return (_v1, _v3)
        _v0 = self.table.currentRow()
        if _v0 >= 0:
            _v4 = self._row_at(_v0)
            if _v4 is not None:
                try:
                    _v2 = self.rows.index(_v4) + 1
                except ValueError:
                    _v2 = 1
                return (_v4, f'行#{_v2}')
        if self.rows:
            return (self.rows[0], '行#1')
        return (None, '')

    def refresh_prompt_health_bar(self) -> dict:
        _v0 = getattr(self, 'prompt_health_bar', None)
        if _v0 is None:
            return {}
        _v4, _v1 = self._active_prompt_row()
        _v2 = str(self.ctx.config.get('prompt_lab.context_preset', 'nano_banana_128k') if hasattr(self.ctx, 'config') else 'nano_banana_128k')
        if _v4 is None:
            _v3 = _v0.update_prompt('', row_prefix='', context_preset=_v2)
            _v0.clean_btn.setEnabled(False)
            return _v3
        _v3 = _v0.update_prompt(_v4.prompt, row_prefix=_v1, context_preset=_v2)
        if _v4.readonly:
            _v0.clean_btn.setEnabled(False)
        return _v3

    def _apply_cleaned_to_active_row(self, cleaned: str) -> None:
        _v1, _v0 = self._active_prompt_row()
        if _v1 is None or _v1.readonly:
            return
        if _v1.prompt == cleaned:
            return
        self.push_undo()
        _v1.prompt = cleaned
        self._paint_row(_v1)
        self.rows_changed.emit()
        self.log_label.setText('已清理当前行 Prompt 多余换行与异常符号（Ctrl+Z 可撤销）')

    def open_prompt_lab_window_direct(self, prompt_text: str | None=None, corpus_prompts: list[str] | None=None):
        _v1 = self.window()
        _v0 = getattr(_v1, 'open_prompt_lab_window', None)
        if callable(_v0):
            return _v0(prompt_text=prompt_text, corpus_prompts=corpus_prompts)
        from flow_studio.ui.prompt_lab_dialog import PromptLabWindow
        _v2 = getattr(self, '_standalone_prompt_lab', None)
        if _v2 is None:
            _v2 = PromptLabWindow(self.ctx, parent=None, on_apply_prompt=self.apply_prompt_from_lab)
            self._standalone_prompt_lab = _v2
        if prompt_text is not None:
            _v2.set_editor_prompt(prompt_text)
        if corpus_prompts:
            _v2.load_prompts_for_commonality(corpus_prompts)
        _v2.show()
        _v2.raise_()
        _v2.activateWindow()
        return _v2

    def open_prompt_lab_for_rows(self, rows: list[pr.PromptRow]):
        _v3 = [_v2 for _v2 in rows or [] if _v2 is not None]
        if len(_v3) >= 2:
            _v1 = [_v2.prompt for _v2 in _v3 if _v2.prompt.strip()]
            _v0 = _v3[0].prompt
            _v4 = self.open_prompt_lab_window_direct(prompt_text=_v0, corpus_prompts=_v1)
            self.log_label.setText(f'已将 {len(_v1)} 条选中 Prompt 送入实验室共性提炼样本池')
            return _v4
        _v0 = _v3[0].prompt if _v3 else ''
        return self.open_prompt_lab_window_direct(prompt_text=_v0)

    def open_prompt_lab_for_selection(self):
        _v2 = self.selected_rows()
        if _v2:
            return self.open_prompt_lab_for_rows(_v2)
        _v1, _v0 = self._active_prompt_row()
        return self.open_prompt_lab_for_rows([_v1] if _v1 is not None else [])

    def apply_prompt_from_lab(self, prompt_text: str, as_new_row: bool=False) -> bool:
        _v5 = str(prompt_text or '').strip()
        if not _v5:
            return False
        if not as_new_row:
            _v2 = self._editable_selected()
            _v4 = _v2[0] if _v2 else None
            if _v4 is None:
                _v1, _v0 = self._active_prompt_row()
                if _v1 is not None and (not _v1.readonly):
                    _v4 = _v1
            if _v4 is not None:
                self.push_undo()
                _v4.prompt = _v5
                self._paint_row(_v4)
                self.rows_changed.emit()
                self.log_label.setText('已从 Prompt 实验室回写当前任务行（Ctrl+Z 可撤销）')
                return True
        _v3 = pr.PromptRow(batch_name=self._default_batch(), prompt=_v5)
        self.add_rows([_v3])
        self.log_label.setText('已从 Prompt 实验室新建 1 条任务行')
        return True

    def set_column_hidden(self, col: int, hidden: bool) -> bool:
        if hidden:
            _v3 = [_v0 for _v0 in range(self.table.columnCount()) if not self.table.isColumnHidden(_v0)]
            if _v3 == [col]:
                return False
        self.table.setColumnHidden(col, bool(hidden))
        _v2 = [_v0 for _v0 in range(self.table.columnCount()) if self.table.isColumnHidden(_v0)]
        _v1 = getattr(getattr(self, 'ctx', None), 'config', None)
        if _v1 is not None:
            _v1.set('ui.prompt_hidden_columns', _v2)
        return True

    def _column_menu(self, pos) -> None:
        _v3 = QMenu(self)
        _v5 = [_v1 for _v1 in range(self.table.columnCount()) if not self.table.isColumnHidden(_v1)]
        for _v4 in COLUMNS:
            _v2 = COL[_v4]
            _v0 = QAction(_v4, _v3, checkable=True)
            _v0.setChecked(not self.table.isColumnHidden(_v2))
            if _v5 == [_v2]:
                _v0.setEnabled(False)
                _v0.setToolTip('至少保留一列可见')

            def _toggle(checked, c=_v2, act=_v0):
                if not self.set_column_hidden(c, not checked):
                    act.blockSignals(True)
                    act.setChecked(True)
                    act.blockSignals(False)
            _v0.toggled.connect(_toggle)
            _v3.addAction(_v0)
        _v3.exec(self.table.horizontalHeader().mapToGlobal(pos))

    def draft_json(self) -> str:
        return json.dumps({'version': 2, 'rows': [_v0.to_draft() for _v0 in self.rows if not _v0.readonly], 'batch_name': self.batch_edit.text(), 'dismissed_task_ids': sorted(self._dismissed_task_ids)[-2000:]}, ensure_ascii=False)

    def load_draft_json(self, text: str) -> None:
        try:
            _v1 = json.loads(text)
        except (json.JSONDecodeError, TypeError):
            return
        if _v1.get('version') == 2:
            self.rows = [pr.PromptRow.from_draft(_v0) for _v0 in _v1.get('rows', [])]
            self.batch_edit.setText(_v1.get('batch_name', ''))
            self._dismissed_task_ids = {str(_v3) for _v3 in _v1.get('dismissed_task_ids') or [] if str(_v3).strip()}
        elif _v1.get('prompts'):
            self.rows = [pr.PromptRow(prompt=_v2.strip()) for _v2 in _v1['prompts'].splitlines() if _v2.strip()]
            self.batch_edit.setText(_v1.get('batch_name', ''))
            self._dismissed_task_ids = set()
        self.rebuild()
