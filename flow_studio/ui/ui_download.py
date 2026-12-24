#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import glob
import time
from pathlib import Path
import qtawesome as qta
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget
from flow_studio.services.drive_download import classify_link
from flow_studio.services.video_downloader import RESOLUTION_OPTIONS, domain_summary, download_filename_stem, group_key, is_playlist_url, normalize_resolution, normalize_url, resolution_label, sequence_name, site_info, strip_playlist
from flow_studio.ui.ui_drop import enable_drop
from flow_studio.ui.ui_widgets import TRANSCRIBE_LOCK, PersistentSplitter, WrapLabel, safe_emit
_STATUS_TEXT = {'waiting': '等待', 'downloading': '下载中', 'done': '完成 ✓', 'failed': '失败'}
_NON_MEDIA_SUFFIXES = {'.part', '.srt', '.vtt', '.ass', '.lrc'}

def _artifact_paths(out_dir: Path, stem: str) -> list[Path]:
    if not out_dir.is_dir():
        return []
    _v0 = glob.escape(stem)
    _v2 = list(out_dir.glob(_v0 + '.*'))
    _v2 += list(out_dir.glob(_v0 + '-*.*'))
    return [_v1 for _v1 in _v2 if _v1.is_file() and _v1.suffix.lower() not in _NON_MEDIA_SUFFIXES]

def snapshot_artifacts(out_dir: Path, stem: str) -> dict:
    _v1 = {}
    for _v0 in _artifact_paths(out_dir, stem):
        _v2 = _v0.stat()
        _v1[str(_v0)] = (_v2.st_size, _v2.st_mtime)
    return _v1

def verify_download_artifact(out_dir: Path, stem: str, before: dict) -> Path | None:
    _v0 = []
    for _v2 in _artifact_paths(out_dir, stem):
        _v3 = _v2.stat()
        if _v3.st_size <= 0:
            continue
        _v1 = before.get(str(_v2))
        if _v1 is None or _v1 != (_v3.st_size, _v3.st_mtime):
            _v0.append((_v3.st_mtime, _v2))
    if not _v0:
        return None
    return max(_v0)[1]

def _unique_download_stem(out_dir: Path, stem: str) -> str:
    from flow_studio.common.output_naming import unique_stem
    _v1 = unique_stem(out_dir, stem)
    if len(_v1) <= 60:
        return _v1
    for _v2 in range(1, 10000):
        _v3 = f'({_v2})'
        _v0 = stem[:60 - len(_v3)].rstrip(' .') + _v3
        if unique_stem(out_dir, _v0) == _v0:
            return _v0
    return _v1[:60]

class _CardLabel(QLabel):

    def __init__(self, panel, item, text):
        super().__init__(text)
        self._panel = panel
        self._item = item
        self.setWordWrap(True)
        self.setFixedWidth(252)
        self.setMinimumHeight(44)
        self.setToolTip(item['url'] + '\n右键：复制链接/重命名/下载/删除等')

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            _v0 = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            self._panel._select_card(self._item['url'], _v0)
        super().mousePressEvent(event)

    def contextMenuEvent(self, event):
        self._panel._card_context_menu(self._item, event.globalPos())

