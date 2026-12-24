#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import logging
import tempfile
import threading
from pathlib import Path
from typing import Callable
from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QShortcut, QSyntaxHighlighter, QTextCharFormat, QTextCursor, QTextOption
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy, QSpinBox, QSplitter, QTabWidget, QTextBrowser, QTextEdit, QVBoxLayout, QWidget
from flow_studio.common.app_meta import APP_SHORT_NAME, app_icon
from flow_studio.core import prompt_analyzer as pa
from flow_studio.ui import themes
from flow_studio.ui.edge_hide import set_always_on_top
from flow_studio.ui.ui_widgets import LabeledComboBox, PasswordLineEdit, WindowStateSaver, copy_text, keep_button_text_visible, style_button
_log = logging.getLogger('flow_studio.prompt_lab')
PROMPT_LAB_ALWAYS_ON_TOP_KEY = 'general.prompt_lab_always_on_top'

def resolve_nlp_models_dir(ctx) -> Path:
    if ctx is not None and hasattr(ctx, 'config'):
        _v0 = str(ctx.config.get('prompt_lab.models_dir', '') or '').strip()
        if _v0:
            return Path(_v0).expanduser().resolve()
    return pa.default_nlp_models_dir()

def resolve_snapshots_store_path(ctx) -> Path:
    if ctx is not None and hasattr(ctx, 'dirs'):
        return (Path(ctx.dirs.data_dir) / 'prompt_lab_snapshots.json').resolve()
    return (Path(tempfile.gettempdir()) / 'afs_prompt_lab_snapshots.json').resolve()

class HistoryPromptScanWorker(QThread):
    scan_finished = Signal(list, str)

    def __init__(self, ledger_tasks: list, scan_dirs: list[str | Path], *, min_rating: int=4, min_qa_score: float=85.0, parent=None) -> None:
        super().__init__(parent)
        self._tasks = list(ledger_tasks or [])
        self._dirs = list(scan_dirs or [])
        self._min_rating = min_rating
        self._min_qa = min_qa_score
        self._cancel = threading.Event()

    def request_cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            _v1 = pa.collect_high_scored_prompts(ledger_tasks=self._tasks, scan_dirs=self._dirs, min_rating=self._min_rating, min_qa_score=self._min_qa, cancel_event=self._cancel)
            self.scan_finished.emit(_v1, '')
        except pa.PromptCancelledError:
            self.scan_finished.emit([], '')
        except Exception as _v0:
            _log.warning('后台扫描高分历史 Prompt 失败：%s', _v0, exc_info=True)
            self.scan_finished.emit([], str(_v0))

class CommonSkeletonWorker(QThread):
    status_updated = Signal(str)
    skeleton_finished = Signal(dict, str)

    def __init__(self, prompts: list[str], *, min_common_ratio: float=0.5, models_dir: Path, use_onnx: bool=True, auto_download_onnx: bool=False, parent=None) -> None:
        super().__init__(parent)
        self._prompts = list(prompts or [])
        self._min_ratio = float(min_common_ratio)
        self._models_dir = models_dir
        self._use_onnx = bool(use_onnx)
        self._auto_dl = bool(auto_download_onnx)
        self._cancel = threading.Event()

    def request_cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            _v1 = pa.extract_common_skeleton_offline(self._prompts, min_common_ratio=self._min_ratio, models_dir=self._models_dir, use_onnx=self._use_onnx, auto_download_onnx=self._auto_dl, on_status=lambda msg: self.status_updated.emit(str(msg)), cancel_event=self._cancel)
            self.skeleton_finished.emit(_v1, '')
        except pa.PromptCancelledError:
            self.skeleton_finished.emit({'cancelled': True}, '')
        except Exception as _v0:
            _log.warning('离线共性骨架提炼异常：%s', _v0, exc_info=True)
            self.skeleton_finished.emit({}, str(_v0))

class LlmSummaryWorker(QThread):
    llm_finished = Signal(dict, str)

    def __init__(self, prompts: list[str], offline_skeleton: dict, llm_cfg: pa.LlmEndpointConfig, *, ssrf_allowlist=(), proxies: dict | None=None, parent=None) -> None:
        super().__init__(parent)
        self._prompts = list(prompts or [])
        self._skeleton = dict(offline_skeleton or {})
        self._cfg = llm_cfg
        self._allowlist = ssrf_allowlist
        self._proxies = proxies
        self._cancel = threading.Event()

    def request_cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            _v1 = pa.summarize_commonality_with_llm(self._prompts, self._skeleton, self._cfg, ssrf_allowlist=self._allowlist, proxies=self._proxies, cancel_event=self._cancel)
            self.llm_finished.emit(_v1, '')
        except pa.PromptCancelledError:
            self.llm_finished.emit({'cancelled': True}, '')
        except Exception as _v0:
            _log.warning('LLM 深度复盘总结调用失败：%s', _v0)
            self.llm_finished.emit({}, str(_v0))

class PromptIssueHighlighter(QSyntaxHighlighter):

    def __init__(self, document) -> None:
        super().__init__(document)
        self._spans: list[dict] = []
        self._fmt_critical = QTextCharFormat()
        self._fmt_warning = QTextCharFormat()
        self._setup_formats()

    def _setup_formats(self) -> None:
        self._fmt_critical.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SpellCheckUnderline)
        self._fmt_critical.setUnderlineColor(QColor('#e53935'))
        self._fmt_critical.setBackground(QColor(229, 57, 53, 42))
        self._fmt_warning.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
        self._fmt_warning.setUnderlineColor(QColor('#fb8c00'))
        self._fmt_warning.setBackground(QColor(251, 140, 0, 34))

    def set_issue_spans(self, spans: list[dict]) -> None:
        _v0 = list(spans or [])
        if _v0 == self._spans or getattr(self, '_rehighlighting', False):
            return
        self._spans = _v0
        self._rehighlighting = True
        try:
            self.rehighlight()
        finally:
            self._rehighlighting = False

    def highlightBlock(self, text: str) -> None:
        if not self._spans or not text:
            return
        _v1 = self.currentBlock().position()
        _v0 = _v1 + len(text)
        for _v7 in self._spans:
            _v6 = int(_v7.get('start', 0))
            _v2 = int(_v7.get('end', 0))
            if _v2 <= _v1 or _v6 >= _v0:
                continue
            _v5 = max(0, _v6 - _v1)
            _v4 = min(_v0, _v2) - max(_v1, _v6)
            if _v4 <= 0:
                continue
            _v3 = self._fmt_critical if _v7.get('severity') == 'critical' else self._fmt_warning
            self.setFormat(_v5, _v4, _v3)

