#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import logging
from pathlib import Path
import qtawesome as qta
from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import QAbstractItemView, QCheckBox, QFileDialog, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget
from flow_studio.common.app_meta import APP_SHORT_NAME, app_icon
from flow_studio.services.viral_pipeline import ViralPipelineOrchestrator
from flow_studio.ui.edge_hide import set_always_on_top
from flow_studio.ui.ui_widgets import LabeledComboBox, PersistentSplitter, WindowStateSaver, copy_text, restore_window_geometry, style_button
_log = logging.getLogger('flow_studio.ui_viral_pipeline')
ALWAYS_ON_TOP_KEY = 'general.viral_pipeline_always_on_top'
STAGE_LABELS = {'ingest': '1/7 视频采集与爆款基因提取', 'prefilter': '2/7 抽帧三级预过滤与人物截取', 'prompt_gen': '3/7 提示词生成（大脑直出 / 生词组浏览器）', 'image_gen': '4/7 刷图组浏览器并发刷图', 'upscale_2k': '5/7 本地 2K 锁色超分与肤质精修', 'batch_qa_heal': '6/7 整组联合质检·调色自愈·熔断', 'gate_deliver': '7/7 放行闸门·另存·Drive上传入账', 'completed': '✅ 全链路交付完成'}

class ViralPipelineWorker(QThread):
    finished_state = Signal(dict)
    failed_error = Signal(str)

    def __init__(self, orchestrator: ViralPipelineOrchestrator, action: str, payload: dict, parent=None) -> None:
        super().__init__(parent)
        self._init_ui(orchestrator, action, payload)

    def _init_ui(self, orchestrator, action: str, payload: dict) -> None:
        self._orch = orchestrator
        self._action = action
        self._payload = dict(payload or {})

    def run(self) -> None:
        try:
            if self._action == 'create_and_advance':
                _v0 = self._orch.create_pipeline(self._payload)
                _v2 = self._orch.advance(_v0['id'], max_steps=10, wait_tasks_timeout_sec=1.5)
            elif self._action == 'advance':
                _v2 = self._orch.advance(str(self._payload['pipeline_id']), max_steps=10, wait_tasks_timeout_sec=1.5)
            elif self._action == 'approve_gate':
                _v2 = self._orch.approve_gate(str(self._payload['pipeline_id']), task_ids=self._payload.get('task_ids'), actor='viral_workbench_ui')
            else:
                raise ValueError(f'未知流水线后台动作：{self._action}')
            self.finished_state.emit(_v2)
        except Exception as _v1:
            _log.warning('爆款流水线后台执行失败 (%s)：%s', self._action, _v1, exc_info=True)
            self.failed_error.emit(str(_v1))