class DownloadPanel(QWidget):
    _progress_sig = Signal(str, float)
    _progress_uid_sig = Signal(int, str, float)
    _line_sig = Signal(str)
    _done_sig = Signal(str, object)
    _done_uid_sig = Signal(int, str, object)
    _launch_done_sig = Signal(int, str, object)
    _install_done_sig = Signal(object)
    _transcript_sig = Signal(str, str, str)

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._init_ui(ctx, parent)

    def _init_ui(self, ctx, parent=None):
        self.items: list[dict] = []
        self._uid_seq = 0
        self._current_uid = 0
        self._theme_id = str(ctx.config.get('general.theme', 'pastel') or 'pastel')
        self._job = None
        self._current: dict | None = None
        self._flash_key = ''
        self._selected: set[str] = set()
        self._card_labels: dict[str, _CardLabel] = {}
        self._card_rendered: dict[str, tuple[str, str]] = {}
        self._cards_signature: tuple | None = None
        self._progress_sig.connect(self._on_progress)
        self._progress_uid_sig.connect(lambda uid, u, p: self._on_progress(u, p, job_uid=uid))
        self._line_sig.connect(self._on_download_line)
        self._done_sig.connect(self._on_done)
        self._done_uid_sig.connect(lambda uid, u, rc: self._on_done(u, rc, job_uid=uid))
        self._launch_done_sig.connect(self._on_launch_done)
        self._install_done_sig.connect(self._on_install_done)
        self._transcript_sig.connect(self._on_transcript_status)
        self._installing = False
        self._cancelled_urls: set[str] = set()
        self._cancelled_uids: set[int] = set()
        self._retry_timer = QTimer(self)
        self._retry_timer.setSingleShot(True)
        self._retry_timer.timeout.connect(self._on_retry_timer)
        self._retry_url = ''
        self._retry_uid = 0
        self._direct_cancel = None
        self._build()
        self._refresh()

    def _alloc_uid(self) -> int:
        self._uid_seq += 1
        return self._uid_seq

    def sync_from_config(self) -> None:
        from PySide6.QtCore import QSignalBlocker
        _v0 = self.ctx.config
        if hasattr(self, 'resolution_combo'):
            _v2 = normalize_resolution(_v0.get('downloader.resolution', 'best'))
            with QSignalBlocker(self.resolution_combo), QSignalBlocker(self.resolution_combo.combo):
                self.resolution_combo.set_value(_v2)
        if hasattr(self, 'subtitles_check'):
            with QSignalBlocker(self.subtitles_check):
                self.subtitles_check.setChecked(bool(_v0.get('downloader.youtube_subtitles', False)))
        if hasattr(self, 'cookies_check'):
            with QSignalBlocker(self.cookies_check):
                self.cookies_check.setChecked(bool(_v0.get('downloader.cookies_from_browser', False)))
        if hasattr(self, 'transcribe_check'):
            with QSignalBlocker(self.transcribe_check):
                self.transcribe_check.setChecked(bool(_v0.get('downloader.auto_transcribe', False)))
        if hasattr(self, 'transcribe_model'):
            _v1 = str(_v0.get('downloader.transcribe_model', 'small') or 'small')
            with QSignalBlocker(self.transcribe_model), QSignalBlocker(self.transcribe_model.combo):
                self.transcribe_model.set_value(_v1)

    @staticmethod
    def _uniform_buttons(buttons) -> None:
        if not buttons:
            return
        _v1 = max((_v0.sizeHint().width() for _v0 in buttons))
        for _v0 in buttons:
            _v0.setMinimumWidth(_v1)
            _v0.setMinimumHeight(32)

    def _build_link_row(self, paste_layout) -> None:
        from flow_studio.ui.ui_widgets import attach_corner_tool_button, style_button
        attach_corner_tool_button(self.url_edit, 'fa5s.paste', '从剪贴板导入链接（自动识别去重）', self._paste_urls)
        self.clear_btn = style_button(QPushButton(qta.icon('fa5s.eraser'), '清空队列'))
        self.clear_btn.setToolTip('清空队列卡片（下载中保留；历史不清除，同链接仍判重）')
        self.clear_btn.clicked.connect(lambda: self.clear_queue())
        self.clear_history_btn = style_button(QPushButton(qta.icon('fa5s.history'), '清空下载历史'))
        self.clear_history_btn.setToolTip('清空判重台账：清历史后同链接可重新下载，已下载文件不删')
        self.clear_history_btn.clicked.connect(lambda: self.clear_history())

    def _build_download_settings(self, paste_layout) -> None:
        from flow_studio.ui.ui_widgets import LabeledComboBox, section_row, style_button
        _v2, _v6 = section_row('下载设置')
        _v6.addWidget(QLabel('起始序号'))
        self.start_seq = QSpinBox()
        self.start_seq.setRange(1, 99999)
        self.start_seq.setValue(int(self.ctx.config.get('downloader.start_seq', 1)))
        self.start_seq.setToolTip('下载文件按序号命名，从这个数开始')
        self.start_seq.valueChanged.connect(lambda _v: self._renumber())
        _v6.addWidget(self.start_seq)
        self.seq_width = LabeledComboBox([('2位 01', 2), ('3位 001', 3), ('4位 0001', 4)], tooltip='序号位数', category='位数')
        _v3 = self.seq_width.findData(int(self.ctx.config.get('downloader.seq_width', 2)))
        self.seq_width.setCurrentIndex(max(0, _v3))
        self.seq_width.currentIndexChanged.connect(lambda _i: self._renumber())
        _v6.addWidget(self.seq_width)
        self.resolution_combo = LabeledComboBox(RESOLUTION_OPTIONS, tooltip='下载分辨率：自动=最高可用；限高档无该档自动降档并日志说明实际档；仅音频转 mp3', category='分辨率')
        self.resolution_combo.set_value(normalize_resolution(self.ctx.config.get('downloader.resolution', 'best')))
        self.resolution_combo.changed.connect(lambda v: self.ctx.config.set('downloader.resolution', normalize_resolution(v)))
        _v6.addWidget(self.resolution_combo)
        paste_layout.addWidget(_v2)
        _v1 = QHBoxLayout()
        _v1.setSpacing(8)
        _v0 = QLabel('保存到')
        _v0.setFixedWidth(64)
        _v1.addWidget(_v0)
        self.out_dir_edit = QLineEdit(str(self.ctx.config.get('downloader.output_dir', '') or self.ctx.engine.output_root() / '00_reference_videos'))
        self.out_dir_edit.setClearButtonEnabled(True)
        self.out_dir_edit.setMinimumWidth(160)
        self.out_dir_edit.setToolTip('下载保存目录（不存在自动递归创建）')
        _v1.addWidget(self.out_dir_edit, 1)
        _v5 = style_button(QPushButton('选择…'))
        _v5.clicked.connect(self._pick_dir)
        _v1.addWidget(_v5)
        _v4 = style_button(QPushButton(qta.icon('fa5s.folder-open'), '打开文件夹'))
        _v4.clicked.connect(self._open_dir)
        _v1.addWidget(_v4)
        self._uniform_buttons([_v5, _v4])
        paste_layout.addLayout(_v1)

    def _build_download_options(self, paste_layout) -> None:
        from PySide6.QtWidgets import QCheckBox
        from flow_studio.ui.ui_widgets import LabeledComboBox, section_row, style_button
        _v1, _v3 = section_row('下载选项')
        self.subtitles_check = QCheckBox('YouTube 字幕')
        self.subtitles_check.setChecked(bool(self.ctx.config.get('downloader.youtube_subtitles', False)))
        self.subtitles_check.setToolTip('YouTube 链接同时下载中英文字幕并转 srt（同目录）')
        self.subtitles_check.toggled.connect(lambda v: self.ctx.config.set('downloader.youtube_subtitles', bool(v)))
        _v3.addWidget(self.subtitles_check)
        self.cookies_check = QCheckBox('登录态 Cookies')
        self.cookies_check.setChecked(bool(self.ctx.config.get('downloader.cookies_from_browser', False)))
        self.cookies_check.setToolTip('挂载本机 Chrome 登录态下载（年龄/登录限制内容）；下载前请关闭 Chrome 以免 Cookies 库被锁')
        self.cookies_check.toggled.connect(lambda v: self.ctx.config.set('downloader.cookies_from_browser', bool(v)))
        _v3.addWidget(self.cookies_check)
        self.transcribe_check = QCheckBox('下载后转写文案')
        self.transcribe_check.setChecked(bool(self.ctx.config.get('downloader.auto_transcribe', False)))
        self.transcribe_check.setToolTip('WhisperX 提取 Reel 文案（.txt/.srt/.json 同目录）；未装时明确引导安装，不阻塞下载')
        self.transcribe_check.toggled.connect(lambda v: self.ctx.config.set('downloader.auto_transcribe', bool(v)))
        _v3.addWidget(self.transcribe_check)
        paste_layout.addWidget(_v1)
        _v1 = QWidget()
        _v3 = QHBoxLayout(_v1)
        _v3.setContentsMargins(0, 0, 0, 0)
        _v3.setSpacing(8)
        _v0 = QLabel('转写工具')
        _v0.setFixedWidth(64)
        _v0.setStyleSheet('font-weight:bold;')
        _v3.addWidget(_v0)
        self.whisperx_version_label = QLabel('')
        self.whisperx_version_label.setObjectName('muted')
        _v3.addWidget(self.whisperx_version_label)
        self.transcribe_model = LabeledComboBox([(_v2, _v2) for _v2 in ('tiny', 'base', 'small', 'medium', 'large-v3')], tooltip='WhisperX 模型（越大越准越慢，首次下载缓存）', category='转写模型')
        self.transcribe_model.set_value(str(self.ctx.config.get('downloader.transcribe_model', 'small')))
        self.transcribe_model.changed.connect(lambda v: self.ctx.config.set('downloader.transcribe_model', v))
        self.transcribe_model.combo.setFixedWidth(168)
        _v3.addWidget(self.transcribe_model)
        _v3.addStretch()
        self.whisperx_install_btn = style_button(QPushButton(qta.icon('fa5s.download'), '一键安装'))
        self.whisperx_install_btn.setToolTip('子进程 pip install 锁定组合（whisperx + torch 三件套，见 constraints.txt，防库冲突），进度进日志，失败可重试')
        self.whisperx_install_btn.clicked.connect(self.install_whisperx_ui)
        _v3.addWidget(self.whisperx_install_btn)
        self.whisperx_update_btn = style_button(QPushButton('检查更新'))
        self.whisperx_update_btn.setToolTip('查 PyPI 最新版与锁定版对比（不自动升级）')
        self.whisperx_update_btn.clicked.connect(self._check_whisperx_update)
        _v3.addWidget(self.whisperx_update_btn)
        self.whisperx_models_btn = style_button(QPushButton('模型管理'))
        self.whisperx_models_btn.setToolTip('模型列表：大小/已下载状态/一键下载/删除/进度')
        self.whisperx_models_btn.clicked.connect(self._open_model_manager)
        _v3.addWidget(self.whisperx_models_btn)
        self._uniform_buttons([self.whisperx_install_btn, self.whisperx_update_btn, self.whisperx_models_btn])
        self._refresh_whisperx_label()
        paste_layout.addWidget(_v1)

    def _build_download_actions(self, paste_layout) -> None:
        from flow_studio.ui.ui_widgets import style_button
        _v3 = QHBoxLayout()
        _v3.setContentsMargins(0, 0, 0, 0)
        _v3.setSpacing(8)
        self.dl_btn = style_button(QPushButton(qta.icon('fa5s.download'), '开始下载'), 'primary')
        self.dl_btn.setToolTip('逐个下载队列中未完成的链接')
        self.dl_btn.clicked.connect(self._start_download)
        _v1 = self.dl_btn
        self.cancel_btn = style_button(QPushButton(qta.icon('fa5s.stop'), '取消'))
        self.cancel_btn.setToolTip('终止正在进行的下载')
        self.cancel_btn.clicked.connect(self._cancel_download)
        _v0 = self.cancel_btn
        _v4 = style_button(QPushButton(qta.icon('fa5s.sync'), '一键更新 yt-dlp 引擎'))
        _v4.setToolTip('yt-dlp 自更新，平台改版下载失败时先点这个')
        _v4.clicked.connect(self._update_engine)
        _v3.addWidget(_v4)
        _v3.addStretch()
        _v3.addWidget(self.clear_btn)
        _v3.addWidget(self.clear_history_btn)
        _v3.addWidget(_v0)
        _v3.addWidget(_v1)
        for _v2 in (self.dl_btn, self.cancel_btn, _v4, self.clear_btn, self.clear_history_btn):
            _v2.setMinimumHeight(34)
        paste_layout.addLayout(_v3)

    def _build_paste_zone(self):
        from PySide6.QtWidgets import QGroupBox
        from flow_studio.ui.ui_widgets import divider
        _v1 = QGroupBox('1 · 粘贴链接（每行一条，Ctrl+V 自动判重）')
        _v0 = QVBoxLayout(_v1)
        _v0.setSpacing(8)
        self.url_edit = QPlainTextEdit()
        self.url_edit.setPlaceholderText('粘贴链接，或把链接/含链接的 txt 文件直接拖进来')
        self.url_edit.setToolTip('Ctrl+V 粘贴自动识别判重；已下载/队列中已有的重复链接直接提示并跳过')
        self.url_edit.setMinimumHeight(48)
        self.url_edit.installEventFilter(self)
        enable_drop(self.url_edit, {'text', 'url', 'file'}, self._on_drop_urls, extensions={'.txt', '.md'}, hint='松开添加链接', on_reject=lambda msg: QMessageBox.warning(self, '拖拽', msg), viewport=True)
        _v0.addWidget(self.url_edit, 1)
        self._build_link_row(_v0)
        _v0.addWidget(divider())
        self._build_download_settings(_v0)
        self._build_download_options(_v0)
        self.status_label = WrapLabel('')
        self.status_label.setObjectName('muted')
        self.status_label.setWordWrap(True)
        _v0.addWidget(self.status_label)
        _v1.setMinimumHeight(316)
        return _v1

    def _build_cards_zone(self):
        from PySide6.QtWidgets import QGroupBox
        self.cards_scroll = QScrollArea()
        self.cards_scroll.setWidgetResizable(True)
        self.cards_host = QWidget()
        self.cards_grid = QVBoxLayout(self.cards_host)
        self.cards_grid.setContentsMargins(6, 6, 6, 6)
        self.cards_grid.setSpacing(8)
        self.cards_scroll.setWidget(self.cards_host)
        self.cards_scroll.setMinimumHeight(96)
        self.cards_scroll.setToolTip('卡片区独立滚动；拖动上下分隔条可调三区比例')
        _v1 = QGroupBox('2 · 下载队列（卡片右键：复制/重命名/下载/删除）')
        _v0 = QVBoxLayout(_v1)
        _v0.setSpacing(4)
        _v0.addWidget(self.cards_scroll, 1)
        self._build_download_actions(_v0)
        return _v1

    def _build_log_zone(self):
        from PySide6.QtWidgets import QGroupBox
        _v1 = QGroupBox('3 · 日志')
        _v0 = QVBoxLayout(_v1)
        _v0.setSpacing(4)
        self.dl_log = QPlainTextEdit()
        self.dl_log.setReadOnly(True)
        self.dl_log.setMinimumHeight(48)
        from flow_studio.ui.ui_widgets import attach_log_copy_button
        attach_log_copy_button(self.dl_log, self._copy_log)
        _v0.addWidget(self.dl_log, 1)
        _v1.setMinimumHeight(76)
        return _v1

    def _build(self) -> None:
        from flow_studio.ui.ui_widgets import page_layout
        _v2 = page_layout(self)
        _v1 = QLabel('视频素材采集：粘贴 Facebook / YouTube / TikTok / Instagram / X / Bilibili 等链接下载参考视频，可选分辨率，引擎可一键热更新。')
        _v1.setWordWrap(True)
        _v2.addWidget(_v1)
        self.stats_label = WrapLabel('')
        self.stats_label.setWordWrap(True)
        self.stats_label.setStyleSheet('font-weight:bold;')
        self.stats_label.setToolTip('统计行固定显示；下方三区可拖动分隔条调比例，双击恢复默认')
        _v2.addWidget(self.stats_label)
        _v4 = self._build_paste_zone()
        _v0 = self._build_cards_zone()
        _v3 = self._build_log_zone()
        self.splitter = PersistentSplitter(self.ctx.config, 'ui.download_splitter_sizes_v17', [316, 340, 140])
        self.splitter.addWidget(_v4)
        self.splitter.addWidget(_v0)
        self.splitter.addWidget(_v3)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self.splitter.finish()
        _v2.addWidget(self.splitter, 1)
        self.dl_progress = QProgressBar()
        self.dl_progress.setToolTip('总进度（已完成/总数）')
        _v2.addWidget(self.dl_progress)

    def eventFilter(self, obj, event):
        from PySide6.QtCore import QEvent
        if obj is self.url_edit and event.type() == QEvent.Type.KeyPress:
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier and event.key() == Qt.Key.Key_V:
                self._paste_urls()
                return True
        return super().eventFilter(obj, event)

    def _is_duplicate(self, normalized: str) -> str:
        if any((item['url'] == normalized for item in self.items)):
            return 'queue'
        _v0 = self.ctx.transfers.get('download', normalized)
        if _v0 and _v0.get('status') == 'done':
            return 'done'
        return ''

    def add_urls(self, text: str) -> int:
        from flow_studio.ui.ui_interaction import clean_paste_text, is_valid_url
        _v0 = _v2 = _v4 = 0
        _v3 = ''
        _v10 = {_v5['url'] for _v5 in self.items}
        for _v7 in str(text or '').splitlines():
            _v12 = clean_paste_text(_v7)
            if not _v12:
                continue
            if not is_valid_url(_v12):
                _v4 += 1
                continue
            _v6 = classify_link(_v12)
            if _v6 == 'unknown':
                _v4 += 1
                self._log(f'不支持的链接，已跳过：{_v12[:80]}（支持 Facebook/YouTube/TikTok/Instagram/X/Bilibili/Vimeo/Twitch/Reddit 等视频站、Drive 文件、直链文件）')
                continue
            _v8 = normalize_url(_v12) if _v6 == 'video' else _v12
            _v9 = False
            if _v6 == 'video' and is_playlist_url(_v8):
                _v1 = self._confirm_playlist(_v8)
                if _v1 == 'skip':
                    self._log(f'播放列表链接已取消入队：{domain_summary(_v8)}')
                    continue
                if _v1 == 'expand':
                    _v9 = True
                else:
                    _v8 = normalize_url(strip_playlist(_v8))
            _v11 = 'queue' if _v8 in _v10 else self._is_duplicate(_v8)
            if _v11:
                _v2 += 1
                _v3 = _v3 or _v8
                continue
            _v10.add(_v8)
            self.items.append({'url': _v8, 'job_uid': self._alloc_uid(), 'kind': _v6, 'seq': 0, 'status': 'waiting', 'site': site_info(_v8), 'resolution': '', 'playlist_expand': _v9, 'progress': 0.0, 'filename': '', 'started': 0.0})
            _v0 += 1
        if _v2:
            self._flash_key = _v3
            QTimer.singleShot(1600, self, self._clear_flash)
            self._log(f'重复链接已跳过 {_v2} 条（已下载过或队列中已有）')
        if _v4:
            self._log(f'跳过 {_v4} 条非链接文本')
        if _v0:
            self._renumber()
            self._log(f'已添加 {_v0} 个文件，共 {len(self.items)} 个')
            self.status_label.setText(f'已添加 {_v0} 个文件，共 {len(self.items)} 个；按 Ctrl+V 可继续粘贴，或点击「{self._download_button_text()}」')
        elif _v2:
            self.status_label.setText(f'重复链接已跳过 {_v2} 条，未新增文件')
        self._sync_url_edit()
        self._refresh()
        return _v0

    def _confirm_playlist(self, url: str) -> str:
        _v0 = QMessageBox(self)
        _v0.setIcon(QMessageBox.Icon.Question)
        _v0.setWindowTitle('播放列表链接')
        _v0.setText(f"这是 {site_info(url)['name']} 播放列表链接：\n{url}\n\n展开会下载整个列表（可能很多条），确认怎么处理？")
        _v3 = _v0.addButton('只下载当前视频', QMessageBox.ButtonRole.AcceptRole)
        _v2 = _v0.addButton('展开整个播放列表', QMessageBox.ButtonRole.DestructiveRole)
        _v0.addButton('取消', QMessageBox.ButtonRole.RejectRole)
        _v0.setDefaultButton(_v3)
        _v0.exec()
        _v1 = _v0.clickedButton()
        if _v1 is _v2:
            return 'expand'
        if _v1 is _v3:
            return 'single'
        return 'skip'

    def _clear_flash(self) -> None:
        if not self._flash_key:
            return
        self._flash_key = ''
        self._refresh()

    def set_theme(self, theme_id: str) -> None:
        self._theme_id = theme_id
        self._refresh()

    def _sync_url_edit(self) -> None:
        self.url_edit.setPlainText('\n'.join((item['url'] for item in self.items)))

    def _renumber(self) -> None:
        _v2 = self.start_seq.value()
        for _v0, _v1 in enumerate(self.items):
            if _v1['status'] != 'done':
                _v1['seq'] = _v2 + _v0
        self.ctx.config.set('downloader.start_seq', _v2)
        self.ctx.config.set('downloader.seq_width', self.seq_width.currentData())
        self._refresh()

    def _paste_urls(self) -> int:
        from flow_studio.ui.ui_interaction import clipboard_text
        _v1 = clipboard_text()
        _v0 = self.add_urls(_v1)
        if not _v0 and (not self.status_label.text().startswith('重复链接')):
            if 'http' not in _v1:
                self.status_label.setText('剪贴板里没有可识别的视频链接（需 http/https 开头）')
                self._log('剪贴板里没有可识别的视频链接')
        return _v0

    def _on_drop_urls(self, paths: list[str], text: str, _event=None) -> None:
        _v0 = [text] if text.strip() else []
        for _v2 in paths:
            try:
                _v0.append(Path(_v2).read_text(encoding='utf-8-sig', errors='replace'))
            except OSError as _v1:
                QMessageBox.warning(self, '拖拽', f'读取失败：{_v1}')
        self.add_urls('\n'.join(_v0))

    def _confirm_clear(self, title: str, text: str) -> bool:
        return QMessageBox.question(self, title, text, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel) == QMessageBox.StandardButton.Yes

    def clear_queue(self, confirm: bool=True) -> int:
        _v2 = [_v0 for _v0 in self.items if _v0['status'] != 'downloading']
        if not _v2:
            self.status_label.setText('队列已空，无可清空卡片')
            return 0
        if confirm and (not self._confirm_clear('清空队列', f'清空队列 {len(_v2)} 张卡片？下载中的卡片保留。\n下载历史不清除：同链接再次粘贴仍会判重跳过（如需重复下载，请「清空下载历史」）。\n已下载文件不删。')):
            return 0
        _v1 = [_v0 for _v0 in self.items if _v0['status'] == 'downloading']
        self.items = _v1
        self._selected &= {_v0['url'] for _v0 in _v1}
        self._flash_key = ''
        self.url_edit.clear()
        self._sync_url_edit()
        self._renumber()
        self.status_label.setText(f'已清空队列 {len(_v2)} 张卡片（下载历史保留，同链接仍判重）')
        self._log(f'已清空队列 {len(_v2)} 张卡片')
        self._refresh()
        return len(_v2)

    def clear_history(self, confirm: bool=True) -> int:
        _v4 = self.ctx.transfers.count('download')
        _v0 = [_v1 for _v1 in self.items if _v1['status'] == 'done']
        if not _v4 and (not _v0):
            self.status_label.setText('下载历史已空')
            return 0
        if confirm and (not self._confirm_clear('清空下载历史', f'清空下载历史 {_v4} 条？\n清历史后同链接可重新下载（判重台账同步清空，未完成恢复记录一并清除）。\n已下载文件不删；当前队列中已完成卡片将重置为「等待」，可直接重新下载。')):
            return 0
        _v3 = self.ctx.transfers.clear('download')
        for _v2 in _v0:
            _v2['status'] = 'waiting'
            _v2['progress'] = 0.0
        self._flash_key = ''
        self._renumber()
        self.status_label.setText(f'已清空下载历史 {_v3} 条：同链接可重新下载，{len(_v0)} 张已完成卡片已重置为等待（已下载文件未删）')
        self._log(f'已清空下载历史 {_v3} 条，重置已完成卡片 {len(_v0)} 张')
        self._refresh()
        return _v3

    def remove_from_history(self, item: dict) -> bool:
        _v0 = self.ctx.transfers.delete('download', item['url'])
        _v1 = item['status'] == 'done'
        if _v1:
            item['status'] = 'waiting'
            item['progress'] = 0.0
        self._flash_key = ''
        self._renumber()
        self.status_label.setText('已从历史移除：该链接可重新下载（已下载文件未删）' if _v0 or _v1 else '该链接不在下载历史中')
        self._log(f"从历史移除/允许重下载：{item['url'][:80]}")
        self._refresh()
        return _v0

    def _clear(self) -> None:
        self.clear_queue()

    def _refresh_whisperx_label(self, refresh: bool=False) -> None:
        from flow_studio.services.transcriber import PINNED_VERSION, whisperx_status
        _v0 = whisperx_status(refresh=refresh)
        _v2 = _v0['version']
        if _v2 and (not _v0.get('version_ok', True)):
            _v1 = f'已安装 {_v2}，与锁定 {PINNED_VERSION} 不符，点重装拉回组合'
        elif _v2:
            _v1 = f'已安装 {_v2}（锁定 {PINNED_VERSION}）'
        else:
            _v1 = f'未安装（锁定 {PINNED_VERSION}）'
        self.whisperx_version_label.setText(_v1)
        self.whisperx_install_btn.setText('重装' if _v2 else '一键安装')

    def install_whisperx_ui(self) -> None:
        if self._installing:
            self._log('WhisperX 正在安装中，请等进度日志完成')
            return
        self._installing = True
        self.whisperx_install_btn.setEnabled(False)
        _v0 = getattr(self.window(), '_transcribe_window', None)
        if _v0 is not None and hasattr(_v0, 'set_installing'):
            _v0.set_installing(True)
        self._log('开始安装 WhisperX（锁定版本，体积较大请耐心等）…')
        import threading
        from flow_studio.services.transcriber import install_whisperx
        from flow_studio.ui.ui_widgets import safe_emit
        line_sig, done_sig = (self._line_sig, self._install_done_sig)

        def run():
            _v1 = {'ok': False, 'error': '安装异常中断'}
            try:
                _v1 = install_whisperx(on_line=lambda ln: safe_emit(line_sig, ln))
            except Exception as _v0:
                _v1 = {'ok': False, 'error': f'安装失败：{_v0}'}
            finally:
                safe_emit(done_sig, _v1)
        threading.Thread(target=run, daemon=True).start()

    def _on_install_done(self, result) -> None:
        self._installing = False
        _v1 = getattr(self.window(), '_transcribe_window', None)
        if _v1 is not None and hasattr(_v1, 'set_installing'):
            _v1.set_installing(False)
        self.whisperx_install_btn.setEnabled(True)
        self._refresh_whisperx_label(refresh=True)
        _v0 = getattr(self.window(), 'refresh_whisperx_group', None)
        if _v0 is not None:
            _v0(refresh=True)
        if result.get('ok'):
            self._log(f"WhisperX 安装完成：{result['version']}")
            self.status_label.setText(f"WhisperX {result['version']} 已就绪，勾选「下载后转写文案」即可用")
        else:
            self._log(result.get('error', '安装失败'))
            QMessageBox.warning(self, 'WhisperX 安装失败', result.get('error', '安装失败') + '\n\n可点「一键安装 WhisperX」重试；网络/代理问题先检查后重试。')

    def _check_whisperx_update(self) -> None:
        from flow_studio.services.transcriber import check_latest_version
        from flow_studio.ui.ui_widgets import run_in_background
        run_in_background(check_latest_version, self._on_whisperx_update_done)

    def _on_whisperx_update_done(self, result, error) -> None:
        if error is not None or not (result or {}).get('ok'):
            _v0 = (result or {}).get('error', str(error))
            self._log(_v0)
            QMessageBox.information(self, 'WhisperX 更新检查', _v0)
            return
        self._refresh_whisperx_label()
        _v0 = f"已装：{result['installed'] or '未安装'}；锁定：{result['pinned']}；PyPI 最新：{result['latest']}"
        if result['update_available']:
            _v0 += '\n官方有新版，但为防依赖冲突保持锁定版；验证后再升级锁定版本。'
        self._log('WhisperX 更新检查：' + _v0.replace('\n', ' '))
        QMessageBox.information(self, 'WhisperX 更新检查', _v0)

    def _download_button_text(self) -> str:
        return '继续下载' if any((i['status'] == 'done' for i in self.items)) else '开始下载'

    def _start_download(self) -> None:
        _v7 = self.url_edit.toPlainText()
        _v3 = {_v2['url'] for _v2 in self.items}
        _v1 = [_v4 for _v4 in _v7.splitlines() if _v4.strip() and normalize_url(_v4.strip()) not in _v3]
        if _v1:
            self.add_urls('\n'.join(_v1))
        for _v2 in self.items:
            if _v2['status'] == 'failed':
                _v2['status'] = 'waiting'
                _v2['attempts'] = 0
        _v8 = [_v2 for _v2 in self.items if _v2['status'] == 'waiting']
        if not _v8:
            _v5 = '没有待下载的链接：先粘贴链接（Ctrl+V），已完成的不会重复下载'
            self.status_label.setText(_v5)
            self._log(_v5)
            QMessageBox.information(self, '视频采集', _v5)
            return
        try:
            if any((_v2.get('kind', 'video') == 'video' for _v2 in _v8)):
                self.ctx.downloader.yt_dlp()
        except FileNotFoundError as _v0:
            self._log(f'下载失败：{_v0}')
            QMessageBox.warning(self, '引擎缺失', f'{_v0}\n\n放好 yt-dlp.exe 后再点下载；已有引擎下载失败可先点「一键更新 yt-dlp 引擎」。')
            return
        if self._current is not None:
            self.status_label.setText('正在下载中，新增链接已排队')
            return
        self._retry_timer.stop()
        self._retry_url = ''
        _v6 = Path(self.out_dir_edit.text().strip())
        self.ctx.config.set('downloader.output_dir', str(_v6))
        self._log(f'开始下载 {len(_v8)} 个文件，保存到 {_v6}')
        self._next()

    def _find_item(self, url: str, job_uid: int | None=None) -> dict | None:
        if job_uid is not None:
            return next((i for i in self.items if i['url'] == url and i.get('job_uid') == job_uid), None)
        return next((i for i in self.items if i['url'] == url), None)

    @staticmethod
    def _cancel_job_async(job, on_reaped=None) -> None:
        import threading
        if job is None:
            if callable(on_reaped):
                on_reaped()
            return
        done_evt = threading.Event()

        def _reap():
            try:
                job.cancel()
            finally:
                if callable(on_reaped):
                    try:
                        on_reaped()
                    except Exception:
                        pass
                done_evt.set()
        threading.Thread(target=_reap, daemon=True, name='download-cancel').start()
        done_evt.wait(timeout=0.015)

    def _record_transfer_safe(self, url: str, *, status: str, path: str='') -> None:
        try:
            if path:
                self.ctx.transfers.record('download', url, path=path, status=status)
            else:
                self.ctx.transfers.record('download', url, status=status)
        except RuntimeError:
            pass

    def _next(self) -> None:
        if self._current is not None:
            return
        _v3 = next((i for i in self.items if i['status'] == 'waiting'), None)
        if _v3 is None:
            self._current = None
            self._current_uid = 0
            _v0 = sum((1 for i in self.items if i['status'] == 'done'))
            self.status_label.setText(f'下载完成：成功 {_v0}/{len(self.items)} 个')
            self._refresh()
            return
        _v1 = int(_v3.get('job_uid') or self._alloc_uid())
        _v3['job_uid'] = _v1
        self._current = _v3
        self._current_uid = _v1
        _v3['status'] = 'downloading'
        _v3['progress'] = 0.0
        _v3['started'] = time.time()
        _v8 = int(self.seq_width.currentData())
        _v6 = _v3.get('rename') or sequence_name(_v3['seq'], _v8)
        _v4 = Path(self.out_dir_edit.text().strip())
        _v6 = _unique_download_stem(_v4, download_filename_stem(_v6))
        _v3['filename'] = _v6
        _v3['out_dir'] = str(_v4)
        _v3['before'] = snapshot_artifacts(_v4, _v6)
        _v5 = normalize_resolution(_v3.get('resolution') or self.resolution_combo.value())
        _v3['resolution_used'] = _v5
        self._log(f"解析链接 {_v3['url']}")
        self._log(f"开始下载 {_v6} ← {domain_summary(_v3['url'])}（分辨率 {resolution_label(_v5)}" + ('，播放列表整表' if _v3.get('playlist_expand') else '') + '）')
        self._record_transfer_safe(_v3['url'], status='downloading')
        _v7 = _v3['url']
        _v2 = _v3.get('kind', 'video')
        if _v2 in ('drive', 'direct'):
            self._start_direct(_v3, _v4, _v6, _v2, _v1)
            self._refresh()
            return
        self._launch_video_download(_v3, _v7, _v4, _v6, _v5, subtitles_on=self.subtitles_check.isChecked(), playlist_expand=bool(_v3.get('playlist_expand')), job_uid=_v1)
        self._refresh()

    def _launch_video_download(self, item: dict, url: str, out_dir: Path, stem: str, resolution: str, *, subtitles_on: bool, playlist_expand: bool, job_uid: int) -> None:
        import threading
        from flow_studio.services.video_downloader import is_supported_site
        progress_uid_sig = self._progress_uid_sig
        line_sig = self._line_sig
        done_uid_sig = self._done_uid_sig
        launch_done_sig = self._launch_done_sig
        state: dict = {'stem': stem}

        def _invoke_download():
            return self.ctx.downloader.download(url, out_dir, filename=stem, resolution=resolution, subtitles=subtitles_on, playlist_expand=playlist_expand, on_progress=lambda p, uid=job_uid, u=url: safe_emit(progress_uid_sig, uid, u, float(p)), on_line=lambda ln: safe_emit(line_sig, ln), on_done=lambda rc, uid=job_uid, u=url: safe_emit(done_uid_sig, uid, u, rc))
        if is_supported_site(str(url or '')):
            try:
                state['job'] = _invoke_download()
            except Exception as _v0:
                state['error'] = str(_v0)
            self._on_launch_done(job_uid, url, state)
            return
        ready_evt = threading.Event()

        def _run_start():
            try:
                state['job'] = _invoke_download()
            except Exception as _v0:
                state['error'] = str(_v0)
            finally:
                ready_evt.set()
                safe_emit(launch_done_sig, job_uid, url, state)
        threading.Thread(target=_run_start, daemon=True, name='video-download-start').start()
        if ready_evt.wait(timeout=0.015):
            self._on_launch_done(job_uid, url, state)

    def _on_launch_done(self, job_uid: int, url: str, state: dict) -> None:
        if state.get('handled'):
            return
        state['handled'] = True
        _v3 = state.get('stem', url)
        if 'job' in state:
            _v2 = state['job']
            if job_uid in self._cancelled_uids or self._current_uid != job_uid:
                self._cancelled_uids.discard(job_uid)
                self._cancel_job_async(_v2)
                return
            if self._current is not None and self._current.get('status') == 'downloading':
                self._job = _v2
            return
        _v0 = state.get('error', '未知启动错误')
        if job_uid in self._cancelled_uids:
            self._cancelled_uids.discard(job_uid)
            if self._current_uid == job_uid:
                self._current = None
                self._current_uid = 0
                self._refresh()
            return
        _v1 = self._find_item(url, job_uid)
        if _v1 is not None:
            _v1['status'] = 'failed'
        self._record_transfer_safe(url, status='failed')
        self._log(f'下载启动失败 {_v3}：{_v0}')
        self.status_label.setText(f'{_v3} 启动失败：{_v0}')
        if self._current_uid == job_uid:
            self._current = None
            self._current_uid = 0
            self._job = None
            self._refresh()
            self._next()
        else:
            self._refresh()

    def _start_direct(self, item: dict, out_dir: Path, stem: str, kind: str, job_uid: int | None=None) -> None:
        import threading
        url = item['url']
        uid = int(job_uid if job_uid is not None else item.get('job_uid') or self._alloc_uid())
        item['job_uid'] = uid
        progress_uid_sig = self._progress_uid_sig
        line_sig = self._line_sig
        done_uid_sig = self._done_uid_sig
        cancel_event = threading.Event()
        self._direct_cancel = cancel_event

        def run():
            try:
                if kind == 'drive':
                    from flow_studio.services.drive_download import download_drive_file
                    _v1 = download_drive_file(url, out_dir, stem=stem, config_get=self.ctx.config.get, cancel_event=cancel_event, on_progress=lambda p, _uid=uid, _u=url: safe_emit(progress_uid_sig, _uid, _u, float(p)))
                else:
                    from flow_studio.common.ssrf_guard import allowlist_from_config
                    from flow_studio.services.transfer_store import download_range
                    _v2 = Path(url.split('?')[0]).suffix or '.bin'
                    _v1 = download_range(url, out_dir / f'{stem}{_v2}', on_progress=lambda _written: None, cancel_event=cancel_event, ssrf_allowlist=allowlist_from_config(self.ctx.config.get), config_get=self.ctx.config.get)
                if not Path(_v1).is_file() or Path(_v1).stat().st_size <= 0:
                    raise RuntimeError(f'产物校验失败：{_v1} 不存在或为空，不报成功')
                safe_emit(line_sig, f'落盘 {_v1}')
                safe_emit(done_uid_sig, uid, url, 0)
            except Exception as _v0:
                safe_emit(line_sig, f'下载失败 {stem}：{_v0}')
                safe_emit(done_uid_sig, uid, url, 1)
        threading.Thread(target=run, daemon=True, name='direct-download').start()

    def _on_download_line(self, line: str) -> None:
        self._log(line)
        if self._current is not None and self._current in self.items:
            _v0 = self._current.setdefault('error_lines', [])
            _v0.append(line)
            del _v0[:-20]

    def _retry_settings(self) -> tuple[int, float]:
        _v1 = self.ctx.config
        _v2 = min(max(int(_v1.get('downloader.max_retries', 3) or 0), 0), 10)
        _v0 = min(max(float(_v1.get('downloader.retry_backoff_sec', 5) or 0), 0), 300)
        return (_v2, _v0)

    def _on_progress(self, url: str, percent: float, job_uid: int | None=None) -> None:
        _v0 = self._find_item(url, job_uid)
        if _v0 is None:
            return
        if int(_v0['progress']) == int(percent):
            _v0['progress'] = percent
            return
        _v0['progress'] = percent
        self._refresh()

    def _on_retry_timer(self) -> None:
        self._retry_url = ''
        self._retry_uid = 0
        self._next()

    def _is_active_current(self, url: str, job_uid: int | None) -> bool:
        if job_uid is not None:
            return self._current_uid == job_uid
        return self._current is not None and self._current.get('url') == url

    def _on_done(self, url: str, returncode, job_uid: int | None=None) -> None:
        _v8 = self._find_item(url, job_uid)
        if _v8 is None:
            self._cancelled_urls.discard(url)
            if job_uid is not None:
                self._cancelled_uids.discard(job_uid)
            if self._is_active_current(url, job_uid):
                self._current = None
                self._current_uid = 0
                self._job = None
                self._direct_cancel = None
                self._refresh()
                self._next()
            return
        _v7 = self._is_active_current(url, job_uid)
        if job_uid is not None and (not _v7):
            self._cancelled_uids.discard(job_uid)
            return
        self._direct_cancel = None
        self._job = None
        _v6 = time.time() - (_v8['started'] or time.time())
        _v10 = Path(_v8.get('out_dir') or self.out_dir_edit.text().strip())
        _v0 = verify_download_artifact(_v10, _v8['filename'], _v8.get('before') or {}) if _v8['filename'] else None
        if returncode == 0 and _v0 is not None:
            _v8['status'] = 'done'
            _v8['progress'] = 100.0
            _v12 = _v0.stat().st_size / 1048576
            self._record_transfer_safe(url, path=str(_v0), status='done')
            self._log(f"成功 {_v8['filename']} -> {_v0}（{_v12:.1f} MB，用时 {_v6:.0f} 秒）")
            _v8['path'] = str(_v0)
            if self.transcribe_check.isChecked():
                self._transcribe_items([_v8])
        else:
            _v13 = f'退出码 {returncode}' if returncode != 0 else f'产物校验失败：{_v10} 下无本轮新产物（旧同名文件不算成功），不报成功'
            from flow_studio.services.video_downloader import is_auth_error
            _v2 = is_auth_error('\n'.join(_v8.get('error_lines') or []))
            _v4 = url in self._cancelled_urls or (job_uid is not None and job_uid in self._cancelled_uids)
            self._cancelled_urls.discard(url)
            if job_uid is not None:
                self._cancelled_uids.discard(job_uid)
            _v9, _v3 = self._retry_settings()
            _v1 = int(_v8.get('attempts') or 0)
            if _v2 and (not _v4):
                _v8['status'] = 'failed'
                self._log(f"失败 {_v8['filename']}（{_v13}，用时 {_v6:.0f} 秒）：疑似 cookies/登录限制，不自动重试；请在采集页打开「登录态 Cookies」（先关 Chrome 防 Cookies 库锁）后手动重试")
                self.ctx.transfers.record('download', url, status='failed')
            elif not _v4 and _v1 < _v9:
                _v8['attempts'] = _v1 + 1
                _v8['status'] = 'waiting'
                _v8['error_lines'] = []
                _v5 = min(_v3 * 2 ** _v1, 120)
                self._log(f"失败 {_v8['filename']}（{_v13}），{_v5:.0f} 秒后自动重试（第 {_v8['attempts']}/{_v9} 次）")
                self._current = None
                self._current_uid = 0
                self._refresh()
                self._retry_url = url
                self._retry_uid = int(_v8.get('job_uid') or 0)
                self._retry_timer.start(int(_v5 * 1000))
                return
            else:
                _v8['status'] = 'failed'
                _v11 = '已取消' if _v4 else f'已重试 {_v1} 次达上限（设置→视频采集可改，默认 3）'
                self._log(f"失败 {_v8['filename']}（{_v13}，用时 {_v6:.0f} 秒）：{_v11}，停止重试；可点继续下载手动重试")
                self.ctx.transfers.record('download', url, status='failed')
        self._current = None
        self._current_uid = 0
        self._refresh()
        self._next()

    def _cancel_download(self) -> None:
        if self._retry_timer.isActive():
            self._retry_timer.stop()
            _v3 = self._find_item(self._retry_url, self._retry_uid) if self._retry_uid else self._find_item(self._retry_url)
            self._retry_url = ''
            self._retry_uid = 0
            if _v3 is not None and _v3['status'] == 'waiting':
                _v3['status'] = 'failed'
                self.ctx.transfers.record('download', _v3['url'], status='failed')
            self._log('已取消退避重试（可点继续下载手动重试）')
            self.status_label.setText('已取消退避重试')
            self._refresh()
            return
        _v0 = self._current
        _v1 = self._current_uid
        _v4 = self._job
        _v2 = self._direct_cancel
        if _v0 is None and _v4 is None and (_v2 is None):
            self.status_label.setText('当前没有正在进行的下载')
            return
        if _v0 is not None:
            self._cancelled_urls.add(_v0['url'])
            if _v1:
                self._cancelled_uids.add(_v1)
            _v0['status'] = 'failed'
            self.ctx.transfers.record('download', _v0['url'], status='failed')
        self._job = None
        self._direct_cancel = None
        self._current = None
        self._current_uid = 0
        if _v4 is not None:
            self._cancel_job_async(_v4)
            self._log('已取消当前下载（.part 半成品保留，可继续下载续传）')
        elif _v2 is not None:
            _v2.set()
            self._log('已取消当前下载（.part 半成品保留，可继续下载续传）')
        else:
            self._log('已取消当前下载')
        self.status_label.setText('已取消当前下载')
        self._refresh()

    def _update_engine(self) -> None:
        try:
            self._log('开始更新 yt-dlp 引擎…')
            line_sig = self._line_sig
            self.ctx.downloader.update_engine(on_line=lambda ln: safe_emit(line_sig, ln))
        except Exception as _v0:
            self._log(f'引擎更新失败：{_v0}')
            QMessageBox.warning(self, '引擎缺失', str(_v0))

    def _pick_dir(self) -> None:
        _v0 = QFileDialog.getExistingDirectory(self, '选择保存目录', self.out_dir_edit.text())
        if _v0:
            self.out_dir_edit.setText(_v0)
            self.ctx.config.set('downloader.output_dir', _v0)

    def _open_dir(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from flow_studio.common.output_naming import ensure_dir
        _v1 = Path(self.out_dir_edit.text().strip())
        try:
            ensure_dir(_v1)
        except Exception as _v0:
            QMessageBox.warning(self, '目录不可用', str(_v0))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(_v1)))

    def _log(self, message: str) -> None:
        _v0 = time.strftime('%H:%M:%S')
        self.dl_log.appendPlainText(f'[{_v0}] {message}')

    def _copy_log(self) -> None:
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(self.dl_log.toPlainText())
        self.status_label.setText('日志已复制')

    def _select_card(self, url: str, ctrl: bool) -> None:
        if ctrl:
            self._selected.symmetric_difference_update({url})
        else:
            self._selected = {url}
        self._refresh()

    def _selected_items(self) -> list[dict]:
        return [_v0 for _v0 in self.items if _v0['url'] in self._selected]

    def _build_card_menu(self, item: dict):
        from PySide6.QtWidgets import QMenu
        if item['url'] not in self._selected:
            self._selected = {item['url']}
        selected = self._selected_items()
        _v3 = QMenu(self)
        if len(selected) > 1:
            _v3.addAction(f'批量下载（{len(selected)} 个）', lambda: self._download_items(selected))
            _v3.addAction(f'批量复制链接（{len(selected)} 条）', lambda: self._copy_text('\n'.join((i['url'] for i in selected))))
            _v3.addAction(f'批量删除（{len(selected)} 个）', lambda: self._delete_items(selected))
            _v3.addSeparator()
        _v3.addAction('复制下载链接', lambda: self._copy_text(item['url']))
        _v3.addAction('复制文件名', lambda: self._copy_text(self._item_filename(item)))
        _v3.addAction('重命名…', lambda: self._rename_item(item))
        _v3.addSeparator()
        _v3.addAction('开始下载（单卡）', lambda: self._download_items([item]))
        _v3.addAction('重新下载', lambda: self._redownload(item))
        _v3.addAction('从历史移除/允许重下载', lambda: self.remove_from_history(item))
        if item.get('kind', 'video') == 'video':
            _v4 = _v3.addMenu('改分辨率重下载')
            _v0 = normalize_resolution(item.get('resolution') or self.resolution_combo.value())
            for _v1, _v5 in RESOLUTION_OPTIONS:
                _v2 = '✓ ' if _v5 == _v0 else ''
                _v4.addAction(f'{_v2}{_v1}', lambda _c=False, v=_v5: self._redownload_resolution(item, v))
        _v3.addAction('打开文件所在文件夹', self._open_dir)
        _v3.addAction('查看详情', lambda: self._show_detail(item))
        if len(selected) > 1:
            _v3.addAction(f'批量转写文案（{len(selected)} 个，默认参数）', lambda: self._transcribe_items(selected))
        else:
            _v3.addAction('转写文案（WhisperX）…', lambda: self._open_transcribe_window(item))
        _v3.addAction('查看文案', lambda: self._view_transcript(item))
        _v3.addAction('复制文案', lambda: self._copy_transcript(item))
        if item.get('kind', 'video') == 'video':
            _v3.addAction('抽帧（关键帧/分镜）…', lambda: self._open_frame_extract(item))
        _v3.addSeparator()
        _v3.addAction('删除卡片', lambda: self._delete_items([item]))
        return _v3

    def _card_context_menu(self, item: dict, global_pos) -> None:
        self._build_card_menu(item).exec(global_pos)

    def _copy_text(self, text: str) -> None:
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(text)
        self.status_label.setText(f'已复制：{text[:60]}')

    def _item_filename(self, item: dict) -> str:
        _v4 = int(self.seq_width.currentData())
        _v3 = item.get('filename') or download_filename_stem(item.get('rename') or sequence_name(item['seq'], _v4))
        _v1 = Path(self.out_dir_edit.text().strip())
        _v0 = sorted(_v1.glob(glob.escape(_v3) + '.*')) if _v1.is_dir() else []
        _v0 = [_v2 for _v2 in _v0 if _v2.suffix != '.part']
        return _v0[0].name if _v0 else _v3

    def _rename_item(self, item: dict) -> None:
        from PySide6.QtWidgets import QInputDialog
        _v0 = item.get('rename') or sequence_name(item['seq'], int(self.seq_width.currentData()))
        _v1, _v2 = QInputDialog.getText(self, '重命名', '目标文件名（不含扩展名）', text=_v0)
        if not _v2:
            return
        self.rename_item(item, _v1)

    def rename_item(self, item: dict, name: str) -> bool:
        import re
        name = (name or '').strip()
        if not name or re.search('[\\\\/:*?"<>|]', name):
            QMessageBox.warning(self, '重命名', '文件名不能为空且不能含 \\ / : * ? " < > |')
            return False
        _v2 = int(self.seq_width.currentData())
        _v1 = {_v0.get('rename') or sequence_name(_v0['seq'], _v2) for _v0 in self.items if _v0 is not item}
        if name in _v1:
            QMessageBox.warning(self, '重命名', f'文件名已存在：{name}')
            return False
        item['rename'] = name
        item['filename'] = name
        self._log(f'已重命名 -> {name}')
        self._refresh()
        return True

    def _download_items(self, items: list[dict]) -> None:
        for _v2 in items:
            if _v2['status'] in ('failed', 'done'):
                _v2['status'] = 'waiting'
                _v2['attempts'] = 0
        _v0 = [_v1 for _v1 in self.items if _v1 in items]
        _v3 = [_v1 for _v1 in self.items if _v1 not in items]
        self.items = _v0 + _v3
        self._renumber()
        self._start_download()

    def _redownload_resolution(self, item: dict, resolution: str) -> None:
        item['resolution'] = normalize_resolution(resolution)
        self._log(f"改分辨率重下载 {domain_summary(item['url'])} → {resolution_label(item['resolution'])}（旧文件保留，新文件自动 (1)(2) 防覆盖）")
        self._redownload(item)

    def _redownload(self, item: dict) -> None:
        self.ctx.transfers.record('download', item['url'], status='waiting')
        item['status'] = 'waiting'
        item['progress'] = 0.0
        self._download_items([item])

    @staticmethod
    def _cleanup_partial_files(out_dir: Path, stem: str) -> None:
        if not stem or not out_dir.is_dir():
            return
        _v1 = glob.escape(stem)
        _v0 = list(out_dir.glob(_v1 + '.*'))
        _v0 += list(out_dir.glob(_v1 + '-*.*'))
        for _v3 in _v0:
            _v2 = _v3.name.lower()
            if _v3.is_file() and (_v2.endswith(('.part', '.ytdl', '.part.restart')) or '.part-frag' in _v2):
                try:
                    _v3.unlink(missing_ok=True)
                except OSError:
                    pass

    def _resolve_card_stem_for_cleanup(self, item: dict, remaining_items: list[dict]) -> str:
        if item.get('filename'):
            return str(item['filename'])
        if item.get('rename'):
            return download_filename_stem(item['rename'])
        _v3 = int(self.seq_width.currentData()) if hasattr(self, 'seq_width') else 2
        _v0 = download_filename_stem(sequence_name(int(item.get('seq') or 1), _v3))
        _v2 = {_v1.get('filename') for _v1 in remaining_items if _v1.get('filename')}
        return '' if _v0 in _v2 else _v0

    def _delete_card(self, item: dict, *, delete_local_files: bool=False) -> None:
        self._apply_delete_cards([item], delete_local_files=delete_local_files)

    def _apply_delete_cards(self, items: list[dict], *, delete_local_files: bool=False) -> None:
        if not items:
            return
        _v12 = Path(self.out_dir_edit.text().strip())
        _v15 = [_v9 for _v9 in self.items if _v9 not in items]
        _v7 = {_v9['url'] for _v9 in items}
        _v6 = {int(_v9['job_uid']) for _v9 in items if _v9.get('job_uid')}
        _v17 = self._current is not None and (self._current in items or (self._current_uid and self._current_uid in _v6) or (not self._current_uid and self._current.get('url') in _v7))
        _v2 = _v12
        _v3 = ''
        if _v17:
            _v1 = self._current
            _v4 = _v1['url']
            self._cancelled_urls.add(_v4)
            if self._current_uid:
                self._cancelled_uids.add(self._current_uid)
            _v2 = Path(_v1.get('out_dir') or _v12)
            _v3 = self._resolve_card_stem_for_cleanup(_v1, _v15)
            _v11 = self._job
            _v8 = self._direct_cancel
            self._job = None
            self._direct_cancel = None
            self._current = None
            self._current_uid = 0
            if _v8 is not None:
                _v8.set()
            if _v11 is not None:
                self._cancel_job_async(_v11, on_reaped=lambda d=_v2, s=_v3: self._cleanup_partial_files(d, s))
            self.ctx.transfers.record('download', _v4, status='failed')
        _v18 = self._retry_uid and self._retry_uid in _v6 or (not self._retry_uid and self._retry_url in _v7)
        if _v18:
            self._retry_timer.stop()
            self._retry_url = ''
            self._retry_uid = 0
        for _v10 in items:
            _v0 = Path(_v10.get('out_dir') or _v12)
            _v16 = self._resolve_card_stem_for_cleanup(_v10, _v15)
            if _v10.get('status') != 'done':
                self._cleanup_partial_files(_v0, _v16)
            if delete_local_files:
                if _v10.get('path'):
                    try:
                        Path(_v10['path']).unlink(missing_ok=True)
                    except OSError:
                        pass
                _v14 = list(_v0.glob(glob.escape(_v16) + '.*')) if _v16 and _v0.is_dir() else []
                for _v13 in _v14:
                    try:
                        _v13.unlink(missing_ok=True)
                    except OSError:
                        pass
                if _v10.get('status') == 'done':
                    _v5 = getattr(self.ctx.transfers, 'delete', None)
                    if callable(_v5):
                        _v5('download', _v10['url'])
            self._selected.discard(_v10['url'])
        self.items = _v15
        self._renumber()
        self._sync_url_edit()
        self._log(f'已删除 {len(items)} 张卡片')
        self._refresh()
        if _v17 or _v18:
            self._next()

    def _delete_items(self, items: list[dict]) -> None:
        from PySide6.QtWidgets import QCheckBox
        _v0 = QMessageBox(self)
        _v0.setIcon(QMessageBox.Icon.Warning)
        _v0.setWindowTitle('删除卡片')
        _v0.setText(f'删除 {len(items)} 张卡片？此操作不可撤销。')
        _v1 = QCheckBox('同时删除已下载文件')
        _v0.setCheckBox(_v1)
        _v0.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        _v0.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if _v0.exec() != QMessageBox.StandardButton.Yes:
            return
        self._apply_delete_cards(items, delete_local_files=_v1.isChecked())

    def _show_detail(self, item: dict) -> None:
        _v1 = Path(self.out_dir_edit.text().strip())
        _v0 = self._item_filename(item)
        _v2 = _v1 / _v0
        _v4 = f'{_v2.stat().st_size / 1048576:.1f} MB' if _v2.exists() else '—'
        _v3 = resolution_label(item.get('resolution') or item.get('resolution_used') or self.resolution_combo.value())
        QMessageBox.information(self, '下载详情', f"链接：{item['url']}\n站点：{(item.get('site') or site_info(item['url']))['name']}（{item.get('kind', 'video')}）\n分辨率：{_v3}\n状态：{_STATUS_TEXT[item['status']]}（{item['progress']:.0f}%）\n文件名：{_v0}\n大小：{_v4}\n路径：{_v2}")

    def _card_display(self, item: dict, width: int) -> tuple[str, str]:
        _v1 = sequence_name(item['seq'], width)
        _v7 = _STATUS_TEXT[item['status']]
        if item['status'] == 'downloading':
            _v7 += f" {item['progress']:.0f}%"
        _v0 = int(item.get('attempts') or 0)
        if _v0:
            _v7 += f' · 重试{_v0}次'
        _v3 = {'drive': 'Drive', 'direct': '直链'}.get(item.get('kind', 'video'), (item.get('site') or site_info(item['url']))['name'])
        _v5 = item.get('resolution') or item.get('resolution_used')
        if _v5:
            _v7 += f' · {resolution_label(_v5)}'
        if item.get('playlist_expand'):
            _v7 += ' · 播放列表'
        if item.get('transcript_status'):
            _v7 += f" · 文案{item['transcript_status']}"
        _v9 = domain_summary(item['url'])
        _v10 = _v9.split(' · ', 1)[-1]
        _v11 = f'[{_v1}] [{_v3}] {_v10}  {_v7}'
        from flow_studio.ui import themes
        _v4 = themes.palette(getattr(self, '_theme_id', 'pastel'))
        _v6 = {'waiting': '#9e9e9e', 'downloading': '#42a5f5', 'done': '#66bb6a', 'failed': '#ef5350'}.get(item['status'], '#9e9e9e')
        _v2 = f'border:1px solid palette(mid);border-radius:8px;border-left:4px solid {_v6};padding:6px 8px;'
        if item['url'] == self._flash_key:
            _v8 = _v2 + f"background:{_v4['highlight_bg']};color:{_v4['highlight_text']};font-weight:bold;"
        elif item['url'] in self._selected:
            _v8 = _v2 + f"background:{_v4['selected_bg']};color:{_v4['selected_text']};font-weight:bold;"
        else:
            _v8 = _v2
        return (_v11, _v8)

    def _update_card(self, item: dict, width: int) -> None:
        _v0 = self._card_display(item, width)
        if self._card_rendered.get(item['url']) == _v0:
            return
        _v1 = self._card_labels.get(item['url'])
        if _v1 is None:
            return
        _v1.setText(_v0[0])
        _v1.setStyleSheet(_v0[1])
        self._card_rendered[item['url']] = _v0

    def _refresh(self) -> None:
        if not hasattr(self, 'cards_grid'):
            return
        _v5: dict[str, list[dict]] = {}
        for _v9 in self.items:
            _v5.setdefault(group_key(_v9['url']), []).append(_v9)
        _v16 = sum((1 for g in _v5.values() if len(g) == 1))
        self.stats_label.setText(f'{_v16} 个单文件 · 共 {len(self.items)} 个文件 · 共 {len(_v5)} 组（向下滚动查看）')
        self.dl_btn.setText(self._download_button_text())
        if not self.items and self._cards_signature != ():
            pass
        _v2 = sum((1 for _v7 in self.items if _v7['status'] == 'done'))
        self.dl_progress.setMaximum(max(1, len(self.items)))
        self.dl_progress.setValue(_v2)
        _v20 = int(self.seq_width.currentData()) if hasattr(self, 'seq_width') else 2
        _v15 = tuple(((_v10, tuple((_v7['url'] for _v7 in _v4))) for _v10, _v4 in _v5.items()))
        if _v15 == self._cards_signature:
            for _v9 in self.items:
                self._update_card(_v9, _v20)
            return
        self._cards_signature = _v15
        self.cards_host.setUpdatesEnabled(False)
        try:
            for _v11 in self._card_labels.values():
                _v11.setParent(None)
            while self.cards_grid.count():
                _v1 = self.cards_grid.takeAt(0)
                _v19 = _v1.widget()
                if _v19:
                    _v19.hide()
                    _v19.setParent(None)
                    _v19.deleteLater()
            _v12 = {_v7['url'] for _v7 in self.items}
            for _v18 in list(self._card_labels):
                if _v18 not in _v12:
                    self._card_labels.pop(_v18).deleteLater()
                    self._card_rendered.pop(_v18, None)
            if not _v5:
                _v6 = QLabel('队列为空：在上方粘贴链接（Ctrl+V），或把链接/txt 文件拖进来')
                _v6.setAlignment(Qt.AlignmentFlag.AlignCenter)
                self.cards_grid.addWidget(_v6)
            from flow_studio.ui.ui_widgets import FlowLayout
            for _v8, (_v10, _v4) in enumerate(_v5.items()):
                _v13 = QWidget()
                _v14 = QVBoxLayout(_v13)
                _v14.setContentsMargins(0, 0, 0, 0)
                _v14.setSpacing(4)
                _v17 = QLabel(f'<b>{_v10}</b>（{len(_v4)} 个）')
                _v14.addWidget(_v17)
                _v3 = QWidget()
                _v0 = FlowLayout(_v3, h_spacing=6, v_spacing=6)
                _v14.addWidget(_v3)
                for _v9 in _v4:
                    _v11 = self._card_labels.get(_v9['url'])
                    if _v11 is None:
                        _v11 = _CardLabel(self, _v9, '')
                        self._card_labels[_v9['url']] = _v11
                        self._card_rendered.pop(_v9['url'], None)
                    _v11._item = _v9
                    _v11.show()
                    _v0.addWidget(_v11)
                    self._update_card(_v9, _v20)
                self.cards_grid.addWidget(_v13)
            self.cards_grid.addStretch()
        finally:
            self.cards_host.setUpdatesEnabled(True)
            self.cards_host.adjustSize()

    def _on_transcript_status(self, url: str, status: str, txt: str) -> None:
        _v0 = next((i for i in self.items if i['url'] == url), None)
        if _v0 is not None:
            _v0['transcript_status'] = status
            if txt:
                _v0['transcript_txt'] = txt
        self._refresh()

    def _transcribe_items(self, items: list[dict]) -> None:
        import threading
        _v2 = [_v0 for _v0 in items if _v0.get('path')]
        if not _v2:
            self.status_label.setText('先下载完成再转写（卡片无落盘文件）')
            return
        from flow_studio.services.transcriber import installed_version, model_status
        if not installed_version():
            self._log('WhisperX 未安装，已触发一键安装；装完再批量转写')
            self.status_label.setText('WhisperX 未安装，正在一键安装…')
            self.install_whisperx_ui()
            return
        if not model_status(self.transcribe_model.value())['downloaded']:
            self._log('转写模型未下载，将在转写时自动下载（首次较慢；也可在「模型管理」预下载）')
        for _v1 in _v2:
            _v1['transcript_status'] = '排队'
        self._refresh()
        model = self.transcribe_model.value()
        line_sig = self._line_sig
        transcript_sig = self._transcript_sig
        snapshot = [(_v0['url'], _v0['path']) for _v0 in _v2]
        ctx = self.ctx

        def run():
            from flow_studio.ui.ui_transcribe import make_transcriber
            try:
                with TRANSCRIBE_LOCK:
                    url_by_path = {_v1: _v2 for _v2, _v1 in snapshot}

                    def on_file(path, status, result):
                        _v0 = url_by_path.get(path, '')
                        if status == '开始':
                            safe_emit(transcript_sig, _v0, '转写中', '')
                            safe_emit(line_sig, f'转写开始 {Path(path).name}')
                        elif status == '完成':
                            safe_emit(transcript_sig, _v0, '完成 ✓', result['txt'])
                            safe_emit(line_sig, f"转写成功 -> {result['txt']}")
                        else:
                            safe_emit(transcript_sig, _v0, '失败', '')
                            safe_emit(line_sig, '转写失败：' + (result or {}).get('error', ''))
                    make_transcriber(ctx).transcribe_many([_v1 for _v0, _v1 in snapshot], on_file=on_file, on_progress=lambda ln: safe_emit(line_sig, ln), model=model)
            finally:
                safe_emit(line_sig, '转写队列结束')
        threading.Thread(target=run, daemon=True, name='whisperx').start()

    def _transcript_text(self, item: dict) -> str:
        _v1 = item.get('transcript_txt') or ''
        if not _v1 and item.get('path'):
            from flow_studio.services.transcriber import transcript_paths
            _v0 = transcript_paths(item['path'])['txt']
            _v1 = str(_v0) if _v0.is_file() else ''
        if _v1 and Path(_v1).is_file():
            return Path(_v1).read_text(encoding='utf-8', errors='replace')
        return ''

    def _open_model_manager(self) -> None:
        from flow_studio.ui.ui_transcribe import ModelManagerDialog
        ModelManagerDialog(self, on_install=self.install_whisperx_ui).exec()
        self._refresh_whisperx_label()

    def _open_transcribe_dialog(self, item: dict) -> None:
        if not item.get('path'):
            self.status_label.setText('先下载完成再转写')
            QMessageBox.information(self, '转写文案', '先下载完成再转写（无落盘文件）')
            return
        from flow_studio.ui.ui_transcribe import TranscribeDialog
        TranscribeDialog(item, default_model=self.transcribe_model.value(), parent=self, on_install=self.install_whisperx_ui, on_done=self._refresh, ctx=self.ctx).exec()
        self._refresh()

    def _open_transcribe_window(self, item: dict) -> None:
        if not item.get('path'):
            self.status_label.setText('先下载完成再转写')
            QMessageBox.information(self, '转写文案', '先下载完成再转写（无落盘文件）')
            return
        _v0 = self.window()
        _v1 = getattr(_v0, 'open_transcribe_window', None)
        if _v1 is not None:
            _v1([item['path']])
        else:
            self._open_transcribe_dialog(item)

    def _open_frame_extract(self, item: dict) -> None:
        if not item.get('path'):
            self.status_label.setText('先下载完成再抽帧')
            QMessageBox.information(self, '视频抽帧', '先下载完成再抽帧（无落盘文件）')
            return
        _v0 = self.window()
        _v1 = getattr(_v0, 'open_frame_extract_window', None)
        if _v1 is not None:
            _v1([item['path']])
        else:
            from flow_studio.ui.ui_frame_extract import FrameExtractWindow
            _v2 = FrameExtractWindow(self.ctx, parent=None)
            _v2.add_files([item['path']])
            _v2.show()
            self._frame_extract_window = _v2

    def _view_transcript(self, item: dict) -> None:
        self._open_transcribe_dialog(item)

    def _copy_transcript(self, item: dict) -> None:
        _v0 = self._transcript_text(item)
        if not _v0:
            self.status_label.setText('暂无文案可复制，先转写')
            return
        self._copy_text(_v0)
