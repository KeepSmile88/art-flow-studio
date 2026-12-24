#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import threading
from pathlib import Path
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout
from flow_studio.services import transcriber as tr
from flow_studio.ui.ui_widgets import TRANSCRIBE_LOCK, LabeledComboBox, WrapLabel, button_row, form_layout, safe_emit, style_button

def make_transcriber(ctx=None) -> tr.Transcriber:
    if ctx is None:
        return tr.Transcriber()
    _v0 = ctx.config
    return tr.Transcriber(configured=str(_v0.get('downloader.ffmpeg_path', '') or ''), bin_dir=ctx.dirs.bin_dir, history_path=ctx.dirs.data_dir / 'transcribe_history.json', device_pref=str(_v0.get('downloader.transcribe_device', 'auto') or 'auto'), compute_pref=str(_v0.get('downloader.transcribe_compute_type', 'auto') or 'auto'), batch_pref=int(_v0.get('downloader.transcribe_batch_size', 0) or 0), align=bool(_v0.get('downloader.transcribe_align', True)), vad_method=str(_v0.get('downloader.transcribe_vad', 'silero') or 'silero'))
DEVICE_OPTIONS = [('自动（有 CUDA 用 GPU）', 'auto'), ('CUDA（GPU）', 'cuda'), ('CPU', 'cpu')]

def make_device_combo(ctx):
    _v0 = LabeledComboBox(DEVICE_OPTIONS, category='设备', tooltip='转写设备（与设置页 WhisperX 组同源，改动即时保存）')
    if ctx is not None:
        _v0.set_value(str(ctx.config.get('downloader.transcribe_device', 'auto') or 'auto'))
        _v0.changed.connect(lambda v: ctx.config.set('downloader.transcribe_device', v))
    return _v0

class ModelManagerDialog(QDialog):
    _line_sig = Signal(str)
    _done_sig = Signal(object)

    def __init__(self, parent=None, on_install=None):
        super().__init__(parent)
        self._on_install = on_install
        self._busy = False
        self._init_ui()

    def _init_ui(self):
        self.setWindowTitle('WhisperX 模型管理')
        self.resize(560, 380)
        _v1 = QVBoxLayout(self)
        _v2 = tr.whisperx_status(refresh=True)
        _v3 = _v2['version']
        self.head_label = QLabel(f"WhisperX {_v3 or '已安装'}（锁定 {tr.PINNED_VERSION}）" if _v2['installed'] else f'WhisperX 未安装（锁定 {tr.PINNED_VERSION}），先一键安装再下载模型')
        _v1.addWidget(self.head_label)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(['模型', '大小', '状态', '操作'])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        _v1.addWidget(self.table, stretch=1)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        _v1.addWidget(self.progress)
        self.log_label = QLabel('')
        self.log_label.setWordWrap(True)
        _v1.addWidget(self.log_label)
        _v0 = QPushButton('关闭')
        _v0.clicked.connect(self.accept)
        _v1.addLayout(button_row([_v0]))
        self._line_sig.connect(lambda ln: self.log_label.setText(ln[-160:]))
        self._done_sig.connect(self._on_done)
        self.refresh()

    def refresh(self) -> None:
        _v4 = tr.all_model_status()
        self.table.setRowCount(len(_v4))
        for _v1, _v2 in enumerate(_v4):
            self.table.setItem(_v1, 0, QTableWidgetItem(_v2['model']))
            self.table.setItem(_v1, 1, QTableWidgetItem(_v2['size_label']))
            _v3 = f"已下载（{_v2['bytes'] / 1000000.0:.0f}MB）" if _v2['downloaded'] else '未下载'
            self.table.setItem(_v1, 2, QTableWidgetItem(_v3))
            _v0 = self._action_host(_v2)
            self.table.setCellWidget(_v1, 3, _v0)
        self.table.resizeColumnsToContents()

    def _action_host(self, st):
        from PySide6.QtWidgets import QWidget
        _v1 = QWidget()
        _v2 = QHBoxLayout(_v1)
        _v2.setContentsMargins(2, 2, 2, 2)
        if st['downloaded']:
            _v0 = QPushButton('删除')
            _v0.clicked.connect(lambda _=False, m=st['model']: self._delete(m))
        else:
            _v0 = QPushButton('一键下载')
            _v0.clicked.connect(lambda _=False, m=st['model']: self._download(m))
        _v0.setEnabled(not self._busy)
        _v2.addWidget(_v0)
        _v2.addStretch()
        return _v1

    def _download(self, model: str) -> None:
        if not tr.installed_version():
            if self._on_install is not None:
                self._on_install()
            QMessageBox.information(self, '先安装 WhisperX', '已触发一键安装（进度看采集页日志），装完再回来下载模型。')
            return
        self._busy = True
        self.progress.show()
        self.log_label.setText(f'下载模型 {model} 中…')
        self.refresh()
        line_sig, done_sig = (self._line_sig, self._done_sig)

        def run():
            _v1 = {'ok': False, 'error': '模型下载异常中断'}
            try:
                with TRANSCRIBE_LOCK:
                    _v1 = tr.download_model(model, on_line=lambda ln: safe_emit(line_sig, ln))
            except Exception as _v0:
                _v1 = {'ok': False, 'error': f'模型下载失败：{_v0}'}
            finally:
                safe_emit(done_sig, _v1)
        threading.Thread(target=run, daemon=True, name='whisperx-model').start()

    def _delete(self, model: str) -> None:
        _v0 = QMessageBox.question(self, '删除模型', f'删除已下载的 {model} 模型缓存？下次转写需重新下载。')
        if _v0 != QMessageBox.StandardButton.Yes:
            return
        tr.delete_model(model)
        self.refresh()

    def _on_done(self, result) -> None:
        self._busy = False
        self.progress.hide()
        self.refresh()
        if result.get('ok'):
            self.log_label.setText(f"模型 {result['model']} 下载完成")
        else:
            self.log_label.setText(result.get('error', '下载失败'))
            QMessageBox.warning(self, '模型下载失败', result.get('error', '下载失败'))