class PromptHealthBar(QFrame):
    open_lab_requested = Signal(str)
    cleaned_text_ready = Signal(str)

    def __init__(self, parent=None, *, on_open_lab: Callable[[str], None] | None=None, on_apply_cleaned: Callable[[str], None] | None=None, compact: bool=False) -> None:
        super().__init__(parent)
        self._on_open_lab = on_open_lab
        self._on_apply_cleaned = on_apply_cleaned
        self._init_ui(compact=compact)

    def _init_ui(self, *, compact: bool=False) -> None:
        self._current_text: str = ''
        self._last_report: dict = {}
        self.setObjectName('promptHealthBar')
        _v0 = QHBoxLayout(self)
        _v0.setContentsMargins(6, 2, 6, 2)
        _v0.setSpacing(8)
        self.metrics_label = QLabel('字符: 0 | 词组: 0 | Token: 0 (128K 占 0.00%)')
        self.metrics_label.setMinimumWidth(0)
        self.metrics_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        _v0.addWidget(self.metrics_label, stretch=3)
        self.health_badge = QLabel('🟢 待输入 Prompt')
        self.health_badge.setMinimumWidth(0)
        self.health_badge.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        _v0.addWidget(self.health_badge, stretch=2)
        self.clean_btn = style_button(QPushButton('🧹 一键单行化'))
        self.clean_btn.setToolTip('安全清除会导致网页输入框意外拆条的多余换行符、空括号与隐藏零宽乱码字符')
        keep_button_text_visible(self.clean_btn)
        self.clean_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.clean_btn.clicked.connect(lambda *_: self._trigger_clean())
        _v0.addWidget(self.clean_btn)
        if compact:
            self.clean_btn.hide()
        self.lab_btn = style_button(QPushButton('🧪 打开 Prompt 实验室'))
        self.lab_btn.setToolTip('打开独立《Prompt 实验室》：长上下文注意力与冲突体检、多版本高亮 Diff 对比、爆款共性骨架提炼')
        keep_button_text_visible(self.lab_btn)
        self.lab_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.lab_btn.clicked.connect(lambda *_: self._trigger_open_lab())
        _v0.addWidget(self.lab_btn)
        self.update_prompt('')

    def update_prompt(self, text: str, *, row_prefix: str='', context_preset: str=pa.DEFAULT_CONTEXT_PRESET) -> dict:
        self._current_text = str(text or '')
        _v3 = pa.analyze_prompt_health(self._current_text, context_preset=context_preset)
        self._last_report = _v3
        _v1 = _v3['metrics']
        _v2 = f'[{row_prefix}] ' if row_prefix else ''
        self.metrics_label.setText(f"{_v2}字符: {_v1['char_count']} | 词组: {_v1['word_phrase_count']} | Token: ~{_v1['estimated_tokens']} (128K 占 {_v1['context_usage_pct']:.2f}%)")
        self.health_badge.setText(_v3['summary_badge'])
        _v5 = [f"模型上下文基准：{_v1['context_model_label']}（上限 {_v1['max_context_tokens']} Tokens）", f"注意力位置诊断：{_v3['attention_zone']['diagnosis']}"]
        for _v4 in _v3.get('suggestions') or []:
            _v5.append(f'• {_v4}')
        _v6 = '\n'.join(_v5)
        self.metrics_label.setToolTip(_v6)
        self.health_badge.setToolTip(_v6)
        _v0 = bool(_v3.get('hygiene_issues')) or '\n' in self._current_text
        self.clean_btn.setEnabled(bool(self._current_text.strip()) and _v0)
        return _v3

    def last_report(self) -> dict:
        return dict(self._last_report)

    def _trigger_clean(self) -> None:
        _v0 = pa.clean_prompt_single_line(self._current_text)
        if _v0 != self._current_text:
            self._current_text = _v0
            self.update_prompt(_v0)
            self.cleaned_text_ready.emit(_v0)
            if callable(self._on_apply_cleaned):
                self._on_apply_cleaned(_v0)

    def _trigger_open_lab(self) -> None:
        self.open_lab_requested.emit(self._current_text)
        if callable(self._on_open_lab):
            self._on_open_lab(self._current_text)

class LlmEndpointConfigDialog(QDialog):

    def __init__(self, initial: pa.LlmEndpointConfig, parent=None) -> None:
        super().__init__(parent)
        self._cfg = initial
        self._init_ui()

    def _init_ui(self) -> None:
        self.setWindowTitle('引擎 B · 大模型深度复盘接口配置（可选）')
        self.resize(500, 290)
        _v3 = QVBoxLayout(self)
        _v6 = QLabel('说明：引擎 A（纯本地离线共性骨架提炼）无需配置即可 100% 离线工作。\n如需生成自然语言《爆款成功规律深度复盘》与 3 条变体建议，可连接本地 Ollama 或兼容 API：')
        _v6.setWordWrap(True)
        _v3.addWidget(_v6)
        _v2 = QFormLayout()
        self.provider_combo = LabeledComboBox([('本地 Ollama (默认 11434)', 'ollama'), ('OpenAI 兼容接口 (/v1/chat/completions)', 'openai_compatible')], tooltip='选择本地 Ollama 原生接口或任意兼容 OpenAI Chat Completions 格式的接口', category='类型')
        self.provider_combo.set_value(self._cfg.provider)
        _v2.addRow('接口协议：', self.provider_combo)
        self.url_edit = QLineEdit(self._cfg.base_url)
        self.url_edit.setPlaceholderText('例如 http://127.0.0.1:11434 或 https://api.openai.com/v1')
        _v2.addRow('接口地址：', self.url_edit)
        self.model_edit = QLineEdit(self._cfg.model)
        self.model_edit.setPlaceholderText('例如 qwen2.5:7b / llama3.1:8b / gpt-6-mini')
        _v2.addRow('模型名称：', self.model_edit)
        self.key_edit = PasswordLineEdit(self._cfg.api_key)
        self.key_edit.setPlaceholderText('本地 Ollama 留空即可；远程接口填写 Bearer API Key')
        _v2.addRow('API Key：', self.key_edit)
        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(5, 300)
        self.timeout_spin.setSuffix(' 秒')
        self.timeout_spin.setValue(int(self._cfg.timeout_sec))
        _v2.addRow('请求超时：', self.timeout_spin)
        _v3.addLayout(_v2)
        _v0 = QHBoxLayout()
        _v4 = style_button(QPushButton('填入本地 Ollama 默认值'))
        _v4.clicked.connect(lambda *_: self._fill_ollama_defaults())
        _v0.addWidget(_v4)
        _v0.addStretch(1)
        _v5 = style_button(QPushButton('保存配置'), 'primary')
        _v5.clicked.connect(lambda *_: self._validate_and_accept())
        _v1 = style_button(QPushButton('取消'))
        _v1.clicked.connect(lambda *_: self.reject())
        _v0.addWidget(_v5)
        _v0.addWidget(_v1)
        _v3.addLayout(_v0)

    def _fill_ollama_defaults(self) -> None:
        self.provider_combo.set_value('ollama')
        self.url_edit.setText('http://127.0.0.1:11434')
        if not self.model_edit.text().strip():
            self.model_edit.setText('qwen2.5:7b')
        self.key_edit.setText('')

    def _validate_and_accept(self) -> None:
        _v2 = str(self.provider_combo.currentData() or 'ollama')
        _v3 = self.url_edit.text().strip()
        _v1 = self.model_edit.text().strip()
        try:
            if not _v3 or not _v1:
                raise ValueError('接口地址与模型名称不能为空')
            if not _v3.startswith(('http://', 'https://')):
                raise ValueError('接口地址必须以 http:// 或 https:// 开头')
        except ValueError as _v0:
            QMessageBox.warning(self, '参数无效', str(_v0))
            return
        self._cfg = pa.LlmEndpointConfig(provider=_v2, base_url=_v3, model=_v1, api_key=self.key_edit.text().strip(), timeout_sec=float(self.timeout_spin.value()))
        self.accept()

    def result_config(self) -> pa.LlmEndpointConfig:
        return self._cfg

