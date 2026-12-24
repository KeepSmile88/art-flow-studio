#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import logging
import threading
from pathlib import Path
from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import QCheckBox, QComboBox, QFileDialog, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget
from flow_studio.core import picture_splitter as ps
from flow_studio.ui.ui_drop import enable_drop
from flow_studio.ui.ui_widgets import style_button
_log = logging.getLogger('flow_studio.ui_picture_splitter')
_GRID_PRESETS: list[tuple[str, int, int]] = [('3 × 3 九宫格（默认）', 3, 3), ('2 × 2 四宫格', 2, 2), ('2 × 3 两行三列', 2, 3), ('3 × 2 三行两列', 3, 2), ('1 × 2 左右两拼', 1, 2), ('2 × 1 上下两拼', 2, 1), ('4 × 4 十六宫格', 4, 4)]

class PictureSplitterWorker(QThread):
    progress = Signal(int, str)
    file_status = Signal(int, str)
    file_result = Signal(int, object)
    error = Signal(str)
    batch_finished = Signal(int, int, bool)

    def __init__(self, file_paths: list[str], output_dir: str, *, rows: int=3, cols: int=3, strip_border: int=0, skip_split_line: bool=True, save_preview: bool=True, parent=None) -> None:
        super().__init__(parent)
        self._file_paths = list(file_paths)
        self._output_dir = output_dir
        self._rows = rows
        self._cols = cols
        self._strip_border = strip_border
        self._skip_split_line = skip_split_line
        self._save_preview = save_preview
        self._cancel_event = threading.Event()

    def request_cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        _v11 = max(1, len(self._file_paths))
        _v10 = 0
        _v3 = 0
        _v1 = False
        for _v4, _v5 in enumerate(self._file_paths):
            if self._cancel_event.is_set():
                _v1 = True
                self.file_status.emit(_v4, '⏹ 已取消')
                continue
            _v7 = Path(_v5)
            _v9 = ps.sanitize_subdir_name(_v7.stem, fallback=f'img_{_v4 + 1}')
            self.file_status.emit(_v4, '🔍 分析切分中…')
            self.progress.emit(int(_v4 * 100 / _v11), f'正在处理：{_v7.name} ({_v4 + 1}/{_v11})')
            try:
                _v0 = Path(self._output_dir).expanduser().resolve() if self._output_dir else (_v7.parent / 'split_out').resolve()
                _v8 = _v0 / _v9
                _v6 = ps.split_image(_v7, rows=self._rows, cols=self._cols, output_dir=_v8, strip_border=self._strip_border, skip_split_line=self._skip_split_line, save_preview=self._save_preview)
                _v10 += 1
                self.file_status.emit(_v4, f'✅ 完成 ({len(_v6.saved_paths)} 张 · {_v6.img_type})')
                self.file_result.emit(_v4, _v6)
            except Exception as _v2:
                _v3 += 1
                _log.warning('图片切分失败 %s：%s', _v5, _v2, exc_info=True)
                self.file_status.emit(_v4, f'❌ 失败：{str(_v2)[:40]}')
                self.error.emit(f'处理 {_v7.name} 失败：{_v2}')
        self.progress.emit(100, '已停止' if _v1 else '切分完成')
        self.batch_finished.emit(_v10, _v3, _v1)