class TranscribeDialog(QDialog):
    _line_sig = Signal(str)
    _done_sig = Signal(object)

    def __init__(self, item: dict, default_model: str='small', parent=None, on_install=None, on_done=None, ctx=None):
        super().__init__(parent)
        self.ctx = ctx
        self._item = item
        self._default_model = default_model
        self._on_install = on_install
        self._on_done = on_done
        self._result: dict = {}
        self._init_ui()

    def _init_ui(self):
        self.setWindowTitle('转写文案（WhisperX）')
        self.resize(640, 560)
        _v3 = QVBoxLayout(self)
        _v4 = Path(self._item.get('path', ''))
        _v3.addWidget(QLabel(f'文件：{_v4.name}'))
        _v2 = self._build_form()
        _v3.addWidget(_v2)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        _v3.addWidget(self.progress)
        _v3.addWidget(QLabel('提取结果'))
        self.result_browser = QTextBrowser()
        self.result_browser.setPlaceholderText('点「开始转写」后这里显示进度与全文')
        _v3.addWidget(self.result_browser, stretch=1)
        self.start_btn = QPushButton('开始转写')
        self.start_btn.clicked.connect(lambda: self._start())
        self.force_btn = style_button(QPushButton('强制重转'))
        self.force_btn.setToolTip('已转录默认跳过判重；强制重转忽略历史再转一次')
        self.force_btn.clicked.connect(lambda: self._start(force=True))
        self.clear_history_btn = style_button(QPushButton('清空转录历史'))
        self.clear_history_btn.setToolTip('清空判重台账后可重新转录（产物文件不删）')
        self.clear_history_btn.clicked.connect(self._clear_history)
        self.copy_btn = style_button(QPushButton('复制全文'))
        self.copy_btn.clicked.connect(self._copy)
        self.save_btn = style_button(QPushButton('保存为…'))
        self.save_btn.clicked.connect(self._save_as)
        self.open_btn = QPushButton('打开文件')
        self.open_btn.clicked.connect(self._open_file)
        _v0 = QPushButton('关闭')
        _v0.clicked.connect(self.accept)
        _v3.addLayout(button_row([self.start_btn, self.force_btn, self.copy_btn, self.save_btn, self.open_btn, self.clear_history_btn, _v0]))
        self._line_sig.connect(self._append_line)
        self._done_sig.connect(self._on_result)
        _v1 = self._existing_text()
        if _v1:
            self.result_browser.setPlainText(_v1)

    def _build_form(self):
        from PySide6.QtWidgets import QWidget
        _v1 = QWidget()
        _v0 = form_layout(_v1)
        self.language_combo = LabeledComboBox(tr.LANGUAGES, tooltip='识别语言（自动检测最省事）', category='语言')
        _v0.addRow('语言', self.language_combo)
        _v3 = []
        for _v4 in tr.all_model_status():
            _v2 = f"{_v4['model']}（{_v4['size_label']}，" + ('已下载）' if _v4['downloaded'] else '未下载）')
            _v3.append((_v2, _v4['model']))
        self.model_combo = LabeledComboBox(_v3, tooltip='模型越大越准越慢；未下载会先引导下载', category='模型')
        self.model_combo.set_value(self._default_model)
        _v0.addRow('模型', self.model_combo)
        self.device_combo = make_device_combo(self.ctx)
        _v0.addRow('转写设备', self.device_combo)
        self.diarize_check = QCheckBox('说话人分离（需 HuggingFace token）')
        _v0.addRow('说话人', self.diarize_check)
        from flow_studio.ui.ui_widgets import PasswordLineEdit
        self.hf_token_edit = PasswordLineEdit()
        self.hf_token_edit.setPlaceholderText('hf_…（勾选说话人分离时填）')
        _v0.addRow('HF Token', self.hf_token_edit)
        return _v1

    def params(self) -> dict:
        return {'model': self.model_combo.value(), 'language': self.language_combo.value(), 'device': self.device_combo.value(), 'diarize': self.diarize_check.isChecked(), 'hf_token': self.hf_token_edit.text().strip()}

    def _existing_text(self) -> str:
        _v1 = self._item.get('transcript_txt') or ''
        if not _v1 and self._item.get('path'):
            _v0 = tr.transcript_paths(self._item['path'])['txt']
            _v1 = str(_v0) if _v0.is_file() else ''
        if _v1 and Path(_v1).is_file():
            return Path(_v1).read_text(encoding='utf-8', errors='replace')
        return ''

    def _append_line(self, line: str) -> None:
        self.result_browser.append(line)

    def _set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self.start_btn.setEnabled(not busy)
        self.force_btn.setEnabled(not busy)
        self.clear_history_btn.setEnabled(not busy)
        self.progress.setVisible(bool(busy))

    def _clear_history(self) -> None:
        _v0 = QMessageBox.question(self, '清空转录历史', '清空转录历史判重台账？\n清后同文件可重新转录，产物文件不删。')
        if _v0 != QMessageBox.StandardButton.Yes:
            return
        try:
            _v2 = make_transcriber(self.ctx).clear_history(timeout=0.05)
        except RuntimeError as _v1:
            QMessageBox.warning(self, '清空转录历史', str(_v1))
            self.result_browser.append(f'⚠ {_v1}')
            return
        except OSError as _v1:
            QMessageBox.warning(self, '清空转录历史', f'历史台账被占用，清空失败（台账未动）：{_v1}')
            return
        self.result_browser.append(f'已清空转录历史 {_v2} 条，可重新转录')

    def _start(self, force: bool=False) -> None:
        if getattr(self, '_busy', False):
            return
        if not tr.installed_version():
            if self._on_install is not None:
                self._on_install()
            self.result_browser.setPlainText(f'WhisperX 未安装，已触发一键安装（锁定 {tr.PINNED_VERSION}，进度看采集页日志）；装完再点开始转写。')
            return
        params = self.params()
        if not tr.model_status(params['model'])['downloaded']:
            _v0 = QMessageBox.question(self, '模型未下载', f"模型 {params['model']} 未下载（{tr.MODEL_SIZES[params['model']]}），现在下载后继续转写？")
            if _v0 != QMessageBox.StandardButton.Yes:
                return
        self._set_busy(True)
        self.result_browser.clear()
        self._item['transcript_status'] = '转写中'
        line_sig, done_sig = (self._line_sig, self._done_sig)
        path = self._item.get('path', '')
        ctx = self.ctx

        def run():
            _v1 = {'ok': False, 'error': '转写异常中断'}
            try:
                with TRANSCRIBE_LOCK:
                    _v1 = make_transcriber(ctx).transcribe(path, force=force, on_progress=lambda ln: safe_emit(line_sig, ln), **params)
            except Exception as _v0:
                _v1 = {'ok': False, 'error': f'转写失败：{_v0}'}
            finally:
                safe_emit(done_sig, _v1)
        threading.Thread(target=run, daemon=True, name='whisperx-dialog').start()

    def _on_result(self, result) -> None:
        self._result = result
        self._set_busy(False)
        if result.get('ok'):
            self._item['transcript_status'] = '完成 ✓'
            self._item['transcript_txt'] = result['txt']
            self.result_browser.setPlainText(result.get('text', ''))
        else:
            self._item['transcript_status'] = '失败'
            self.result_browser.append('转写失败：' + result.get('error', ''))
        if self._on_done is not None:
            self._on_done()

    def _copy(self) -> None:
        from flow_studio.ui.ui_widgets import copy_text
        copy_text(self.result_browser.toPlainText())

    def _save_as(self) -> None:
        _v1, _ = QFileDialog.getSaveFileName(self, '保存文案', '', '文本 (*.txt)')
        if _v1:
            try:
                Path(_v1).write_text(self.result_browser.toPlainText(), encoding='utf-8')
            except OSError as _v0:
                QMessageBox.warning(self, '保存文案', f'保存失败：{_v0}')

    def _open_file(self) -> None:
        _v0 = self._result.get('txt') or self._item.get('transcript_txt')
        if not _v0 or not Path(_v0).is_file():
            QMessageBox.information(self, '打开文件', '暂无转写文件，先完成转写')
            return
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(_v0))
MEDIA_EXTS = {'.mp4', '.mov', '.mkv', '.webm', '.avi', '.mp3', '.wav', '.m4a', '.aac', '.flac', '.ogg'}