class ViralPipelineWindow(QWidget):
    always_on_top_changed = Signal(bool)

    def __init__(self, ctx=None, parent=None, *, on_open_color_studio=None, on_upload_drive=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.on_open_color_studio = on_open_color_studio
        self.on_upload_drive = on_upload_drive
        self.always_on_top = False
        self._init_ui(ctx)

    def _cfg_get(self, key: str, default):
        if self.ctx is None:
            return default
        _v0 = self.ctx.config.get(key, default)
        return default if _v0 is None else _v0

    def _cfg_set(self, key: str, value) -> None:
        if self.ctx is not None:
            self.ctx.config.set(key, value)

    def _init_ui(self, ctx) -> None:
        self._worker: ViralPipelineWorker | None = None
        self._active_pipeline_id: str = ''
        self._orch = ViralPipelineOrchestrator(ctx) if ctx is not None else None
        self.setWindowTitle(f'{APP_SHORT_NAME} · FB 爆款参考视频全链路闭环工作台')
        _v0 = app_icon()
        if not _v0.isNull():
            self.setWindowIcon(_v0)
        self.resize(1220, 780)
        self.setMinimumSize(940, 600)
        _v2 = QVBoxLayout(self)
        _v2.setContentsMargins(8, 8, 8, 8)
        _v2.setSpacing(6)
        _v2.addLayout(self._build_header_bar())
        if ctx is not None:
            from flow_studio.ui.ui_brain_quota import BrainQuotaBar
            self.brain_quota_bar = BrainQuotaBar(ctx, parent=self)
            _v2.addWidget(self.brain_quota_bar)
        else:
            self.brain_quota_bar = None
        _v2.addWidget(self._build_config_box())
        if ctx is not None:
            _v3 = PersistentSplitter(ctx.config, 'viral_pipeline.splitter_sizes', [760, 420], orientation=Qt.Orientation.Horizontal)
            _v3.addWidget(self._build_left_status_pane())
            _v3.addWidget(self._build_right_copy_pane())
            _v3.finish()
        else:
            _v3 = QSplitter(Qt.Orientation.Horizontal)
            _v3.addWidget(self._build_left_status_pane())
            _v3.addWidget(self._build_right_copy_pane())
            _v3.setSizes([760, 420])
        _v2.addWidget(_v3, stretch=1)
        _v2.addLayout(self._build_bottom_action_bar())
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(3500)
        self._poll_timer.timeout.connect(self._auto_poll_active_pipeline)
        _v1 = bool(self._cfg_get(ALWAYS_ON_TOP_KEY, False))
        self.apply_always_on_top(_v1, persist=False)
        if ctx is not None:
            restore_window_geometry(self, ctx.config, 'viral_pipeline')
            self._window_saver = WindowStateSaver(self, ctx.config, 'viral_pipeline')
        self.refresh_drive_users()
        self.reload_pipeline_list()

    def _build_header_bar(self) -> QHBoxLayout:
        _v0 = QHBoxLayout()
        _v0.setSpacing(6)
        self.stage_banner = QLabel('全链路闭环：参考视频采集 → 预过滤人物帧 → 生词组反推拆行 → 刷图组并发 → 2K锁色超分 → 质检调色自愈/熔断 → 灯箱放行上传 Drive')
        self.stage_banner.setWordWrap(True)
        _v0.addWidget(self.stage_banner, stretch=1)
        self.auto_poll_check = QCheckBox('自动轮询推进')
        self.auto_poll_check.setToolTip('开启后每 3.5 秒自动检查生词组/刷图组异步浏览器任务完成状态并连续推进下一阶段')
        self.auto_poll_check.toggled.connect(self._on_toggle_auto_poll)
        _v0.addWidget(self.auto_poll_check)
        self.refresh_btn = style_button(QPushButton('↻ 刷新列表'))
        self.refresh_btn.setToolTip('刷新持久化爆款流水线记录与最新台账分镜状态')
        self.refresh_btn.clicked.connect(lambda *_: self.reload_pipeline_list())
        _v0.addWidget(self.refresh_btn)
        self.pin_btn = style_button(QPushButton(qta.icon('fa5s.thumbtack'), '置顶'))
        self.pin_btn.setCheckable(True)
        self.pin_btn.setToolTip('将爆款闭环工作台保持在最前（与视图菜单置顶开关同步）')
        self.pin_btn.clicked.connect(lambda *_: self.apply_always_on_top(self.pin_btn.isChecked()))
        _v0.addWidget(self.pin_btn)
        return _v0

    def _build_config_box(self) -> QGroupBox:
        self._direct_ref_images: list[str] = []
        self._ref_face_path: str = ''
        _v0 = QGroupBox('新建爆款流水线参数（支持 FB/社媒链接、本地视频、抽帧目录或直传参考图组免裁切分析）')
        _v4 = QVBoxLayout(_v0)
        _v4.setSpacing(5)
        _v10 = QHBoxLayout()
        _v10.setSpacing(6)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText('批次名称（如 church_grace_01）')
        self.name_edit.setFixedWidth(180)
        _v10.addWidget(QLabel('名称:'))
        _v10.addWidget(self.name_edit)
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText('粘贴 FB 参考视频链接（自动采集视频 + 原贴点赞互动文案 + WhisperX旁白）')
        _v10.addWidget(QLabel('参考链接:'))
        _v10.addWidget(self.url_edit, stretch=1)
        self.video_edit = QLineEdit()
        self.video_edit.setPlaceholderText('或选择本地视频文件 / 已抽帧目录（可免下载直接进入预过滤）')
        _v10.addWidget(self.video_edit, stretch=1)
        _v9 = style_button(QPushButton('选视频…'))
        _v9.setToolTip('选择已下载好的本地参考视频文件')
        _v9.clicked.connect(lambda *_: self._pick_local_video())
        _v10.addWidget(_v9)
        _v5 = style_button(QPushButton('选帧目录…'))
        _v5.setToolTip('选择已抽帧的图片文件夹直接进入毫秒级三级预过滤漏斗')
        _v5.clicked.connect(lambda *_: self._pick_frames_dir())
        _v10.addWidget(_v5)
        _v4.addLayout(_v10)
        _v13 = QHBoxLayout()
        _v13.setSpacing(6)
        _v8 = style_button(QPushButton('直传参考图组…'))
        _v8.setToolTip('直接多选一组精选参考图（跳过自动裁切与排重，100% 保留完整构图直达生词分析）')
        _v8.clicked.connect(lambda *_: self._pick_direct_ref_images())
        _v13.addWidget(_v8)
        _v7 = style_button(QPushButton('选参考图目录(免裁切)…'))
        _v7.setToolTip('选择包含多张完整参考图的目录（如 reference_img），免裁切免排重全部载入生词分析')
        _v7.clicked.connect(lambda *_: self._pick_direct_ref_dir())
        _v13.addWidget(_v7)
        _v6 = style_button(QPushButton('指定身份锚图…'))
        _v6.setToolTip('单独指定一张原始人脸身份锚图（与服装/舞美参考分离，供刷图锁脸与整组质检对齐）')
        _v6.clicked.connect(lambda *_: self._pick_reference_face())
        _v13.addWidget(_v6)
        _v2 = style_button(QPushButton('清空参考'))
        _v2.setToolTip('清空已选直传参考图组与身份锚图')
        _v2.clicked.connect(lambda *_: self._clear_direct_refs())
        _v13.addWidget(_v2)
        self.ref_summary_lbl = QLabel('直传参考图：未选择（选择后将自动跳过视频裁切与排重）')
        self.ref_summary_lbl.setProperty('role', 'hint')
        _v13.addWidget(self.ref_summary_lbl, stretch=1)
        _v4.addLayout(_v13)
        _v11 = QHBoxLayout()
        _v11.setSpacing(6)
        self.prompt_plat_combo = LabeledComboBox(category='生词平台', options=[('Antigravity 大脑直出（内置技能）', 'brain'), ('GPT 图生词', 'gpt'), ('Gemini 图生词', 'gemini'), ('AI Studio 图生词', 'aistudio'), ('Claude 图生词', 'claude'), ('Arena 图生词', 'arena'), ('Muse 图生词', 'muse')], tooltip='支持 Antigravity 大脑按内置技能直出高水准提词，或交由网页生词组浏览器反推')
        _v11.addWidget(self.prompt_plat_combo)
        self.prompt_group_combo = LabeledComboBox([('生词组', '生词组'), ('未分组', '未分组'), ('不限', '')], tooltip='定向路由到账号池中的生词组浏览器', category='生词分组')
        _v11.addWidget(self.prompt_group_combo)
        self.img_plat_combo = LabeledComboBox(category='刷图平台', options=[('Google Flow', 'flow'), ('ChatGPT 生图', 'gpt'), ('Gemini 生图', 'gemini'), ('AI Studio 生图', 'aistudio'), ('Arena 生图', 'arena'), ('Muse 生图', 'muse'), ('Codex CLI', 'codex')], tooltip='接收拆行后提示词并发出图的刷图平台')
        _v11.addWidget(self.img_plat_combo)
        self.img_group_combo = LabeledComboBox([('刷图组', '刷图组'), ('未分组', '未分组'), ('不限', '')], tooltip='定向路由到账号池中的刷图组浏览器', category='刷图分组')
        _v11.addWidget(self.img_group_combo)
        self.upscale_check = QCheckBox('前置 2K 锁色超分+肤质精修')
        self.upscale_check.setChecked(True)
        self.upscale_check.setToolTip('生图下载后先放大至 1536×2752 保毛孔锁色高清母版再送入质检，确保毛孔与饰品检测精准')
        _v11.addWidget(self.upscale_check)
        _v11.addStretch(1)
        _v4.addLayout(_v11)
        _v12 = QHBoxLayout()
        _v12.setSpacing(6)
        self.qc_mode_combo = LabeledComboBox([('离线智能三分流', 'auto'), ('本地 Agent CLI 判审', 'cli'), ('等待 MCP 大脑判审', 'mcp_wait')], tooltip='质检结果判审通道：支持离线量化规则、本地 CLI 唤醒 Antigravity 或 MCP 回写', category='质检判审')
        _v12.addWidget(self.qc_mode_combo)
        _v12.addWidget(QLabel('熔断重试上限:'))
        self.max_retry_spin = QSpinBox()
        self.max_retry_spin.setRange(0, 20)
        _v1 = getattr(self.ctx, 'config', None)
        _v3 = int(_v1.get('qc.max_retries', 5)) if _v1 is not None else 5
        self.max_retry_spin.setValue(max(0, min(20, _v3)))
        self.max_retry_spin.setSuffix(' 轮')
        self.max_retry_spin.setToolTip('单张分镜重绘超过此上限仍不合格立即触发熔断转入「待复核」，防止死循环烧光配额')
        _v12.addWidget(self.max_retry_spin)
        self.gate_combo = LabeledComboBox([('≥90分直传 · 75~89分挂灯箱', 'tiered_score'), ('全自动无人值守直传', 'auto_all'), ('全部进灯箱人工确认放行', 'manual_all')], tooltip='再审核后到 Drive 上传之间的人工抽检一键放行闸门策略', category='放行闸门')
        _v12.addWidget(self.gate_combo)
        self.drive_user_combo = LabeledComboBox([('不自动传 Drive（仅本地另存）', '')], tooltip='选择已授权的 Google Drive 账号，放行后自动上传并将分享链接回写台账', category='Drive账号')
        _v12.addWidget(self.drive_user_combo)
        self.drive_folder_edit = QLineEdit()
        self.drive_folder_edit.setPlaceholderText('Drive目标目录（可选）')
        self.drive_folder_edit.setFixedWidth(155)
        _v12.addWidget(self.drive_folder_edit)
        _v12.addStretch(1)
        _v4.addLayout(_v12)
        return _v0

    def _build_left_status_pane(self) -> QWidget:
        _v3 = QWidget()
        _v2 = QVBoxLayout(_v3)
        _v2.setContentsMargins(0, 0, 0, 0)
        _v2.setSpacing(5)
        _v4 = QHBoxLayout()
        _v4.addWidget(QLabel('爆款流水线任务列表:'))
        self.summary_lbl = QLabel('未选择流水线')
        _v4.addWidget(self.summary_lbl, stretch=1)
        _v2.addLayout(_v4)
        self.pipeline_list = QListWidget()
        self.pipeline_list.setMaximumHeight(115)
        self.pipeline_list.currentItemChanged.connect(lambda cur, _prev: self._on_select_pipeline_item(cur))
        _v2.addWidget(self.pipeline_list)
        _v2.addWidget(QLabel('分镜批处理槽位实时追踪（双击行可定位本地图片）：'))
        _v0 = ['分镜', '状态', '质检分', '调色/重绘', '质检诊断说明', 'Drive分享链接']
        self.slot_table = QTableWidget(0, len(_v0))
        self.slot_table.setHorizontalHeaderLabels(_v0)
        self.slot_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.slot_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.slot_table.verticalHeader().setVisible(False)
        _v1 = self.slot_table.horizontalHeader()
        _v1.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        _v1.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        _v1.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        _v1.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        _v1.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        _v1.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        _v2.addWidget(self.slot_table, stretch=1)
        return _v3

    def _build_right_copy_pane(self) -> QWidget:
        _v3 = QWidget()
        _v2 = QVBoxLayout(_v3)
        _v2.setContentsMargins(0, 0, 0, 0)
        _v2.setSpacing(5)
        _v1 = QHBoxLayout()
        _v1.addWidget(QLabel('配套爆款英文配文 & 首评引导 (post_copy.txt):'))
        _v0 = style_button(QPushButton('📋 复制文案'))
        _v0.setToolTip('一键复制生成的英文爆款 Hook、Caption、Hashtags 与首评 CTA')
        _v0.clicked.connect(lambda *_: self._copy_text_feedback(self.post_copy_view.toPlainText(), '已复制爆款配文到剪贴板'))
        _v1.addWidget(_v0)
        _v2.addLayout(_v1)
        self.post_copy_view = QPlainTextEdit()
        self.post_copy_view.setReadOnly(True)
        self.post_copy_view.setPlaceholderText('生词组完成反推后，此处自动展示提取的原贴互动基因、英文爆款贴文（Hook/Caption）、首评互动引导语（CTA）与拆行后的生图提示词，并随成片一并上传 Google Drive…')
        _v2.addWidget(self.post_copy_view, stretch=1)
        return _v3

    def _build_bottom_action_bar(self) -> QHBoxLayout:
        _v0 = QHBoxLayout()
        _v0.setSpacing(6)
        self.start_pipe_btn = style_button(QPushButton('🚀 启动全链路闭环流水线'), 'primary')
        self.start_pipe_btn.setToolTip('按上方配置创建并后台启动 7 阶段批处理闭环流水线')
        self.start_pipe_btn.clicked.connect(lambda *_: self.start_new_pipeline())
        _v0.addWidget(self.start_pipe_btn)
        self.advance_btn = style_button(QPushButton('▶ 推进当前阶段'))
        self.advance_btn.setToolTip('检查当前选中流水线的异步任务进度并继续向下一阶段推进')
        self.advance_btn.clicked.connect(lambda *_: self.advance_selected_pipeline())
        _v0.addWidget(self.advance_btn)
        self.open_lightbox_btn = style_button(QPushButton('🎨 送入调色灯箱抽检'))
        self.open_lightbox_btn.setToolTip('将当前流水线产出的 2K 成片（含 75~89 分待抽检图片）一键载入调色工作台灯箱复核')
        self.open_lightbox_btn.clicked.connect(lambda *_: self.send_current_to_color_studio())
        _v0.addWidget(self.open_lightbox_btn)
        self.approve_gate_btn = style_button(QPushButton('✅ 一键放行上传 Drive'), 'primary')
        self.approve_gate_btn.setToolTip('放行当前流水线挂起在闸门的待复核分镜，立即规范另存、上传 Google Drive 并回写台账链接')
        self.approve_gate_btn.clicked.connect(lambda *_: self.approve_selected_gate())
        _v0.addWidget(self.approve_gate_btn)
        self.copy_links_btn = style_button(QPushButton('🔗 复制全部 Drive 链接'))
        self.copy_links_btn.setToolTip('复制当前流水线已上传返回的全部 Google Drive 分享链接')
        self.copy_links_btn.clicked.connect(lambda *_: self.copy_all_drive_links())
        _v0.addWidget(self.copy_links_btn)
        _v0.addStretch(1)
        self.status_lbl = QLabel('就绪')
        _v0.addWidget(self.status_lbl)
        return _v0

    def apply_always_on_top(self, enabled: bool, *, persist: bool=True) -> None:
        self.always_on_top = bool(enabled)
        if hasattr(self, 'pin_btn') and self.pin_btn.isChecked() != self.always_on_top:
            self.pin_btn.blockSignals(True)
            self.pin_btn.setChecked(self.always_on_top)
            self.pin_btn.blockSignals(False)
        set_always_on_top(self, self.always_on_top)
        if persist:
            self._cfg_set(ALWAYS_ON_TOP_KEY, self.always_on_top)
        self.always_on_top_changed.emit(self.always_on_top)

    def refresh_drive_users(self) -> None:
        _v5 = [('不自动传 Drive（仅本地另存）', '')]
        _v2 = getattr(self.ctx, 'drive_users', None) if self.ctx is not None else None
        if _v2 is not None and hasattr(_v2, 'list_users'):
            try:
                for _v7 in _v2.list_users():
                    _v8 = str(_v7.get('id') or _v7.get('email') or '').strip()
                    _v4 = str(_v7.get('email') or _v8)
                    if _v8:
                        _v5.append((_v4, _v8))
            except Exception as _v3:
                _log.debug('读取 Drive 授权用户列表忽略异常：%s', _v3)
        _v0 = self.drive_user_combo.value()
        self.drive_user_combo.combo.blockSignals(True)
        self.drive_user_combo.combo.clear()
        for _v6, _v1 in _v5:
            self.drive_user_combo.combo.addItem(_v6, _v1)
        self.drive_user_combo.combo.blockSignals(False)
        if _v0:
            self.drive_user_combo.set_value(_v0)

    def set_input_sources(self, *, source_url: str='', local_path: str='') -> None:
        if source_url:
            self.url_edit.setText(source_url)
        if local_path:
            self.video_edit.setText(local_path)

    def _pick_local_video(self) -> None:
        _v0, _ = QFileDialog.getOpenFileName(self, '选择本地参考视频', '', '视频文件 (*.mp4 *.mov *.mkv *.webm *.avi)')
        if _v0:
            self.video_edit.setText(_v0)

    def _pick_frames_dir(self) -> None:
        _v0 = QFileDialog.getExistingDirectory(self, '选择已抽帧图片目录')
        if _v0:
            self.video_edit.setText(_v0)

    def _pick_direct_ref_images(self) -> None:
        _v1, _ = QFileDialog.getOpenFileNames(self, '直传一组完整参考图（免自动裁切/免排重）', '', '图片文件 (*.png *.jpg *.jpeg *.webp *.bmp)')
        if _v1:
            self._direct_ref_images = [str(Path(_v0)) for _v0 in _v1]
            self._update_direct_ref_summary()

    def _pick_direct_ref_dir(self) -> None:
        _v0 = QFileDialog.getExistingDirectory(self, '选择完整参考图目录（免裁切/免排重）')
        if not _v0:
            return
        _v1 = {'.png', '.jpg', '.jpeg', '.webp', '.bmp'}
        _v2 = [str(_v3) for _v3 in sorted(Path(_v0).iterdir()) if _v3.is_file() and _v3.suffix.lower() in _v1]
        if not _v2:
            self.status_lbl.setText(f'目录中未找到图片文件：{_v0}')
            return
        self._direct_ref_images = _v2
        self._update_direct_ref_summary()

    def _pick_reference_face(self) -> None:
        _v0, _ = QFileDialog.getOpenFileName(self, '指定原始人物身份锚图（与服装/舞美参考分离）', '', '图片文件 (*.png *.jpg *.jpeg *.webp *.bmp)')
        if _v0:
            self._ref_face_path = str(Path(_v0))
            self._update_direct_ref_summary()

    def _clear_direct_refs(self) -> None:
        self._direct_ref_images = []
        self._ref_face_path = ''
        self._update_direct_ref_summary()

    def _update_direct_ref_summary(self) -> None:
        _v1: list[str] = []
        if self._direct_ref_images:
            _v0 = Path(self._direct_ref_images[0]).name
            _v1.append(f'已直传 {len(self._direct_ref_images)} 张完整参考图（免裁切·首图 {_v0}）')
        if self._ref_face_path:
            _v1.append(f'身份锚：{Path(self._ref_face_path).name}')
        if _v1:
            self.ref_summary_lbl.setText(' · '.join(_v1))
        else:
            self.ref_summary_lbl.setText('直传参考图：未选择（选择后将自动跳过视频裁切与排重）')

    def _copy_text_feedback(self, text: str, ok_msg: str) -> None:
        _v0 = str(text or '').strip()
        if not _v0:
            self.status_lbl.setText('暂无可复制内容')
            return
        copy_text(_v0)
        self.status_lbl.setText(ok_msg)

    def _on_toggle_auto_poll(self, checked: bool) -> None:
        if checked:
            self._poll_timer.start()
        else:
            self._poll_timer.stop()

    def _auto_poll_active_pipeline(self) -> None:
        if self._is_busy() or not self._active_pipeline_id or self._orch is None:
            return
        _v0 = self._orch.get(self._active_pipeline_id)
        if _v0 is None:
            return
        if _v0.get('status') == 'running' and _v0.get('stage') != 'completed':
            self.advance_selected_pipeline()

    def _is_busy(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def _set_busy_ui(self, busy: bool, msg: str='') -> None:
        for _v0 in (self.start_pipe_btn, self.advance_btn, self.approve_gate_btn):
            _v0.setEnabled(not busy)
        if msg:
            self.status_lbl.setText(msg)

    def start_new_pipeline(self) -> None:
        if self._orch is None or self._is_busy():
            return
        _v5 = self.url_edit.text().strip()
        _v2 = self.video_edit.text().strip()
        _v0 = list(getattr(self, '_direct_ref_images', []) or [])
        if not _v5 and (not _v2) and (not _v0):
            self.status_lbl.setText('请先填写 FB 参考视频链接，或选择本地视频 / 抽帧目录 / 直传参考图组')
            return
        _v6 = ''
        _v1 = ''
        if _v2:
            _v3 = Path(_v2)
            if _v3.is_dir():
                _v1 = str(_v3)
            else:
                _v6 = str(_v3)
        _v4 = {'name': self.name_edit.text().strip() or 'viral_batch', 'source_url': _v5, 'video_path': _v6, 'frames_dir': _v1, 'reference_images': _v0, 'skip_auto_crop': bool(_v0), 'reference_face_path': str(getattr(self, '_ref_face_path', '') or ''), 'prompt_platform': str(self.prompt_plat_combo.value() or 'brain'), 'prompt_account_group': str(self.prompt_group_combo.value() or ''), 'image_platform': str(self.img_plat_combo.value() or 'flow'), 'image_account_group': str(self.img_group_combo.value() or ''), 'upscale_enabled': self.upscale_check.isChecked(), 'qc_decision_mode': str(self.qc_mode_combo.value() or 'auto'), 'max_retries': int(self.max_retry_spin.value()), 'gate_policy': str(self.gate_combo.value() or 'tiered_score'), 'drive_user_id': str(self.drive_user_combo.value() or ''), 'drive_target_folder': self.drive_folder_edit.text().strip()}
        self._launch_worker('create_and_advance', _v4, '正在创建并启动爆款闭环流水线…')

    def advance_selected_pipeline(self) -> None:
        if self._orch is None or self._is_busy() or (not self._active_pipeline_id):
            return
        self._launch_worker('advance', {'pipeline_id': self._active_pipeline_id}, f'正在推进流水线 {self._active_pipeline_id}…')

    def approve_selected_gate(self) -> None:
        if self._orch is None or self._is_busy() or (not self._active_pipeline_id):
            return
        self._launch_worker('approve_gate', {'pipeline_id': self._active_pipeline_id}, '正在放行待复核分镜并上传 Google Drive…')

    def _launch_worker(self, action: str, payload: dict, msg: str) -> None:
        self._set_busy_ui(True, msg)
        _v0 = ViralPipelineWorker(self._orch, action, payload, parent=self)
        _v0.finished_state.connect(self._on_worker_finished)
        _v0.failed_error.connect(self._on_worker_failed)
        self._worker = _v0
        _v0.start()

    def _on_worker_finished(self, rec: dict) -> None:
        self._set_busy_ui(False)
        _v0 = str(rec.get('id') or '')
        if _v0:
            self._active_pipeline_id = _v0
        self.reload_pipeline_list(select_id=_v0)
        _v1 = STAGE_LABELS.get(str(rec.get('stage') or ''), str(rec.get('stage') or ''))
        self.status_lbl.setText(f"流水线 {_v0} 状态：{rec.get('status')} · {_v1}")

    def _on_worker_failed(self, err: str) -> None:
        self._set_busy_ui(False, f'执行异常：{err}')
        self.reload_pipeline_list(select_id=self._active_pipeline_id)

    def reload_pipeline_list(self, select_id: str='') -> None:
        if self._orch is None:
            return
        self._orch._load()
        _v0 = list(reversed(self._orch.list_all()))
        _v3 = select_id or self._active_pipeline_id
        self.pipeline_list.blockSignals(True)
        self.pipeline_list.clear()
        _v9 = 0
        for _v1, _v7 in enumerate(_v0):
            _v6 = str(_v7.get('id') or '')
            _v8 = STAGE_LABELS.get(str(_v7.get('stage') or ''), str(_v7.get('stage') or ''))
            _v5 = len(_v7.get('slots') or [])
            _v4 = len(_v7.get('drive_links') or [])
            _v2 = QListWidgetItem(f"[{_v7.get('status')}] {_v7.get('name')} ({_v6}) · {_v8} · {_v5} 分镜 · Drive链接 {_v4} 条")
            _v2.setData(Qt.ItemDataRole.UserRole, _v6)
            self.pipeline_list.addItem(_v2)
            if _v3 and _v6 == _v3:
                _v9 = _v1
        self.pipeline_list.blockSignals(False)
        if _v0:
            self.pipeline_list.setCurrentRow(_v9)
            self._on_select_pipeline_item(self.pipeline_list.item(_v9))

    def _on_select_pipeline_item(self, item: QListWidgetItem | None) -> None:
        if item is None or self._orch is None:
            return
        _v0 = str(item.data(Qt.ItemDataRole.UserRole) or '')
        _v1 = self._orch.get(_v0)
        if _v1 is None:
            return
        self._active_pipeline_id = _v0
        self._render_pipeline_detail(_v1)

    def _render_pipeline_detail(self, rec: dict) -> None:
        _v12 = STAGE_LABELS.get(str(rec.get('stage') or ''), str(rec.get('stage') or ''))
        _v6 = rec.get('prefilter_summary') or {}
        _v7 = f" · 预过滤保留 {_v6.get('kept_count', 0)}/{_v6.get('total_input', 0)} 帧" if _v6 else ''
        self.summary_lbl.setText(f"当前：{rec.get('name')} · 阶段：{_v12} · 状态：{rec.get('status')}{_v7}")
        _v11 = list(rec.get('slots') or [])
        self.slot_table.setRowCount(len(_v11))
        for _v8, _v10 in enumerate(_v11):
            _v5 = '已调色' if _v10.get('color_healed') else '原色'
            _v9 = f"重绘 {_v10.get('retry_count', 0)} 次"
            _v1 = [f"#{_v10.get('slot_index', _v8 + 1)}" + (f"-{_v10.get('variant', 1)}" if int(_v10.get('variant_total') or 1) > 1 else ''), str(_v10.get('status') or ''), f"{float(_v10.get('qa_score') or 0.0):.1f}", f'{_v5} / {_v9}', str(_v10.get('qa_reason') or _v10.get('prompt') or '')[:120], str(_v10.get('drive_link') or _v10.get('final_path') or '')]
            for _v0, _v13 in enumerate(_v1):
                self.slot_table.setItem(_v8, _v0, QTableWidgetItem(_v13))
        _v3 = str(rec.get('caption_text') or '')
        _v2 = str(rec.get('post_copy_path') or '')
        if not _v3 and _v2 and Path(_v2).is_file():
            try:
                _v3 = Path(_v2).read_text(encoding='utf-8', errors='replace')
            except OSError as _v4:
                _log.debug('读取 post_copy.txt 忽略异常：%s', _v4)
        self.post_copy_view.setPlainText(_v3)

    def send_current_to_color_studio(self) -> int:
        if self._orch is None or not self._active_pipeline_id:
            return 0
        _v2 = self._orch.get(self._active_pipeline_id)
        if _v2 is None:
            return 0
        _v0 = [str(_v3.get('active_image') or _v3.get('final_path') or '') for _v3 in _v2.get('slots') or []]
        _v4 = [_v1 for _v1 in _v0 if _v1 and Path(_v1).is_file()]
        if not _v4:
            self.status_lbl.setText('当前流水线尚无已生成的本地图片可送入灯箱')
            return 0
        if callable(self.on_open_color_studio):
            self.on_open_color_studio(_v4)
            self.status_lbl.setText(f'已将 {len(_v4)} 张分镜图载入调色工作台灯箱')
        return len(_v4)

    def copy_all_drive_links(self) -> int:
        if self._orch is None or not self._active_pipeline_id:
            return 0
        _v1 = self._orch.get(self._active_pipeline_id) or {}
        _v0 = [str(_v2) for _v2 in _v1.get('drive_links') or [] if str(_v2).strip()]
        if not _v0:
            self.status_lbl.setText('当前流水线暂无已上传的 Google Drive 分享链接')
            return 0
        copy_text('\n'.join(_v0))
        self.status_lbl.setText(f'已复制 {len(_v0)} 条 Google Drive 分享链接到剪贴板')
        return len(_v0)

    def closeEvent(self, event) -> None:
        self._poll_timer.stop()
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(2000)
        super().closeEvent(event)