class PictureSplitterWindow(QWidget):

    def __init__(self, ctx=None, parent=None, *, on_send_upscale=None, on_send_color_studio=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.on_send_upscale = on_send_upscale
        self.on_send_color_studio = on_send_color_studio
        self._files: list[str] = []
        self._results: dict[int, ps.SplitResult] = {}
        self._worker: PictureSplitterWorker | None = None
        self._last_output_dir: str = ''
        self._init_ui()

    def _init_ui(self) -> None:
        self.setWindowTitle('AFS · 智能图片切分工具（多信号自适应九宫格/自定义行列）')
        self.resize(1100, 720)
        _v8 = QVBoxLayout(self)
        _v8.setContentsMargins(12, 12, 12, 12)
        _v8.setSpacing(8)
        _v12 = QGroupBox('待切分图片与输出目录（支持直接拖拽图片或目录进窗口）')
        _v13 = QVBoxLayout(_v12)
        _v10 = QHBoxLayout()
        self.btn_add_files = style_button(QPushButton('添加图片…'))
        self.btn_add_files.clicked.connect(self._pick_files)
        _v10.addWidget(self.btn_add_files)
        self.btn_add_dir = style_button(QPushButton('添加目录…'))
        self.btn_add_dir.clicked.connect(self._pick_dir)
        _v10.addWidget(self.btn_add_dir)
        self.btn_remove = style_button(QPushButton('移除选中'))
        self.btn_remove.clicked.connect(self._remove_selected)
        _v10.addWidget(self.btn_remove)
        self.btn_clear = style_button(QPushButton('清空列表'))
        self.btn_clear.clicked.connect(self._clear_files)
        _v10.addWidget(self.btn_clear)
        _v10.addStretch(1)
        _v10.addWidget(QLabel('输出目录:'))
        self.edit_output_dir = QLineEdit()
        self.edit_output_dir.setPlaceholderText('留空则在每张原图旁自动建 split_out/<文件名>/')
        self.edit_output_dir.setMinimumWidth(280)
        _v10.addWidget(self.edit_output_dir, 1)
        self.btn_pick_out = style_button(QPushButton('浏览…'))
        self.btn_pick_out.clicked.connect(self._pick_output_dir)
        _v10.addWidget(self.btn_pick_out)
        _v13.addLayout(_v10)
        _v9 = QHBoxLayout()
        _v9.addWidget(QLabel('常用网格:'))
        self.cmb_preset = QComboBox()
        for _v2, _v5, _v1 in _GRID_PRESETS:
            self.cmb_preset.addItem(_v2, (_v5, _v1))
        self.cmb_preset.currentIndexChanged.connect(self._on_preset_changed)
        _v9.addWidget(self.cmb_preset)
        _v9.addWidget(QLabel('行数:'))
        self.spin_rows = QSpinBox()
        self.spin_rows.setRange(1, 12)
        self.spin_rows.setValue(3)
        _v9.addWidget(self.spin_rows)
        _v9.addWidget(QLabel('列数:'))
        self.spin_cols = QSpinBox()
        self.spin_cols.setRange(1, 12)
        self.spin_cols.setValue(3)
        _v9.addWidget(self.spin_cols)
        _v9.addWidget(QLabel('内缩去边:'))
        self.spin_strip = QSpinBox()
        self.spin_strip.setRange(0, 64)
        self.spin_strip.setValue(0)
        self.spin_strip.setSuffix(' px')
        self.spin_strip.setToolTip('切分后每条边再向内缩 N 像素，彻底去除残留边线')
        _v9.addWidget(self.spin_strip)
        self.chk_skip_line = QCheckBox('自动检测并剔除分割线')
        self.chk_skip_line.setChecked(True)
        _v9.addWidget(self.chk_skip_line)
        self.chk_preview = QCheckBox('生成分割线预览图')
        self.chk_preview.setChecked(True)
        _v9.addWidget(self.chk_preview)
        _v9.addStretch(1)
        _v13.addLayout(_v9)
        _v8.addWidget(_v12)
        _v11 = QSplitter(Qt.Orientation.Horizontal)
        _v4 = QWidget()
        _v3 = QVBoxLayout(_v4)
        _v3.setContentsMargins(0, 0, 0, 0)
        _v3.addWidget(QLabel('待切分图片队列（点击已完成行可在右侧查看红蓝分割线预览）'))
        self.tbl_files = QTableWidget(0, 3)
        self.tbl_files.setHorizontalHeaderLabels(['文件名', '原图路径', '状态'])
        self.tbl_files.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl_files.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_files.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_files.currentCellChanged.connect(self._on_row_selected)
        _v3.addWidget(self.tbl_files)
        _v11.addWidget(_v4)
        _v7 = QWidget()
        _v6 = QVBoxLayout(_v7)
        _v6.setContentsMargins(0, 0, 0, 0)
        self.lbl_preview_info = QLabel('分割预览：完成切分后点击左侧条目查看分割线效果')
        self.lbl_preview_info.setWordWrap(True)
        _v6.addWidget(self.lbl_preview_info)
        self.lbl_preview_img = QLabel('暂无预览图')
        self.lbl_preview_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_preview_img.setMinimumSize(340, 340)
        self.lbl_preview_img.setStyleSheet('QLabel { border: 1px dashed #888; border-radius: 6px; padding: 8px; }')
        _v6.addWidget(self.lbl_preview_img, 1)
        _v11.addWidget(_v7)
        _v11.setSizes([580, 480])
        _v8.addWidget(_v11, 1)
        _v0 = QHBoxLayout()
        self.btn_start = style_button(QPushButton('▶ 开始智能切分'), 'primary')
        self.btn_start.clicked.connect(self.start_batch)
        _v0.addWidget(self.btn_start)
        self.btn_stop = style_button(QPushButton('⏹ 停止'))
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop_batch)
        _v0.addWidget(self.btn_stop)
        self.btn_open_out = style_button(QPushButton('📂 打开输出目录'))
        self.btn_open_out.clicked.connect(self._open_output_dir)
        _v0.addWidget(self.btn_open_out)
        self.btn_send_upscale = style_button(QPushButton('送入本地 2K 放大'))
        self.btn_send_upscale.setEnabled(False)
        self.btn_send_upscale.clicked.connect(self._send_results_to_upscale)
        _v0.addWidget(self.btn_send_upscale)
        self.btn_send_color = style_button(QPushButton('送入调色工作台'))
        self.btn_send_color.setEnabled(False)
        self.btn_send_color.clicked.connect(self._send_results_to_color)
        _v0.addWidget(self.btn_send_color)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        _v0.addWidget(self.progress, 1)
        _v8.addLayout(_v0)
        self.lbl_status = QLabel('就绪：拖入或添加拼图/宫格大图，选择行列数后点击「开始智能切分」。')
        _v8.addWidget(self.lbl_status)
        enable_drop(self, {'image', 'dir'}, lambda paths, *_: self.add_files(paths), hint='松开添加待切分图片或目录')

    def add_files(self, paths: list[str | Path]) -> int:
        _v4 = {_v6.lower() for _v6 in self._files}
        _v0 = 0
        for _v7 in paths or []:
            _v6 = Path(_v7).expanduser().resolve()
            _v2: list[Path] = []
            if _v6.is_file() and _v6.suffix.lower() in ps.SUPPORTED_IMAGE_EXTS:
                _v2.append(_v6)
            elif _v6.is_dir():
                for _v3 in sorted(_v6.iterdir()):
                    if _v3.is_file() and _v3.suffix.lower() in ps.SUPPORTED_IMAGE_EXTS:
                        _v2.append(_v3.resolve())
            for _v1 in _v2:
                _v5 = str(_v1).lower()
                if _v5 not in _v4:
                    _v4.add(_v5)
                    self._files.append(str(_v1))
                    _v8 = self.tbl_files.rowCount()
                    self.tbl_files.insertRow(_v8)
                    self.tbl_files.setItem(_v8, 0, QTableWidgetItem(_v1.name))
                    self.tbl_files.setItem(_v8, 1, QTableWidgetItem(str(_v1)))
                    self.tbl_files.setItem(_v8, 2, QTableWidgetItem('待切分'))
                    _v0 += 1
        if _v0:
            self.lbl_status.setText(f'已添加 {_v0} 张图片，当前队列共 {len(self._files)} 张。')
        return _v0

    def _pick_files(self) -> None:
        _v0, _ = QFileDialog.getOpenFileNames(self, '选择待切分的拼图/宫格图片', '', '图片文件 (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)')
        if _v0:
            self.add_files(_v0)

    def _pick_dir(self) -> None:
        _v0 = QFileDialog.getExistingDirectory(self, '选择包含待切分图片的目录')
        if _v0:
            self.add_files([_v0])

    def _pick_output_dir(self) -> None:
        _v0 = QFileDialog.getExistingDirectory(self, '选择切分输出根目录', self.edit_output_dir.text().strip())
        if _v0:
            self.edit_output_dir.setText(_v0)

    def _on_preset_changed(self) -> None:
        _v0 = self.cmb_preset.currentData()
        if isinstance(_v0, tuple) and len(_v0) == 2:
            self.spin_rows.setValue(int(_v0[0]))
            self.spin_cols.setValue(int(_v0[1]))

    def _remove_selected(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        _v2 = sorted({_v0.row() for _v0 in self.tbl_files.selectedIndexes()}, reverse=True)
        for _v1 in _v2:
            if 0 <= _v1 < len(self._files):
                self._files.pop(_v1)
                self.tbl_files.removeRow(_v1)
        self._results.clear()
        self._sync_send_buttons()

    def _clear_files(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self._files.clear()
        self._results.clear()
        self.tbl_files.setRowCount(0)
        self.lbl_preview_img.setPixmap(QPixmap())
        self.lbl_preview_img.setText('暂无预览图')
        self.lbl_preview_info.setText('分割预览：完成切分后点击左侧条目查看分割线效果')
        self._sync_send_buttons()

    def start_batch(self) -> bool:
        if self._worker is not None and self._worker.isRunning():
            return False
        if not self._files:
            QMessageBox.information(self, '智能图片切分', '请先添加至少 1 张待切分图片。')
            return False
        self._results.clear()
        self._sync_send_buttons()
        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.progress.setValue(0)
        _v0 = self.edit_output_dir.text().strip()
        _v1 = PictureSplitterWorker(self._files, _v0, rows=self.spin_rows.value(), cols=self.spin_cols.value(), strip_border=self.spin_strip.value(), skip_split_line=self.chk_skip_line.isChecked(), save_preview=self.chk_preview.isChecked(), parent=self)
        _v1.progress.connect(self._on_progress)
        _v1.file_status.connect(self._on_file_status)
        _v1.file_result.connect(self._on_file_result)
        _v1.error.connect(self._on_error)
        _v1.batch_finished.connect(self._on_batch_finished)
        _v1.finished.connect(lambda w=_v1: self._on_worker_cleanup(w))
        self._worker = _v1
        _v1.start()
        return True

    def stop_batch(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self.btn_stop.setEnabled(False)
            self._worker.request_cancel()
            self.lbl_status.setText('正在请求停止切分队列…')

    def _on_progress(self, pct: int, msg: str) -> None:
        self.progress.setValue(pct)
        self.lbl_status.setText(msg)

    def _on_file_status(self, row: int, status: str) -> None:
        if 0 <= row < self.tbl_files.rowCount():
            self.tbl_files.setItem(row, 2, QTableWidgetItem(status))

    def _on_file_result(self, row: int, res: ps.SplitResult) -> None:
        self._results[row] = res
        self._last_output_dir = res.output_dir
        self._sync_send_buttons()
        if self.tbl_files.currentRow() in (-1, row):
            self._show_preview(res)

    def _on_error(self, msg: str) -> None:
        self.lbl_status.setText(msg)

    def _on_batch_finished(self, succeeded: int, failed: int, cancelled: bool) -> None:
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)
        _v0 = '已停止' if cancelled else '切分完成'
        self.lbl_status.setText(f'{_v0}：成功 {succeeded} 张，失败 {failed} 张。点击左侧条目可查看红蓝分割线预览。')
        self._sync_send_buttons()

    def _on_worker_cleanup(self, worker: PictureSplitterWorker) -> None:
        if self._worker is worker:
            self._worker = None
        worker.deleteLater()

    def _on_row_selected(self, row: int, *_extra) -> None:
        _v0 = self._results.get(row)
        if _v0 is not None:
            self._show_preview(_v0)

    def _show_preview(self, res: ps.SplitResult) -> None:
        self.lbl_preview_info.setText(f'原图：{res.image_size} · 类型：{res.img_type} · 行策略：{res.row_method} ({res.row_conf:.2f}) · 列策略：{res.col_method} ({res.col_conf:.2f}) · 产出 {len(res.saved_paths)} 张')
        if res.preview_path and Path(res.preview_path).is_file():
            _v0 = QPixmap(res.preview_path)
            if not _v0.isNull():
                _v1 = _v0.scaled(self.lbl_preview_img.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                self.lbl_preview_img.setPixmap(_v1)
                return
        self.lbl_preview_img.setPixmap(QPixmap())
        self.lbl_preview_img.setText('未生成预览图')

    def _all_saved_outputs(self) -> list[str]:
        _v1: list[str] = []
        for _v0 in sorted(self._results.keys()):
            _v1.extend(self._results[_v0].saved_paths)
        return _v1

    def _sync_send_buttons(self) -> None:
        _v0 = bool(self._all_saved_outputs())
        self.btn_send_upscale.setEnabled(_v0 and callable(self.on_send_upscale))
        self.btn_send_color.setEnabled(_v0 and callable(self.on_send_color_studio))

    def _open_output_dir(self) -> None:
        _v0 = self._last_output_dir or self.edit_output_dir.text().strip()
        if not _v0 and self._files:
            _v0 = str(Path(self._files[0]).parent / 'split_out')
        if _v0 and Path(_v0).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(_v0))
        else:
            QMessageBox.information(self, '打开输出目录', '尚未生成切分输出目录。')

    def _send_results_to_upscale(self) -> None:
        _v0 = self._all_saved_outputs()
        if _v0 and callable(self.on_send_upscale):
            self.on_send_upscale(_v0)

    def _send_results_to_color(self) -> None:
        _v0 = self._all_saved_outputs()
        if _v0 and callable(self.on_send_color_studio):
            self.on_send_color_studio(_v0)

    def closeEvent(self, event) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_cancel()
            self._worker.wait(1500)
        super().closeEvent(event)