class TranscribeWindow(QDialog):
    _line_sig = Signal(str)
    _done_sig = Signal(object)
    _file_sig = Signal(object)

    def __init__(self, ctx=None, parent=None, on_install=None):
        super().__init__(parent)
        self.ctx = ctx
        self._on_install = on_install
        self.files: list[dict] = []
        self._busy = False
        self._installing = False
        self._init_ui()

    def _init_ui(self):
        from PySide6.QtWidgets import QListWidget
        self.setWindowTitle('WhisperX 转录（本地文件）')
        self.setWindowFlags(Qt.WindowType.Window)
        self.resize(720, 620)
        _v7 = QVBoxLayout(self)
        _v7.addWidget(QLabel('把本地音视频文件拖进来，或点「添加文件」批量选择；产物 txt/srt/json 与源文件同目录同名防覆盖。'))
        self.file_list = QListWidget()
        self.file_list.setToolTip('拖拽音视频文件到这里加入队列')
        self.file_list.currentRowChanged.connect(self._show_selected)
        from flow_studio.ui.ui_drop import enable_drop
        enable_drop(self.file_list, {'file'}, lambda paths, _t, _e: self.add_files(paths), extensions=MEDIA_EXTS, hint='松开加入转录队列', on_reject=lambda msg: QMessageBox.warning(self, '拖拽', msg), viewport=True)
        _v7.addWidget(self.file_list, stretch=1)
        _v0 = style_button(QPushButton('添加文件…'))
        _v0.clicked.connect(self._pick_files)
        _v10 = style_button(QPushButton('移除选中'))
        _v10.clicked.connect(self._remove_selected)
        _v2 = style_button(QPushButton('清空队列'))
        _v2.clicked.connect(self._clear)
        self.clear_history_btn = style_button(QPushButton('清空转录历史'))
        self.clear_history_btn.setToolTip('清空判重台账后可重新转录（产物文件不删）')
        self.clear_history_btn.clicked.connect(self._clear_history)
        self.force_check = QCheckBox('强制重转（忽略历史判重）')
        _v7.addLayout(button_row([_v0, _v10, _v2, self.clear_history_btn, self.force_check]))
        from PySide6.QtWidgets import QWidget
        _v6 = QWidget()
        _v5 = form_layout(_v6)
        self.language_combo = LabeledComboBox(tr.LANGUAGES, tooltip='识别语言', category='语言')
        _v5.addRow('语言', self.language_combo)
        _v9 = []
        for _v12 in tr.all_model_status():
            _v9.append((f"{_v12['model']}（{_v12['size_label']}，" + ('已下载）' if _v12['downloaded'] else '未下载）'), _v12['model']))
        self.model_combo = LabeledComboBox(_v9, tooltip='模型越大越准越慢', category='模型')
        _v4 = 'small'
        if self.ctx is not None:
            _v4 = str(self.ctx.config.get('downloader.transcribe_model', 'small'))
        self.model_combo.set_value(_v4)
        _v5.addRow('模型', self.model_combo)
        self.device_combo = make_device_combo(self.ctx)
        _v5.addRow('转写设备', self.device_combo)
        self.diarize_check = QCheckBox('说话人分离（需 HF token）')
        _v5.addRow('说话人', self.diarize_check)
        from flow_studio.ui.ui_widgets import PasswordLineEdit
        self.hf_token_edit = PasswordLineEdit()
        self.hf_token_edit.setPlaceholderText('hf_…')
        _v5.addRow('HF Token', self.hf_token_edit)
        _v7.addWidget(_v6)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        _v7.addWidget(self.progress)
        _v7.addWidget(QLabel('提取结果（选中文件）'))
        self.result_browser = QTextBrowser()
        self.result_browser.setPlaceholderText('转写进度与全文显示在这里')
        _v7.addWidget(self.result_browser, stretch=1)
        self.start_btn = style_button(QPushButton('开始转写队列'), 'primary')
        self.start_btn.clicked.connect(lambda _checked=False: self._start())
        self.install_btn = style_button(QPushButton('一键安装 WhisperX'))
        self.install_btn.clicked.connect(self._install)
        _v8 = style_button(QPushButton('模型管理'))
        _v8.clicked.connect(self._models)
        _v3 = style_button(QPushButton('复制全文'))
        _v3.clicked.connect(lambda: __import__('flow_studio.ui.ui_widgets', fromlist=['copy_text']).copy_text(self.result_browser.toPlainText()))
        _v11 = style_button(QPushButton('保存为…'))
        _v11.clicked.connect(self._save_as)
        self.version_label = QLabel('')
        _v7.addLayout(button_row([self.start_btn, self.install_btn, _v8, _v3, _v11, self.version_label]))
        self.gpu_label = WrapLabel('转写设备探测中…')
        self.gpu_label.setToolTip('常驻 worker 复用模型，批量只加载一次；设备/精度/batch 在设置页 WhisperX 组调整')
        _v7.addWidget(self.gpu_label)
        self._gpu_sig.connect(self._set_gpu_text)
        self._probe_gpu_async()
        self._line_sig.connect(lambda ln: self.result_browser.append(ln))
        self._done_sig.connect(self._on_queue_done)
        self._file_sig.connect(self._on_file_status)
        self._refresh_version()
        if self.ctx is not None:
            from flow_studio.ui.edge_hide import EdgeHide, set_always_on_top
            _v1 = self.ctx.config
            self.edge_hide = EdgeHide(self, enabled=bool(_v1.get('general.mini_edge_hide', True)))
            set_always_on_top(self, bool(_v1.get('general.mini_always_on_top', False)))

    def _sync_action_buttons(self) -> None:
        _v0 = bool(self._busy or self._installing)
        if hasattr(self, 'start_btn'):
            self.start_btn.setEnabled(not _v0)
        if hasattr(self, 'clear_history_btn'):
            self.clear_history_btn.setEnabled(not _v0)
        if hasattr(self, 'install_btn'):
            self.install_btn.setEnabled(not _v0)

    def set_installing(self, installing: bool) -> None:
        self._installing = bool(installing)
        self._sync_action_buttons()

    def _set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self._sync_action_buttons()
        if hasattr(self, 'progress'):
            self.progress.setVisible(bool(busy))

    def _refresh_version(self, refresh: bool=False) -> None:
        _v1 = tr.whisperx_status(refresh=refresh)
        self.version_label.setText(f"WhisperX {_v1['version'] or '已安装'}" if _v1['installed'] else f'未安装（锁定 {tr.PINNED_VERSION}）')
        if self.ctx is not None and hasattr(self, 'device_combo'):
            self.device_combo.set_value(str(self.ctx.config.get('downloader.transcribe_device', 'auto') or 'auto'))
        _v0 = getattr(self._on_install, '__self__', None)
        if _v0 is not None and hasattr(_v0, '_installing'):
            self._installing = bool(_v0._installing)
        self._sync_action_buttons()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._refresh_version(refresh=True)
        self._probe_gpu_async()
    _gpu_sig = Signal(str)

    def _set_gpu_text(self, text: str) -> None:
        self.gpu_label.setText(text)

    def _probe_gpu_async(self) -> None:

        def run():
            try:
                _v1 = tr.probe_gpu().get('status_text', '')
            except Exception as _v0:
                _v1 = f'GPU 探测失败：{_v0}'
            safe_emit(self._gpu_sig, _v1)
        threading.Thread(target=run, daemon=True, name='whisperx-gpu-probe').start()

    def add_files(self, paths) -> int:
        _v0 = 0
        _v2 = {_v1['path'] for _v1 in self.files}
        for _v4 in paths:
            _v3 = Path(_v4)
            if str(_v3) in _v2 or _v3.suffix.lower() not in MEDIA_EXTS:
                continue
            self.files.append({'path': str(_v3), 'status': '排队', 'txt': '', 'text': ''})
            _v2.add(str(_v3))
            _v0 += 1
        self._refresh_list()
        return _v0

    def _refresh_list(self) -> None:
        self.file_list.clear()
        for _v0 in self.files:
            self.file_list.addItem(f"[{_v0['status']}] {Path(_v0['path']).name}")

    def _pick_files(self) -> None:
        _v0, _ = QFileDialog.getOpenFileNames(self, '选择音视频文件', '', '音视频 (*.mp4 *.mov *.mkv *.webm *.avi *.mp3 *.wav *.m4a *.aac *.flac *.ogg)')
        if _v0:
            self.add_files(_v0)

    def _remove_selected(self) -> None:
        _v0 = self.file_list.currentRow()
        if 0 <= _v0 < len(self.files) and (not self._busy):
            self.files.pop(_v0)
            self._refresh_list()

    def _clear(self) -> None:
        if not self._busy:
            self.files.clear()
            self._refresh_list()
            self.result_browser.clear()

    def _show_selected(self, row: int) -> None:
        if 0 <= row < len(self.files):
            _v0 = self.files[row].get('text', '')
            if _v0:
                self.result_browser.setPlainText(_v0)

    def _install(self) -> None:
        if self._on_install is not None:
            self.set_installing(True)
            self._on_install()
            _v0 = getattr(self._on_install, '__self__', None)
            if _v0 is not None and hasattr(_v0, '_installing'):
                self.set_installing(bool(_v0._installing))
            self.result_browser.append('已触发一键安装（进度看采集页日志），装完自动检测')
        else:
            self.result_browser.append(tr.INSTALL_HINT)

    def _models(self) -> None:
        ModelManagerDialog(self, on_install=self._on_install).exec()
        self._refresh_version()

    def params(self) -> dict:
        return {'model': self.model_combo.value(), 'language': self.language_combo.value(), 'device': self.device_combo.value(), 'diarize': self.diarize_check.isChecked(), 'hf_token': self.hf_token_edit.text().strip(), 'force': self.force_check.isChecked()}

    def _clear_history(self) -> None:
        _v0 = QMessageBox.question(self, '清空转录历史', '清空转录历史判重台账？\n清后同文件可重新转录，产物文件不删。')
        if _v0 != QMessageBox.StandardButton.Yes:
            return
        try:
            _v2 = make_transcriber(self.ctx).clear_history(timeout=0.05)
        except RuntimeError as _v1:
            QMessageBox.warning(self, '清空转录历史', str(_v1))
            self.result_browser.append(f'⚠ {_v1}')
            return
        except OSError as _v1:
            QMessageBox.warning(self, '清空转录历史', f'历史台账被占用，清空失败（台账未动）：{_v1}')
            return
        self.result_browser.append(f'已清空转录历史 {_v2} 条，可重新转录')

    def _start(self) -> None:
        if self._busy or self._installing:
            return
        if not self.files:
            QMessageBox.information(self, '转录', '先拖入或添加本地音视频文件')
            return
        if not tr.installed_version():
            self._install()
            return
        params = self.params()
        if not tr.model_status(params['model'])['downloaded']:
            _v0 = QMessageBox.question(self, '模型未下载', f"模型 {params['model']} 未下载（{tr.MODEL_SIZES[params['model']]}），现在下载后继续？")
            if _v0 != QMessageBox.StandardButton.Yes:
                return
        self._set_busy(True)
        line_sig, done_sig = (self._line_sig, self._done_sig)
        file_sig = self._file_sig
        paths = [_v1['path'] for _v1 in self.files]
        ctx = self.ctx

        def run():
            try:
                with TRANSCRIBE_LOCK:

                    def on_file(path, status, result):
                        if status == '开始':
                            safe_emit(file_sig, {'path': path, 'status': '转写中'})
                            safe_emit(line_sig, f'转写开始 {Path(path).name}')
                        elif status == '完成':
                            safe_emit(file_sig, {'path': path, 'status': '完成 ✓', 'txt': result['txt'], 'text': result.get('text', '')})
                            safe_emit(line_sig, f"转写成功 -> {result['txt']}")
                        else:
                            safe_emit(file_sig, {'path': path, 'status': '失败'})
                            safe_emit(line_sig, '转写失败：' + (result or {}).get('error', ''))
                    make_transcriber(ctx).transcribe_many(paths, on_file=on_file, on_progress=lambda ln: safe_emit(line_sig, ln), **params)
            finally:
                safe_emit(done_sig, {'ok': True})
        threading.Thread(target=run, daemon=True, name='whisperx-window').start()

    def _on_file_status(self, update: dict) -> None:
        for _v0 in self.files:
            if _v0['path'] == update.get('path'):
                _v0['status'] = update.get('status', _v0['status'])
                if update.get('txt'):
                    _v0['txt'] = update['txt']
                if update.get('text'):
                    _v0['text'] = update['text']
                break
        self._refresh_list()

    def _on_queue_done(self, _result) -> None:
        self._set_busy(False)
        self._refresh_list()
        self._refresh_version()
        for _v1, _v0 in enumerate(self.files):
            if _v0.get('text'):
                self.file_list.setCurrentRow(_v1)
                self.result_browser.setPlainText(_v0['text'])
                break

    def _save_as(self) -> None:
        _v1, _ = QFileDialog.getSaveFileName(self, '保存文案', '', '文本 (*.txt)')
        if _v1:
            try:
                Path(_v1).write_text(self.result_browser.toPlainText(), encoding='utf-8')
            except OSError as _v0:
                QMessageBox.warning(self, '保存文案', f'保存失败：{_v0}')