class PromptLabWindow(QWidget):
    always_on_top_changed = Signal(bool)
    prompt_applied = Signal(str, bool)

    def __init__(self, ctx=None, parent=None, *, on_apply_prompt: Callable[[str, bool], None] | None=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.on_apply_prompt = on_apply_prompt
        self._init_ui()

    def _cfg_get(self, key: str, default=None):
        if self.ctx is not None and hasattr(self.ctx, 'config'):
            return self.ctx.config.get(key, default)
        return default

    def _cfg_set(self, key: str, value) -> None:
        if self.ctx is not None and hasattr(self.ctx, 'config'):
            self.ctx.config.set(key, value)

    def _is_dark_theme(self) -> bool:
        _v4 = str(self._cfg_get('general.theme', 'pastel') or 'pastel')
        _v1 = themes.palette(_v4).get('bg', '#ffffff').lstrip('#')
        if len(_v1) == 6:
            _v3, _v2, _v0 = (int(_v1[0:2], 16), int(_v1[2:4], 16), int(_v1[4:6], 16))
            return 0.299 * _v3 + 0.587 * _v2 + 0.114 * _v0 < 110
        return False

    def _init_ui(self) -> None:
        self._snapshots_path = resolve_snapshots_store_path(self.ctx)
        self.snapshots: list[pa.PromptSnapshot] = pa.load_prompt_snapshots(self._snapshots_path)
        self._last_health: dict = {}
        self._last_diff: dict = {}
        self._last_diff_render_key: tuple | None = None
        self._last_diff_snap_idx: int = -1
        self._syncing_diff_scroll: bool = False
        self._last_skeleton: dict = {}
        self._last_llm_result: dict = {}
        self._scan_worker: HistoryPromptScanWorker | None = None
        self._skeleton_worker: CommonSkeletonWorker | None = None
        self._llm_worker: LlmSummaryWorker | None = None
        self._session_api_key: str = ''
        self.always_on_top: bool = bool(self._cfg_get(PROMPT_LAB_ALWAYS_ON_TOP_KEY, False))
        self.setWindowTitle(f'{APP_SHORT_NAME} · Prompt 实验室与爆款共性提炼工作台（长上下文体检 / 高亮 Diff / 共性母版）')
        self.setWindowFlags(Qt.WindowType.Window)
        _v0 = app_icon()
        if not _v0.isNull():
            self.setWindowIcon(_v0)
        self.resize(1380, 840)
        self.setMinimumSize(1020, 620)
        _v1 = QVBoxLayout(self)
        _v1.setContentsMargins(8, 8, 8, 6)
        _v1.setSpacing(6)
        _v1.addLayout(self._build_top_toolbar())
        self.main_splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.main_splitter.setChildrenCollapsible(False)
        self.main_splitter.addWidget(self._build_left_timeline_panel())
        self.main_splitter.addWidget(self._build_center_editor_panel())
        self.main_splitter.addWidget(self._build_right_analysis_tabs())
        self.main_splitter.setStretchFactor(0, 2)
        self.main_splitter.setStretchFactor(1, 4)
        self.main_splitter.setStretchFactor(2, 4)
        self.main_splitter.setSizes([300, 520, 540])
        _v1.addWidget(self.main_splitter, stretch=1)
        _v1.addLayout(self._build_bottom_status_bar())
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(120)
        self._debounce.timeout.connect(self._run_live_health_and_diff)
        _v2 = QShortcut(QKeySequence('Ctrl+S'), self)
        _v2.activated.connect(lambda: self.save_current_snapshot())
        if self.ctx is not None and hasattr(self.ctx, 'config'):
            self._state_saver = WindowStateSaver(self, self.ctx.config, 'prompt_lab_window')
        if self.always_on_top:
            self.apply_always_on_top(True, persist=False)
        self._refresh_snapshot_views()
        self._run_live_health_and_diff()

    def _build_top_toolbar(self) -> QHBoxLayout:
        _v3 = QHBoxLayout()
        _v3.setSpacing(6)
        _v7 = [(_v6, _v5) for _v5, (_v6, _v0) in pa.CONTEXT_MODEL_PRESETS.items()] + [('自定义 Token 上限', 'custom')]
        self.context_combo = LabeledComboBox(_v7, tooltip='切换目标生图/多模态模型的上下文容量基准（支持 128K+ 现代长上下文与自定义阈值）', category='上下文基准')
        _v8 = str(self._cfg_get('prompt_lab.context_preset', pa.DEFAULT_CONTEXT_PRESET))
        self.context_combo.set_value(_v8)
        self.context_combo.currentIndexChanged.connect(self._on_context_preset_changed)
        _v3.addWidget(self.context_combo)
        self.custom_token_spin = QSpinBox()
        self.custom_token_spin.setRange(32, 2000000)
        self.custom_token_spin.setSingleStep(1024)
        self.custom_token_spin.setValue(int(self._cfg_get('prompt_lab.custom_max_tokens', 131072) or 131072))
        self.custom_token_spin.setSuffix(' Tokens')
        self.custom_token_spin.setVisible(_v8 == 'custom')
        self.custom_token_spin.valueChanged.connect(lambda _v: self._debounce.start())
        _v3.addWidget(self.custom_token_spin)
        _v4 = style_button(QPushButton('🧹 一键清理单行化'))
        _v4.setToolTip('清除多余换行符、空括号与隐藏零宽字符，防止网页输入框意外拆成多条')
        keep_button_text_visible(_v4)
        _v4.clicked.connect(lambda *_: self.clean_editor_single_line())
        _v3.addWidget(_v4)
        _v9 = style_button(QPushButton('📸 保存版本快照 (Ctrl+S)'))
        _v9.setToolTip('将当前编辑器内容保存为 V1/V2/V3… 时间轴快照以便随时对比 Diff')
        keep_button_text_visible(_v9)
        _v9.clicked.connect(lambda *_: self.save_current_snapshot())
        _v3.addWidget(_v9)
        _v3.addStretch(1)
        _v1 = style_button(QPushButton('📤 回写主表当前行'), 'primary')
        _v1.setToolTip('将精修后的 Prompt 写回主界面批量表的当前选中草稿行')
        keep_button_text_visible(_v1)
        _v1.clicked.connect(lambda *_: self._emit_apply_prompt(as_new_row=False))
        _v3.addWidget(_v1)
        _v2 = style_button(QPushButton('➕ 作为新任务行加入主表'))
        _v2.setToolTip('将当前 Prompt 作为一条全新草稿行追加到主界面批量任务表')
        keep_button_text_visible(_v2)
        _v2.clicked.connect(lambda *_: self._emit_apply_prompt(as_new_row=True))
        _v3.addWidget(_v2)
        self.pin_btn = style_button(QPushButton('📌 置顶'))
        self.pin_btn.setCheckable(True)
        self.pin_btn.setChecked(self.always_on_top)
        self.pin_btn.setToolTip('将 Prompt 实验室保持在最前（与主窗口「视图 -> Prompt 实验室置顶」同步）')
        keep_button_text_visible(self.pin_btn)
        self.pin_btn.clicked.connect(lambda *_: self.apply_always_on_top(self.pin_btn.isChecked(), persist=True))
        _v3.addWidget(self.pin_btn)
        return _v3

    def _build_left_timeline_panel(self) -> QWidget:
        _v9 = QWidget()
        _v7 = QVBoxLayout(_v9)
        _v7.setContentsMargins(0, 0, 4, 0)
        _v7.setSpacing(6)
        _v14 = QSplitter(Qt.Orientation.Vertical, _v9)
        _v13 = QWidget()
        _v11 = QVBoxLayout(_v13)
        _v11.setContentsMargins(0, 0, 0, 0)
        _v11.setSpacing(4)
        self.snap_title_lbl = QLabel('🕒 版本快照时间轴（V1 / V2 / V3…）')
        self.snap_title_lbl.setWordWrap(True)
        _v11.addWidget(self.snap_title_lbl)
        self.snapshot_list = QListWidget()
        self.snapshot_list.setToolTip('单击将其设为右侧 Diff 基准版本；双击将其载入中间编辑器')
        self.snapshot_list.currentRowChanged.connect(self._on_snapshot_row_selected)
        self.snapshot_list.itemDoubleClicked.connect(lambda *_: self.load_selected_snapshot_to_editor())
        _v11.addWidget(self.snapshot_list, stretch=1)
        _v10 = QHBoxLayout()
        _v8 = style_button(QPushButton('载入编辑'))
        _v8.clicked.connect(lambda *_: self.load_selected_snapshot_to_editor())
        _v6 = style_button(QPushButton('删除快照'))
        _v6.clicked.connect(lambda *_: self.delete_selected_snapshot())
        _v12 = style_button(QPushButton('⭐ 导入高分图 Prompt'))
        _v12.setToolTip('后台扫描历史台账与输出目录 .grade.json 中 4★/5★ 高分图片关联的 Prompt')
        _v12.clicked.connect(lambda *_: self.start_scan_high_scored_prompts())
        for _v1 in (_v8, _v6, _v12):
            keep_button_text_visible(_v1)
            _v10.addWidget(_v1)
        _v11.addLayout(_v10)
        _v14.addWidget(_v13)
        _v5 = QWidget()
        _v3 = QVBoxLayout(_v5)
        _v3.setContentsMargins(0, 4, 0, 0)
        _v3.setSpacing(4)
        self.corpus_title_lbl = QLabel('📚 爆款共性提炼样本池（每段或每行 1 条，建议 3~30 条）')
        self.corpus_title_lbl.setWordWrap(True)
        _v3.addWidget(self.corpus_title_lbl)
        self.corpus_edit = QPlainTextEdit()
        self.corpus_edit.setPlaceholderText('在此粘贴多条 5 星优质出图 Prompt（支持以空行或换行分隔多条，原生支持中英文混合）…\n也可点击上方「⭐ 导入高分图 Prompt」或从主表多选右键一键送入。')
        self.corpus_edit.textChanged.connect(self._update_corpus_count_label)
        _v3.addWidget(self.corpus_edit, stretch=1)
        _v2 = QHBoxLayout()
        _v0 = style_button(QPushButton('+ 加入当前编辑框'))
        _v0.setToolTip('将中间编辑框的当前 Prompt 追加到共性提炼样本池')
        _v0.clicked.connect(lambda *_: self.append_editor_to_corpus())
        _v4 = style_button(QPushButton('清空样本池'))
        _v4.clicked.connect(lambda *_: self.corpus_edit.clear())
        keep_button_text_visible(_v0)
        keep_button_text_visible(_v4)
        _v2.addWidget(_v0)
        _v2.addWidget(_v4)
        _v3.addLayout(_v2)
        _v14.addWidget(_v5)
        _v14.setSizes([340, 420])
        _v7.addWidget(_v14, stretch=1)
        return _v9

    def _build_center_editor_panel(self) -> QWidget:
        _v6 = QWidget()
        _v5 = QVBoxLayout(_v6)
        _v5.setContentsMargins(4, 0, 4, 0)
        _v5.setSpacing(6)
        _v3 = QHBoxLayout()
        _v1 = QLabel('✍️ 主精修编辑器（冲突词红色波浪线 · 冗余/中段稀释橙色波浪线）')
        _v1.setWordWrap(True)
        _v3.addWidget(_v1, stretch=1)
        _v0 = style_button(QPushButton('📋 复制全文'))
        _v0.clicked.connect(lambda *_: copy_text(self.editor.toPlainText(), lambda _t: self._set_status('✓ 已复制当前精修 Prompt 到剪贴板')))
        keep_button_text_visible(_v0)
        _v3.addWidget(_v0)
        _v5.addLayout(_v3)
        self.editor = QPlainTextEdit()
        _v2 = QFont('Microsoft YaHei', 11)
        self.editor.setFont(_v2)
        self.editor.setPlaceholderText('在此输入或粘贴待体检精修的生图/生视频 Prompt（支持 128K+ 超长中英混合描述）…')
        self._highlighter = PromptIssueHighlighter(self.editor.document())
        self.editor.textChanged.connect(lambda: self._debounce.start())
        _v5.addWidget(self.editor, stretch=3)
        self.live_metrics_card = QLabel('')
        self.live_metrics_card.setWordWrap(True)
        self.live_metrics_card.setFrameShape(QFrame.Shape.StyledPanel)
        _v5.addWidget(self.live_metrics_card)
        _v4 = QLabel('🩺 长上下文注意力与冲突体检明细（单击条目定位高亮词）：')
        _v4.setWordWrap(True)
        _v5.addWidget(_v4)
        self.issue_list = QListWidget()
        self.issue_list.setMaximumHeight(210)
        self.issue_list.itemClicked.connect(self._jump_to_issue_span)
        _v5.addWidget(self.issue_list, stretch=1)
        return _v6

    def _build_right_analysis_tabs(self) -> QWidget:
        self.right_tabs = QTabWidget()
        self.right_tabs.addTab(self._build_diff_tab(), '🔍 多版本高亮 Diff 对比')
        self.right_tabs.addTab(self._build_commonality_tab(), '🧬 爆款共性骨架提炼 (双引擎)')
        return self.right_tabs

    @staticmethod
    def _configure_diff_browser(browser: QTextBrowser) -> None:
        browser.setOpenExternalLinks(False)
        browser.setReadOnly(True)
        browser.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        browser.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        browser.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        browser.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        browser.setMinimumWidth(120)
        browser.setMinimumHeight(180)
        browser.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def _build_diff_tab(self) -> QWidget:
        _v7 = QWidget()
        _v3 = QVBoxLayout(_v7)
        _v3.setContentsMargins(6, 6, 6, 6)
        _v3.setSpacing(6)
        _v0 = QHBoxLayout()
        _v0.setSpacing(6)
        self.diff_base_combo = LabeledComboBox([('（尚无快照）', '')], tooltip='选择要作为对比基准的历史版本快照（与左侧当前编辑器实时对比）', category='基准版本')
        self.diff_base_combo.combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.diff_base_combo.combo.setMinimumContentsLength(14)
        self.diff_base_combo.combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.diff_base_combo.currentIndexChanged.connect(lambda _i: self._update_diff_view())
        _v0.addWidget(self.diff_base_combo, stretch=1)
        _v3.addLayout(_v0)
        _v1 = QHBoxLayout()
        _v1.setSpacing(6)
        self.diff_mode_combo = LabeledComboBox([('字符级精细 Diff', 'char'), ('词组级语义 Diff', 'clause')], tooltip='切换字符级精细比对（标点/权重/单复数）或按逗号短语块拆解的视觉元素比对', category='粒度')
        self.diff_mode_combo.currentIndexChanged.connect(lambda _i: self._update_diff_view())
        _v1.addWidget(self.diff_mode_combo)
        self.diff_layout_combo = LabeledComboBox([('合并内联高亮', 'inline'), ('并排双栏对照', 'side_by_side')], tooltip='切换单栏合并内联高亮或左右双栏（基准版 vs 当前版）并排对照', category='视图')
        self.diff_layout_combo.currentIndexChanged.connect(lambda _i: self._update_diff_view())
        _v1.addWidget(self.diff_layout_combo)
        self.diff_sync_scroll_check = QCheckBox('同步滚动')
        self.diff_sync_scroll_check.setChecked(True)
        self.diff_sync_scroll_check.setToolTip('并排双栏模式下按百分比同步联动左右滚动条（取消勾选可左右独立自由滚动）')
        self.diff_sync_scroll_check.setVisible(False)
        _v1.addWidget(self.diff_sync_scroll_check)
        _v1.addStretch(1)
        _v3.addLayout(_v1)
        self.diff_stats_label = QLabel('绿底 = 当前新增内容  |  红底删除线 = 较基准删减内容')
        self.diff_stats_label.setWordWrap(True)
        _v3.addWidget(self.diff_stats_label)
        self.diff_inline_browser = QTextBrowser()
        self._configure_diff_browser(self.diff_inline_browser)
        _v3.addWidget(self.diff_inline_browser, stretch=3)
        self.diff_side_splitter = QSplitter(Qt.Orientation.Horizontal, _v7)
        self.diff_side_splitter.setChildrenCollapsible(False)
        self.diff_side_splitter.setHandleWidth(8)
        self.diff_left_browser = QTextBrowser()
        self.diff_right_browser = QTextBrowser()
        self._configure_diff_browser(self.diff_left_browser)
        self._configure_diff_browser(self.diff_right_browser)
        self.diff_side_splitter.addWidget(self.diff_left_browser)
        self.diff_side_splitter.addWidget(self.diff_right_browser)
        self.diff_side_splitter.setStretchFactor(0, 1)
        self.diff_side_splitter.setStretchFactor(1, 1)
        self.diff_side_splitter.setSizes([250, 250])
        self.diff_side_splitter.setVisible(False)
        _v3.addWidget(self.diff_side_splitter, stretch=3)
        self.diff_left_browser.verticalScrollBar().valueChanged.connect(lambda _v: self._on_side_diff_scroll(self.diff_left_browser, self.diff_right_browser))
        self.diff_right_browser.verticalScrollBar().valueChanged.connect(lambda _v: self._on_side_diff_scroll(self.diff_right_browser, self.diff_left_browser))
        _v2 = QLabel('🧩 差异词组片段拾取（选中某版本好词一键合并回左侧精修框）：')
        _v2.setWordWrap(True)
        _v3.addWidget(_v2)
        self.diff_fragments_list = QListWidget()
        self.diff_fragments_list.setMaximumHeight(140)
        _v3.addWidget(self.diff_fragments_list)
        _v5 = QHBoxLayout()
        _v4 = style_button(QPushButton('⬅ 前置合并到首段 (高注意力区)'))
        _v4.clicked.connect(lambda *_: self.merge_selected_diff_fragment(position='prepend'))
        _v6 = style_button(QPushButton('⬅ 追加合并到末尾'))
        _v6.clicked.connect(lambda *_: self.merge_selected_diff_fragment(position='append'))
        keep_button_text_visible(_v4)
        keep_button_text_visible(_v6)
        _v5.addWidget(_v4)
        _v5.addWidget(_v6)
        _v5.addStretch(1)
        _v3.addLayout(_v5)
        return _v7

    def _build_commonality_tab(self) -> QWidget:
        _v5 = QWidget()
        _v3 = QVBoxLayout(_v5)
        _v3.setContentsMargins(6, 6, 6, 6)
        _v3.setSpacing(6)
        _v6 = QHBoxLayout()
        self.common_ratio_combo = LabeledComboBox([('≥ 50% 样本出现', 0.5), ('≥ 65% 样本出现', 0.65), ('≥ 80% 样本出现', 0.8), ('≥ 35% 样本出现', 0.35)], tooltip='判定某类视觉元素属于跨组稳定高频共性特征的最低出现比例', category='共性阈值')
        _v6.addWidget(self.common_ratio_combo)
        self.use_onnx_check = QCheckBox('多语言 ONNX 语义向量')
        self.use_onnx_check.setToolTip('勾选后优先使用 models/nlp/ 下经 SHA-256 校验的多语言 MiniLM ONNX 模型聚类；未下载时平滑回退内置双语概念 TF-IDF 矩阵（也可勾选自动下载）')
        self.use_onnx_check.setChecked(True)
        _v6.addWidget(self.use_onnx_check)
        self.auto_dl_onnx_check = QCheckBox('缺失自动下载')
        self.auto_dl_onnx_check.setToolTip('勾选后若本地无 models/nlp/ 多语言 ONNX 模型，后台将从锁定 40 位版本源按需下载并校验 SHA-256')
        self.auto_dl_onnx_check.setChecked(False)
        _v6.addWidget(self.auto_dl_onnx_check)
        _v6.addStretch(1)
        _v3.addLayout(_v6)
        _v0 = QHBoxLayout()
        _v0.setSpacing(6)
        self.run_engine_a_btn = style_button(QPushButton('⚡ 离线提炼共性骨架 (引擎A)'), 'primary')
        self.run_engine_a_btn.setToolTip('纯本地离线拆解五大视觉维度，统计高频共性特征并生成《爆款万能填空母版》')
        self.run_engine_a_btn.clicked.connect(lambda *_: self.start_offline_skeleton_extraction())
        self.run_engine_b_btn = style_button(QPushButton('🤖 LLM 深度复盘总结 (引擎B)'))
        self.run_engine_b_btn.setToolTip('可选扩展：将结构化共性特征发给本地 Ollama 或兼容 OpenAI 接口生成深度规律复盘与 3 条变体')
        self.run_engine_b_btn.clicked.connect(lambda *_: self.start_llm_deep_summary())
        for _v2 in (self.run_engine_a_btn, self.run_engine_b_btn):
            keep_button_text_visible(_v2)
            _v0.addWidget(_v2)
        _v0.addStretch(1)
        _v3.addLayout(_v0)
        _v1 = QHBoxLayout()
        _v1.setSpacing(6)
        self.llm_cfg_btn = style_button(QPushButton('⚙ LLM 设置'))
        self.llm_cfg_btn.clicked.connect(lambda *_: self.open_llm_config_dialog())
        self.stop_worker_btn = style_button(QPushButton('⏹ 停止'))
        self.stop_worker_btn.setEnabled(False)
        self.stop_worker_btn.clicked.connect(lambda *_: self.stop_active_workers())
        for _v2 in (self.llm_cfg_btn, self.stop_worker_btn):
            keep_button_text_visible(_v2)
            _v1.addWidget(_v2)
        _v1.addStretch(1)
        _v3.addLayout(_v1)
        _v4 = QLabel('🏆 自动提炼《爆款万能填空母版》（可直接编辑、载入精修或存入模板库）：')
        _v4.setWordWrap(True)
        _v3.addWidget(_v4)
        self.master_template_edit = QPlainTextEdit()
        self.master_template_edit.setMaximumHeight(92)
        self.master_template_edit.setPlaceholderText('点击「⚡ 离线提炼共性骨架 (引擎A)」后，在此自动生成：[共性画风前缀] + {主体与服装变量} + [共性光影材质锚点] + [锁色防变形后缀]')
        _v3.addWidget(self.master_template_edit)
        _v7 = QHBoxLayout()
        _v10 = style_button(QPushButton('⬅ 载入主编辑器'))
        _v10.setToolTip('将《爆款万能填空母版》载入中间主精修编辑器')
        _v10.clicked.connect(lambda *_: self._load_master_template_to_editor())
        _v8 = style_button(QPushButton('📋 复制母版'))
        _v8.setToolTip('复制当前《爆款万能填空母版》到系统剪贴板')
        _v8.clicked.connect(lambda *_: copy_text(self.master_template_edit.toPlainText(), lambda _t: self._set_status('✓ 已复制《爆款万能填空母版》到剪贴板')))
        _v9 = style_button(QPushButton('💾 存入模板库'))
        _v9.setToolTip('自动转换为 {{主体与动作}} 标准变量语法并保存到本软件的提示词模板库')
        _v9.clicked.connect(lambda *_: self.save_master_to_template_store())
        for _v2 in (_v10, _v8, _v9):
            keep_button_text_visible(_v2)
            _v7.addWidget(_v2)
        _v7.addStretch(1)
        _v3.addLayout(_v7)
        self.skeleton_report_browser = QTextBrowser()
        self._configure_diff_browser(self.skeleton_report_browser)
        _v3.addWidget(self.skeleton_report_browser, stretch=2)
        _v11 = QLabel('✨ 引擎 B 优化变体建议（双击直接载入左侧精修编辑器）：')
        _v11.setWordWrap(True)
        _v3.addWidget(_v11)
        self.llm_variants_list = QListWidget()
        self.llm_variants_list.setMaximumHeight(96)
        self.llm_variants_list.itemDoubleClicked.connect(lambda item: self.set_prompt_text(item.data(Qt.ItemDataRole.UserRole) or item.text()))
        _v3.addWidget(self.llm_variants_list)
        return _v5

    def _build_bottom_status_bar(self) -> QHBoxLayout:
        _v0 = QHBoxLayout()
        self.status_label = QLabel('就绪 · 支持中英文混合 128K+ 长上下文体检与离线共性骨架提炼')
        _v0.addWidget(self.status_label, stretch=1)
        self.progress_bar = QProgressBar()
        self.progress_bar.setMaximumWidth(180)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        _v0.addWidget(self.progress_bar)
        return _v0

    def _set_status(self, msg: str) -> None:
        self.status_label.setText(str(msg))

    def apply_always_on_top(self, enabled: bool, *, persist: bool=True) -> None:
        self.always_on_top = bool(enabled)
        self.pin_btn.blockSignals(True)
        self.pin_btn.setChecked(self.always_on_top)
        self.pin_btn.blockSignals(False)
        _v0 = self.isVisible()
        set_always_on_top(self, self.always_on_top)
        if _v0:
            self.show()
        if persist:
            self._cfg_set(PROMPT_LAB_ALWAYS_ON_TOP_KEY, self.always_on_top)
        self.always_on_top_changed.emit(self.always_on_top)

    def set_prompt_text(self, text: str, *, auto_snapshot_if_empty: bool=True) -> None:
        _v0 = str(text or '')
        self.editor.setPlainText(_v0)
        if auto_snapshot_if_empty and _v0.strip() and (not self.snapshots):
            self.save_current_snapshot(label='V1 (初始载入)')
        self._run_live_health_and_diff()
    set_editor_prompt = set_prompt_text

    def load_prompts_for_commonality(self, prompts: list[str]) -> int:
        _v0 = [str(_v1).strip() for _v1 in prompts or [] if str(_v1 or '').strip()]
        if not _v0:
            return 0
        self.corpus_edit.setPlainText('\n\n'.join(_v0))
        if not self.editor.toPlainText().strip():
            self.editor.setPlainText(_v0[0])
        self.right_tabs.setCurrentIndex(1)
        self._set_status(f'已装入 {len(_v0)} 条 Prompt 到共性提炼样本池')
        return len(_v0)

    def collect_corpus_prompts(self) -> list[str]:
        _v5 = self.corpus_edit.toPlainText().strip()
        if not _v5:
            _v2 = self.editor.toPlainText().strip()
            return [_v2] if _v2 else []
        _v1 = [_v0.strip() for _v0 in _v5.split('\n\n') if _v0.strip()]
        if len(_v1) >= 2:
            return _v1
        _v3 = [_v4.strip() for _v4 in _v5.splitlines() if _v4.strip()]
        return _v3

    def _update_corpus_count_label(self) -> None:
        _v0 = len(self.collect_corpus_prompts()) if self.corpus_edit.toPlainText().strip() else 0
        self.corpus_title_lbl.setText(f'📚 爆款共性提炼样本池（当前 {_v0} 条样本，建议 3~30 条）')

    def append_editor_to_corpus(self) -> None:
        _v0 = self.editor.toPlainText().strip()
        if not _v0:
            self._set_status('主编辑器为空，请先输入 Prompt')
            return
        _v1 = self.corpus_edit.toPlainText().strip()
        self.corpus_edit.setPlainText(f'{_v1}\n\n{_v0}' if _v1 else _v0)
        self._set_status('✓ 已将当前编辑器 Prompt 追加至共性样本池')

    def _on_context_preset_changed(self, *_args) -> None:
        _v0 = str(self.context_combo.currentData() or pa.DEFAULT_CONTEXT_PRESET)
        self.custom_token_spin.setVisible(_v0 == 'custom')
        self._cfg_set('prompt_lab.context_preset', _v0)
        self._run_live_health_and_diff()

    def clean_editor_single_line(self) -> str:
        _v1 = self.editor.toPlainText()
        _v0 = pa.clean_prompt_single_line(_v1)
        if _v0 != _v1:
            self.editor.setPlainText(_v0)
            self._run_live_health_and_diff()
            self._set_status('🧹 已一键清理换行符、空括号与隐藏乱码字符，合并为安全单行')
        else:
            self._set_status('✓ 当前 Prompt 格式已非常干净，无需清理')
        return _v0

    def _run_live_health_and_diff(self) -> None:
        _v11 = self.editor.toPlainText()
        _v7 = str(self.context_combo.currentData() or pa.DEFAULT_CONTEXT_PRESET)
        _v1 = int(self.custom_token_spin.value()) if _v7 == 'custom' else None
        if _v1 is not None:
            self._cfg_set('prompt_lab.custom_max_tokens', _v1)
        _v2 = pa.DEFAULT_CONTEXT_PRESET if _v7 == 'custom' else _v7
        _v8 = pa.analyze_prompt_health(_v11, context_preset=_v2, custom_max_tokens=_v1)
        self._last_health = _v8
        self._highlighter.set_issue_spans(_v8['issue_spans'])
        _v4 = _v8['metrics']
        _v0 = _v8['attention_zone']
        self.live_metrics_card.setText(f"{_v8['summary_badge']}    |    总字符: {_v4['char_count']} (汉字 {_v4['cjk_chars']} / 英文词 {_v4['latin_words']})    |    词组数: {_v4['word_phrase_count']}    |    视觉短语块: {_v4['clause_count']}\n估算 Token: ~{_v4['estimated_tokens']} / {_v4['max_context_tokens']:,} （模型占比 {_v4['context_usage_pct']:.3f}%）    |    注意力诊断: {_v0['diagnosis']}")
        self.issue_list.clear()
        for _v10 in _v8['issue_spans']:
            _v9 = _v10['severity']
            _v6 = '🔴 [指令冲突]' if _v10['kind'] == 'conflict' else '🟠 [重复短语]' if _v10['kind'] == 'duplicate' else '🟡 [中段埋没]' if _v10['kind'] == 'attention_buried' else '🧹 [格式卫生]'
            _v3 = QListWidgetItem(f"{_v6} {_v10['message']}")
            _v3.setData(Qt.ItemDataRole.UserRole, (_v10['start'], _v10['end']))
            if _v10.get('suggestion'):
                _v3.setToolTip(f"优化建议：{_v10['suggestion']}")
            if _v9 == 'critical':
                _v3.setForeground(QColor('#e53935'))
            elif _v9 == 'warning':
                _v3.setForeground(QColor('#ef6c00'))
            self.issue_list.addItem(_v3)
        if self.issue_list.count() == 0 and _v11.strip():
            _v5 = QListWidgetItem('🟢 未检测到矛盾视觉词对、重复冗余短语、多余换行或长文主体埋没问题')
            _v5.setForeground(QColor('#2e7d32'))
            self.issue_list.addItem(_v5)
        self._update_diff_view()

    def _jump_to_issue_span(self, item: QListWidgetItem) -> None:
        _v4 = item.data(Qt.ItemDataRole.UserRole)
        if not (isinstance(_v4, tuple) and len(_v4) == 2):
            return
        _v3, _v2 = (int(_v4[0]), int(_v4[1]))
        _v1 = len(self.editor.toPlainText())
        _v3 = max(0, min(_v1, _v3))
        _v2 = max(_v3, min(_v1, _v2))
        _v0 = self.editor.textCursor()
        _v0.setPosition(_v3)
        _v0.setPosition(_v2, QTextCursor.MoveMode.KeepAnchor)
        self.editor.setTextCursor(_v0)
        self.editor.setFocus()

    def save_current_snapshot(self, label: str='') -> pa.PromptSnapshot | None:
        _v3 = self.editor.toPlainText().strip()
        if not _v3:
            self._set_status('编辑器内容为空，无法保存版本快照')
            return None
        _v0 = len(self.snapshots) + 1
        _v2 = label or f'V{_v0}'
        _v1 = pa.PromptSnapshot(version_id=f'v{_v0}_{int(pa.time.time() * 1000) % 100000}', label=_v2, text=_v3, source='editor')
        self.snapshots.append(_v1)
        pa.save_prompt_snapshots(self._snapshots_path, self.snapshots)
        self._refresh_snapshot_views(select_index=len(self.snapshots) - 1)
        self._set_status(f'📸 已保存快照 {_v2}（共 {len(self.snapshots)} 个历史版本）')
        return _v1

    def _refresh_snapshot_views(self, select_index: int=-1) -> None:
        self.snapshot_list.blockSignals(True)
        self.snapshot_list.clear()
        _v4: list[tuple[str, int]] = []
        for _v6, _v10 in enumerate(self.snapshots):
            _v9 = _v10.text.replace('\n', ' ')
            if len(_v9) > 36:
                _v9 = _v9[:33] + '…'
            _v11 = f" {'★' * _v10.rating}" if _v10.rating > 0 else ''
            _v12 = f'{_v10.label}{_v11} · {_v9}'
            _v8 = QListWidgetItem(_v12)
            _v8.setToolTip(_v10.text)
            self.snapshot_list.addItem(_v8)
            _v4.append((f'{_v10.label}{_v11} ({len(_v10.text)}字)', _v6))
        self.snapshot_list.blockSignals(False)
        self.snap_title_lbl.setText(f'🕒 版本快照时间轴（共 {len(self.snapshots)} 个版本）')
        _v2 = self.diff_base_combo.combo
        _v2.blockSignals(True)
        _v2.clear()
        if _v4:
            self.diff_base_combo._labels = [_v7 for _v7, _v1 in _v4]
            self.diff_base_combo._values = [_v13 for _v0, _v13 in _v4]
            for _v7, _v13 in _v4:
                _v2.addItem(f'基准版本：{_v7}', _v13)
            _v3 = select_index if 0 <= select_index < len(_v4) else max(0, len(_v4) - 1)
            _v2.setCurrentIndex(_v3)
            self.snapshot_list.setCurrentRow(_v3)
        else:
            _v5 = '（尚无历史快照，点 Ctrl+S 保存 V1）'
            self.diff_base_combo._labels = [_v5]
            self.diff_base_combo._values = [-1]
            _v2.addItem(f'基准版本：{_v5}', -1)
        _v2.blockSignals(False)
        self._update_diff_view()

    def _on_snapshot_row_selected(self, row: int) -> None:
        if 0 <= row < self.diff_base_combo.combo.count():
            self.diff_base_combo.combo.setCurrentIndex(row)

    def load_selected_snapshot_to_editor(self) -> None:
        _v0 = self.snapshot_list.currentRow()
        if 0 <= _v0 < len(self.snapshots):
            _v1 = self.snapshots[_v0]
            self.editor.setPlainText(_v1.text)
            self._set_status(f'已将快照 {_v1.label} 载入主编辑器')

    def delete_selected_snapshot(self) -> None:
        _v1 = self.snapshot_list.currentRow()
        if not 0 <= _v1 < len(self.snapshots):
            return
        _v0 = self.snapshots.pop(_v1)
        pa.save_prompt_snapshots(self._snapshots_path, self.snapshots)
        self._refresh_snapshot_views(select_index=min(_v1, len(self.snapshots) - 1))
        self._set_status(f'已删除快照 {_v0.label}')

    def _on_side_diff_scroll(self, src_browser: QTextBrowser, dst_browser: QTextBrowser) -> None:
        if self._syncing_diff_scroll:
            return
        if not getattr(self, 'diff_sync_scroll_check', None):
            return
        if not self.diff_sync_scroll_check.isChecked():
            return
        _v3 = src_browser.verticalScrollBar()
        _v0 = dst_browser.verticalScrollBar()
        _v4 = _v3.maximum()
        _v1 = _v0.maximum()
        if _v4 <= 0 or _v1 <= 0:
            return
        _v2 = max(0.0, min(1.0, float(_v3.value()) / float(_v4)))
        _v5 = int(round(_v2 * _v1))
        self._syncing_diff_scroll = True
        try:
            if _v0.value() != _v5:
                _v0.setValue(_v5)
        finally:
            self._syncing_diff_scroll = False

    @staticmethod
    def _capture_scroll_ratio(browser: QTextBrowser) -> tuple[int, float]:
        _v1 = browser.verticalScrollBar()
        _v0 = _v1.maximum()
        _v2 = _v1.value()
        return (_v2, float(_v2) / float(_v0) if _v0 > 0 else 0.0)

    @staticmethod
    def _restore_scroll_ratio(browser: QTextBrowser, saved: tuple[int, float]) -> None:
        _v2, _v1 = saved
        _v3 = browser.verticalScrollBar()
        _v0 = _v3.maximum()
        if _v0 <= 0:
            return
        if _v1 > 0.0:
            _v3.setValue(min(_v0, int(round(_v1 * _v0))))
        elif _v2 > 0:
            _v3.setValue(min(_v0, _v2))

    def _update_diff_view(self, *, force: bool=False) -> None:
        _v3 = self.editor.toPlainText()
        _v10 = self.diff_base_combo.currentData()
        _v14 = str(self.diff_layout_combo.currentData() or 'inline')
        _v12 = _v14 == 'side_by_side'
        self.diff_inline_browser.setVisible(not _v12)
        self.diff_side_splitter.setVisible(_v12)
        self.diff_sync_scroll_check.setVisible(_v12)
        _v16 = self.diff_side_splitter.parentWidget()
        if _v12 and _v16 is not None and (_v16.layout() is not None):
            _v16.layout().activate()
        if _v12 and min(self.diff_side_splitter.sizes() or [0, 0]) < 40:
            _v9 = max(160, self.diff_side_splitter.width() // 2)
            self.diff_side_splitter.setSizes([_v9, _v9])
        if not isinstance(_v10, int) or not 0 <= _v10 < len(self.snapshots):
            self._last_diff_render_key = None
            _v7 = "<p style='color:#6e7781;'>提示：点击顶部「📸 保存版本快照 (Ctrl+S)」保存 V1 后，修改左侧 Prompt 即可实时查看绿增/红删高精度 Diff 高亮对比。</p>"
            self.diff_inline_browser.setHtml(_v7)
            self.diff_left_browser.setHtml(_v7)
            self.diff_right_browser.setHtml(_v7)
            self.diff_fragments_list.clear()
            return
        _v2 = self.snapshots[_v10]
        _v8 = str(self.diff_mode_combo.currentData() or 'char')
        _v4 = self._is_dark_theme()
        _v18 = (_v10, _v2.version_id, _v2.text, _v3, _v8, _v14, _v4)
        if not force and _v18 == self._last_diff_render_key:
            return
        _v20 = _v10 == self._last_diff_snap_idx
        _v11 = self._capture_scroll_ratio(self.diff_inline_browser) if _v20 else (0, 0.0)
        _v15 = self._capture_scroll_ratio(self.diff_left_browser) if _v20 else (0, 0.0)
        _v19 = self._capture_scroll_ratio(self.diff_right_browser) if _v20 else (0, 0.0)
        _v6 = pa.PromptDiffEngine.compare(_v2.text, _v3, mode=_v8, dark_mode=_v4)
        self._last_diff = _v6
        self._last_diff_render_key = _v18
        self._last_diff_snap_idx = _v10
        self._syncing_diff_scroll = True
        try:
            if _v12:
                self.diff_left_browser.setHtml(f'<h4>基准：{pa.html.escape(_v2.label)}</h4>' + _v6['left_html'])
                self.diff_right_browser.setHtml('<h4>当前编辑器版本</h4>' + _v6['right_html'])
                self._restore_scroll_ratio(self.diff_left_browser, _v15)
                self._restore_scroll_ratio(self.diff_right_browser, _v19)
            else:
                self.diff_inline_browser.setHtml(_v6['inline_html'])
                self._restore_scroll_ratio(self.diff_inline_browser, _v11)
        finally:
            self._syncing_diff_scroll = False
        _v21 = _v6['similarity_ratio'] * 100.0
        if _v8 == 'clause':
            _v0 = len(_v6.get('added_clauses') or [])
            _v5 = len(_v6.get('removed_clauses') or [])
            self.diff_stats_label.setText(f'对比 {_v2.label} → 当前  |  相似度 {_v21:.1f}%  |  🟢 新增词组 +{_v0} 块  |  🔴 删减词组 −{_v5} 块')
        else:
            self.diff_stats_label.setText(f"对比 {_v2.label} → 当前  |  相似度 {_v21:.1f}%  |  🟢 新增 +{_v6['added_chars']} 字符  |  🔴 删减 −{_v6['removed_chars']} 字符")
        self.diff_fragments_list.clear()
        for _v17 in _v6.get('removed_fragments') or []:
            if len(_v17.strip()) < 2:
                continue
            _v13 = QListWidgetItem(f'[基准 {_v2.label} 独有好词] {_v17}')
            _v13.setData(Qt.ItemDataRole.UserRole, _v17)
            _v13.setForeground(QColor('#c62828'))
            self.diff_fragments_list.addItem(_v13)
        for _v1 in _v6.get('added_fragments') or []:
            if len(_v1.strip()) < 2:
                continue
            _v13 = QListWidgetItem(f'[当前新增片段] {_v1}')
            _v13.setData(Qt.ItemDataRole.UserRole, _v1)
            _v13.setForeground(QColor('#2e7d32'))
            self.diff_fragments_list.addItem(_v13)

    def merge_selected_diff_fragment(self, *, position: str='append') -> None:
        _v1 = self.diff_fragments_list.currentItem()
        if _v1 is None:
            self._set_status('请先在上方差异词组列表中单击选中要合并的词组片段')
            return
        _v0 = str(_v1.data(Qt.ItemDataRole.UserRole) or '').strip()
        if not _v0:
            return
        _v2 = pa.merge_fragment_into_prompt(self.editor.toPlainText(), _v0, position=position)
        self.editor.setPlainText(_v2)
        self._run_live_health_and_diff()
        _v3 = '首段高注意力区' if position == 'prepend' else '末尾'
        self._set_status(f'✓ 已将词组「{_v0[:28]}」智能去重合并至当前 Prompt {_v3}')

    def _set_busy(self, busy: bool, msg: str='') -> None:
        self.run_engine_a_btn.setEnabled(not busy)
        self.run_engine_b_btn.setEnabled(not busy)
        self.stop_worker_btn.setEnabled(busy)
        self.progress_bar.setVisible(busy)
        if busy:
            self.progress_bar.setRange(0, 0)
            if msg:
                self._set_status(msg)
        else:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(100)

    def stop_active_workers(self) -> None:
        for _v0 in (self._scan_worker, self._skeleton_worker, self._llm_worker):
            if _v0 is not None and _v0.isRunning():
                _v0.request_cancel()
        self._set_status('正在停止后台分析任务…')

    def start_scan_high_scored_prompts(self) -> bool:
        if self._scan_worker is not None and self._scan_worker.isRunning():
            return False
        _v4 = []
        _v3: list[Path] = []
        if self.ctx is not None:
            _v1 = getattr(self.ctx, 'ledger', None)
            if _v1 is not None:
                _v4 = _v1.all()
            _v2 = str(self._cfg_get('general.output_dir', '') or '').strip()
            if _v2 and Path(_v2).is_dir():
                _v3.append(Path(_v2))
            _v0 = getattr(self.ctx, 'engine', None)
            if _v0 is not None and hasattr(_v0, 'output_root'):
                try:
                    _v3.append(Path(_v0.output_root()))
                except Exception:
                    pass
        self._set_busy(True, '正在后台扫描台账与 .grade.json 高星优质图片关联的 Prompt…')
        _v5 = HistoryPromptScanWorker(_v4, _v3, parent=self)
        _v5.scan_finished.connect(self._on_scan_high_scored_done)
        self._scan_worker = _v5
        _v5.start()
        return True

    def _on_scan_high_scored_done(self, items: list, err: str) -> None:
        self._set_busy(False)
        if err:
            self._set_status(f'✗ 扫描高分历史 Prompt 失败：{err}')
            return
        if not items:
            self._set_status('未在历史台账或 .grade.json 中找到 4★/5★ 或高质检分图片关联的 Prompt')
            return
        _v3 = [_v2['prompt'] for _v2 in items]
        self.load_prompts_for_commonality(_v3)
        _v1 = {_v4.text.strip() for _v4 in self.snapshots}
        _v0 = 0
        for _v2 in items[:5]:
            if _v2['prompt'].strip() not in _v1:
                _v1.add(_v2['prompt'].strip())
                self.snapshots.append(pa.PromptSnapshot(version_id=f'hi_{len(self.snapshots) + 1}', label=f'高分样本#{len(self.snapshots) + 1}', text=_v2['prompt'], source=str(_v2.get('source') or 'grade'), rating=int(_v2.get('rating') or 5)))
                _v0 += 1
        if _v0:
            pa.save_prompt_snapshots(self._snapshots_path, self.snapshots)
            self._refresh_snapshot_views()
        self._set_status(f'⭐ 已自动导入 {len(_v3)} 条高星优质 Prompt 到共性提炼样本池（同步新增 {_v0} 个快照）')

    def start_offline_skeleton_extraction(self) -> bool:
        if self._skeleton_worker is not None and self._skeleton_worker.isRunning():
            return False
        _v1 = self.collect_corpus_prompts()
        if not _v1:
            QMessageBox.information(self, '样本池为空', '请先在左下角「爆款共性提炼样本池」粘贴 2~30 条优质 Prompt，或点击「⭐ 导入高分图 Prompt」。')
            return False
        _v0 = float(self.common_ratio_combo.currentData() or 0.5)
        self._set_busy(True, f'正在对 {len(_v1)} 条优质 Prompt 执行五维语义聚类与共性骨架提炼…')
        _v2 = CommonSkeletonWorker(_v1, min_common_ratio=_v0, models_dir=resolve_nlp_models_dir(self.ctx), use_onnx=self.use_onnx_check.isChecked(), auto_download_onnx=self.auto_dl_onnx_check.isChecked(), parent=self)
        _v2.status_updated.connect(self._set_status)
        _v2.skeleton_finished.connect(self._on_skeleton_finished)
        self._skeleton_worker = _v2
        _v2.start()
        return True

    def _on_skeleton_finished(self, res: dict, err: str) -> None:
        self._set_busy(False)
        if err:
            self._set_status(f'✗ 离线共性骨架提炼失败：{err}')
            QMessageBox.warning(self, '共性提炼失败', err)
            return
        if res.get('cancelled'):
            self._set_status('已取消共性骨架提炼')
            return
        self._last_skeleton = res
        self.master_template_edit.setPlainText(res.get('master_template', ''))
        self.skeleton_report_browser.setMarkdown(res.get('markdown_report', ''))
        self._set_status(f"✓ 离线提炼完成（引擎：{res.get('backend_used')}）：从 {res.get('total_prompts')} 条样本中提取出 {len(res.get('common_features') or [])} 项高频共性锚点并生成填空母版")

    def _current_llm_config(self) -> pa.LlmEndpointConfig:
        return pa.LlmEndpointConfig(provider=str(self._cfg_get('prompt_lab.llm_provider', 'ollama') or 'ollama'), base_url=str(self._cfg_get('prompt_lab.llm_base_url', 'http://127.0.0.1:11434') or 'http://127.0.0.1:11434'), model=str(self._cfg_get('prompt_lab.llm_model', 'qwen2.5:7b') or 'qwen2.5:7b'), api_key=self._session_api_key, timeout_sec=float(self._cfg_get('prompt_lab.llm_timeout_sec', 45.0) or 45.0))

    def open_llm_config_dialog(self) -> bool:
        _v1 = LlmEndpointConfigDialog(self._current_llm_config(), parent=self)
        if _v1.exec() == QDialog.DialogCode.Accepted:
            _v0 = _v1.result_config()
            self._cfg_set('prompt_lab.llm_provider', _v0.provider)
            self._cfg_set('prompt_lab.llm_base_url', _v0.base_url)
            self._cfg_set('prompt_lab.llm_model', _v0.model)
            self._cfg_set('prompt_lab.llm_timeout_sec', _v0.timeout_sec)
            self._session_api_key = _v0.api_key
            self._set_status(f'✓ 已更新引擎 B 大模型配置：{_v0.provider} ({_v0.model})')
            return True
        return False

    def start_llm_deep_summary(self) -> bool:
        if self._llm_worker is not None and self._llm_worker.isRunning():
            return False
        _v2 = self.collect_corpus_prompts()
        if not _v2:
            QMessageBox.information(self, '样本池为空', '请先在左下角装入待总结的优质 Prompt 样本。')
            return False
        _v3 = self._last_skeleton
        if not _v3 or _v3.get('total_prompts') != len(_v2):
            _v3 = pa.extract_common_skeleton_offline(_v2, min_common_ratio=float(self.common_ratio_combo.currentData() or 0.5), use_onnx=False)
            self._last_skeleton = _v3
            if not self.master_template_edit.toPlainText().strip():
                self.master_template_edit.setPlainText(_v3.get('master_template', ''))
        _v1 = self._current_llm_config()
        _v0 = self._cfg_get('general.ssrf_allowlist', []) or []
        self._set_busy(True, f'正在请求大模型 ({_v1.model} @ {_v1.base_url}) 生成深度规律复盘与 3 条优化变体…')
        _v4 = LlmSummaryWorker(_v2, _v3, _v1, ssrf_allowlist=_v0, parent=self)
        _v4.llm_finished.connect(self._on_llm_finished)
        self._llm_worker = _v4
        _v4.start()
        return True

    def _on_llm_finished(self, res: dict, err: str) -> None:
        self._set_busy(False)
        if err:
            self._set_status(f'✗ LLM 总结未连通：{err}')
            QMessageBox.warning(self, '大模型接口调用提示', f'{err}\n\n提示：您可点击「⚙ LLM 设置」检查本地 Ollama (127.0.0.1:11434) 是否已启动；未配置大模型时，上方的「⚡ 离线提炼共性骨架 (引擎A)」依然 100% 独立可用。')
            return
        if res.get('cancelled'):
            self._set_status('已取消大模型深度总结')
            return
        self._last_llm_result = res
        _v0 = (self._last_skeleton.get('markdown_report', '') + '\n\n---\n\n' if self._last_skeleton.get('markdown_report') else '') + f"### 🤖 大模型深度复盘报告（`{res.get('model')}`）\n\n{res.get('report_markdown', '')}"
        self.skeleton_report_browser.setMarkdown(_v0)
        self.llm_variants_list.clear()
        for _v1, _v3 in enumerate(res.get('variants') or [], start=1):
            _v2 = QListWidgetItem(f'变体 {_v1}：{_v3}')
            _v2.setData(Qt.ItemDataRole.UserRole, _v3)
            _v2.setToolTip('双击直接将此优化变体载入左侧主精修编辑器')
            self.llm_variants_list.addItem(_v2)
        self._set_status(f'✓ 大模型深度复盘完成（提取出 {self.llm_variants_list.count()} 条优化变体建议）')

    def _load_master_template_to_editor(self) -> None:
        _v0 = self.master_template_edit.toPlainText().strip()
        if not _v0:
            self._set_status('请先点击「⚡ 离线提炼共性骨架」生成填空母版')
            return
        self.editor.setPlainText(_v0)
        self._set_status('✓ 已将《爆款万能填空母版》载入左侧主精修编辑器')

    def save_master_to_template_store(self, template_name: str | None=None) -> bool:
        _v3 = self._last_skeleton.get('template_store_syntax') or self.master_template_edit.toPlainText().strip()
        if not _v3:
            QMessageBox.information(self, '无母版内容', '请先提炼生成万能填空母版后再保存。')
            return False
        if template_name is None:
            _v1, _v2 = QInputDialog.getText(self, '存入软件提示词模板库', '请输入模板名称（可在批量刷图页点击「套用模板」直接弹窗填空调用）：', text='爆款共性提炼母版')
            if not _v2 or not str(_v1).strip():
                return False
            _v0 = str(_v1).strip()
        else:
            _v0 = str(template_name).strip()
            if not _v0:
                return False
        from flow_studio.common.prompt_templates import TemplateStore
        from flow_studio.ui.ui_prompt_templates import open_template_store
        if self.ctx is not None and hasattr(self.ctx, 'dirs'):
            _v4 = open_template_store(self.ctx)
        else:
            _v4 = TemplateStore(Path(tempfile.gettempdir()) / 'prompt_templates.json')
        _v4.upsert_template(name=_v0, category='爆款共性提炼', body=_v3)
        self._set_status(f'💾 已存入软件提示词模板库：「{_v0}」')
        return True

    def _emit_apply_prompt(self, *, as_new_row: bool) -> None:
        _v1 = self.editor.toPlainText().strip()
        if not _v1:
            self._set_status('主编辑器为空，请先输入或精修 Prompt')
            return
        self.prompt_applied.emit(_v1, bool(as_new_row))
        if callable(self.on_apply_prompt):
            self.on_apply_prompt(_v1, bool(as_new_row))
        _v0 = '新增为批量表任务行' if as_new_row else '回写至批量表当前选中行'
        self._set_status(f'📤 已将精修 Prompt {_v0}')

    def closeEvent(self, event) -> None:
        for _v0 in (self._scan_worker, self._skeleton_worker, self._llm_worker):
            if _v0 is not None and _v0.isRunning():
                _v0.request_cancel()
                _v0.wait(1200)
        super().closeEvent(event)
