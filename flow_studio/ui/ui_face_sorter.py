#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import threading
from pathlib import Path
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget
from flow_studio.core import face_sorter as fs

class FaceSortPlanWorker(QThread):
    progress_changed = Signal(int, int, str)
    plan_ready = Signal(object)
    failed = Signal(str)

    def __init__(self, inputs: list[str], output_dir: str, config: fs.SortConfig, cancel_event: threading.Event) -> None:
        super().__init__()
        self._inputs = list(inputs)
        self._output_dir = output_dir
        self._config = config
        self._cancel_event = cancel_event

    def run(self) -> None:
        try:
            _v1 = fs.plan_face_sort(self._inputs, self._output_dir, self._config, progress_cb=lambda cur, tot, msg: self.progress_changed.emit(cur, tot, msg), cancel_event=self._cancel_event)
            self.plan_ready.emit(_v1)
        except Exception as _v0:
            self.failed.emit(str(_v0))

class FaceSortExecuteWorker(QThread):
    progress_changed = Signal(int, int, str)
    executed = Signal(object)
    failed = Signal(str)

    def __init__(self, plan: fs.SortPlan, cancel_event: threading.Event) -> None:
        super().__init__()
        self._plan = plan
        self._cancel_event = cancel_event

    def run(self) -> None:
        try:
            _v1 = fs.execute_sort_plan(self._plan, progress_cb=lambda cur, tot, msg: self.progress_changed.emit(cur, tot, msg), cancel_event=self._cancel_event)
            self.executed.emit(_v1)
        except Exception as _v0:
            self.failed.emit(str(_v0))

class FaceSortUndoWorker(QThread):
    undone = Signal(dict)
    failed = Signal(str)

    def __init__(self, tx_file: str) -> None:
        super().__init__()
        self._tx_file = tx_file

    def run(self) -> None:
        try:
            _v1 = fs.undo_sort_transaction(self._tx_file)
            self.undone.emit(_v1)
        except Exception as _v0:
            self.failed.emit(str(_v0))

class FaceSorterWindow(QWidget):

    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._plan: fs.SortPlan | None = None
        self._last_tx_file: str = ''
        self._worker: QThread | None = None
        self._cancel_event = threading.Event()
        self._syncing_cluster_table = False
        self._init_ui()

    def _init_ui(self) -> None:
        self.setWindowTitle('AFS · 智能人脸与零样本语义双引擎分拣器')
        self.resize(1120, 740)
        _v9 = QVBoxLayout(self)
        _v9.setContentsMargins(12, 12, 12, 12)
        _v9.setSpacing(8)
        _v3 = QGroupBox('素材来源与归档目录')
        _v4 = QVBoxLayout(_v3)
        _v14 = QHBoxLayout()
        _v14.addWidget(QLabel('待分拣目录:'))
        self.edit_source_dir = QLineEdit()
        self.edit_source_dir.setPlaceholderText('选择包含待分拣人物图片的目录…')
        _v14.addWidget(self.edit_source_dir, 1)
        self.btn_pick_src = QPushButton('选择来源目录…')
        self.btn_pick_src.clicked.connect(self._pick_source_dir)
        _v14.addWidget(self.btn_pick_src)
        _v4.addLayout(_v14)
        _v10 = QHBoxLayout()
        _v10.addWidget(QLabel('归档输出目录:'))
        self.edit_output_dir = QLineEdit()
        self.edit_output_dir.setPlaceholderText('留空则在来源目录下自动创建 sorted_by_face 子目录…')
        _v10.addWidget(self.edit_output_dir, 1)
        self.btn_pick_dst = QPushButton('选择输出目录…')
        self.btn_pick_dst.clicked.connect(self._pick_output_dir)
        _v10.addWidget(self.btn_pick_dst)
        _v4.addLayout(_v10)
        _v9.addWidget(_v3)
        _v1 = QGroupBox('双引擎参数与语义归档模式')
        _v2 = QVBoxLayout(_v1)
        _v11 = QHBoxLayout()
        _v11.addWidget(QLabel('归档模式:'))
        self.cmb_mode = QComboBox()
        self.cmb_mode.addItem('模式 A：以人为核心（人物_001_蓝衣女/）', fs.MODE_PERSON_FIRST)
        self.cmb_mode.addItem('模式 B：以语义为核心（蓝衣女/人物_001/）', fs.MODE_SEMANTIC_FIRST)
        self.cmb_mode.currentIndexChanged.connect(self._rebuild_preview_from_cache)
        _v11.addWidget(self.cmb_mode, 1)
        _v11.addWidget(QLabel('人脸聚类阈值:'))
        self.spin_sim = QDoubleSpinBox()
        self.spin_sim.setRange(0.2, 0.9)
        self.spin_sim.setSingleStep(0.02)
        self.spin_sim.setValue(fs.DEFAULT_FACE_SIMILARITY_THRESHOLD)
        _v11.addWidget(self.spin_sim)
        self.chk_split_outfit = QCheckBox('同人不同装建子夹')
        self.chk_split_outfit.toggled.connect(self._rebuild_preview_from_cache)
        _v11.addWidget(self.chk_split_outfit)
        self.chk_move = QCheckBox('移动文件（不勾则复制）')
        self.chk_move.setChecked(True)
        _v11.addWidget(self.chk_move)
        _v2.addLayout(_v11)
        _v13 = QHBoxLayout()
        _v13.addWidget(QLabel('自定义语义词库:'))
        self.edit_custom_tags = QLineEdit()
        self.edit_custom_tags.setPlaceholderText('可选，逗号分隔，如：西装, 长裙, 眼镜, 麦克风, 礼拜堂, 海边')
        _v13.addWidget(self.edit_custom_tags, 1)
        _v13.addWidget(QLabel('语义标签过滤:'))
        self.edit_filter_tags = QLineEdit()
        self.edit_filter_tags.setPlaceholderText('可选，仅归档命中标签（如：蓝衣女, 眼镜）')
        self.edit_filter_tags.editingFinished.connect(self._rebuild_preview_from_cache)
        _v13.addWidget(self.edit_filter_tags, 1)
        _v2.addLayout(_v13)
        _v12 = QHBoxLayout()
        self.chk_siglip = QCheckBox('启用 SigLIP 零样本语义（未下载自动降级 OpenCV 躯干取色）')
        self.chk_siglip.setChecked(True)
        _v12.addWidget(self.chk_siglip)
        self.chk_auto_dl = QCheckBox('按需自动下载锁定权重 (SHA-256 校验)')
        self.chk_auto_dl.setChecked(False)
        _v12.addWidget(self.chk_auto_dl)
        self.chk_sidecars = QCheckBox('同步迁移 .grade.json 等伴生配方')
        self.chk_sidecars.setChecked(True)
        _v12.addWidget(self.chk_sidecars)
        _v12.addStretch(1)
        _v2.addLayout(_v12)
        _v9.addWidget(_v1)
        _v15 = QSplitter(Qt.Orientation.Horizontal)
        _v6 = QWidget()
        _v5 = QVBoxLayout(_v6)
        _v5.setContentsMargins(0, 0, 0, 0)
        _v5.addWidget(QLabel('人物聚类汇总（双击「目标文件夹名」可实时自定义改名）'))
        self.tbl_clusters = QTableWidget(0, 4)
        self.tbl_clusters.setHorizontalHeaderLabels(['编号', '目标文件夹名（可改）', '主衣装/角色', '张数'])
        self.tbl_clusters.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl_clusters.itemChanged.connect(self._on_cluster_name_edited)
        _v5.addWidget(self.tbl_clusters)
        _v15.addWidget(_v6)
        _v8 = QWidget()
        _v7 = QVBoxLayout(_v8)
        _v7.setContentsMargins(0, 0, 0, 0)
        _v7.addWidget(QLabel('文件归档预览（执行前不改动磁盘文件）'))
        self.tbl_moves = QTableWidget(0, 5)
        self.tbl_moves.setHorizontalHeaderLabels(['源文件名', '人物', '语义标签', '目标相对目录', '伴生数'])
        self.tbl_moves.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tbl_moves.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tbl_moves.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        _v7.addWidget(self.tbl_moves)
        _v15.addWidget(_v8)
        _v15.setSizes([410, 690])
        _v9.addWidget(_v15, 1)
        _v0 = QHBoxLayout()
        self.btn_plan = QPushButton('1. 分析并预览分拣方案')
        self.btn_plan.clicked.connect(self._start_plan)
        _v0.addWidget(self.btn_plan)
        self.btn_stop = QPushButton('停止')
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._cancel_running)
        _v0.addWidget(self.btn_stop)
        self.btn_execute = QPushButton('2. 执行分拣归档')
        self.btn_execute.setEnabled(False)
        self.btn_execute.clicked.connect(self._start_execute)
        _v0.addWidget(self.btn_execute)
        self.btn_undo = QPushButton('一键撤销上次分拣')
        self.btn_undo.setEnabled(False)
        self.btn_undo.clicked.connect(self._start_undo)
        _v0.addWidget(self.btn_undo)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        _v0.addWidget(self.progress, 1)
        _v9.addLayout(_v0)
        self.lbl_status = QLabel('就绪：选择图片目录后点击「1. 分析并预览分拣方案」。')
        _v9.addWidget(self.lbl_status)

    def set_source_dir(self, path: str | Path) -> None:
        _v0 = str(Path(path).expanduser().resolve())
        self.edit_source_dir.setText(_v0)

    def _pick_source_dir(self) -> None:
        _v0 = QFileDialog.getExistingDirectory(self, '选择待分拣图片目录', self.edit_source_dir.text().strip())
        if _v0:
            self.edit_source_dir.setText(_v0)

    def _pick_output_dir(self) -> None:
        _v0 = QFileDialog.getExistingDirectory(self, '选择归档输出目录', self.edit_output_dir.text().strip())
        if _v0:
            self.edit_output_dir.setText(_v0)

    def _build_config(self) -> fs.SortConfig:
        _v0: dict[int, str] = {}
        if self._plan is not None:
            _v0 = dict(self._plan.config.custom_folder_names)
        return fs.SortConfig(archive_mode=str(self.cmb_mode.currentData() or fs.MODE_PERSON_FIRST), split_by_outfit=self.chk_split_outfit.isChecked(), face_similarity_threshold=float(self.spin_sim.value()), custom_tags=fs.parse_tag_list(self.edit_custom_tags.text()), filter_tags=fs.parse_tag_list(self.edit_filter_tags.text()), use_siglip=self.chk_siglip.isChecked(), auto_download_models=self.chk_auto_dl.isChecked(), move_files=self.chk_move.isChecked(), include_sidecars=self.chk_sidecars.isChecked(), custom_folder_names=_v0)

    def _set_busy(self, busy: bool) -> None:
        self.btn_plan.setEnabled(not busy)
        self.btn_stop.setEnabled(busy)
        self.btn_execute.setEnabled(not busy and self._plan is not None and bool(self._plan.moves))
        self.btn_undo.setEnabled(not busy and bool(self._last_tx_file))

    def _cancel_running(self) -> None:
        self._cancel_event.set()
        self.lbl_status.setText('正在请求停止当前后台任务…')

    def _start_plan(self) -> None:
        _v1 = self.edit_source_dir.text().strip()
        if not _v1 or not Path(_v1).exists():
            QMessageBox.warning(self, '提示', '请先选择有效的待分拣图片目录。')
            return
        _v0 = self.edit_output_dir.text().strip() or str(Path(_v1) / 'sorted_by_face')
        self.edit_output_dir.setText(_v0)
        self._cancel_event.clear()
        self._set_busy(True)
        self.progress.setValue(0)
        self.lbl_status.setText('正在后台执行人脸聚类与零样本语义分析…')
        _v2 = FaceSortPlanWorker([_v1], _v0, self._build_config(), self._cancel_event)
        _v2.progress_changed.connect(self._on_progress)
        _v2.plan_ready.connect(self._on_plan_ready)
        _v2.failed.connect(self._on_worker_failed)
        _v2.finished.connect(self._on_worker_finished)
        self._worker = _v2
        _v2.start()

    def _on_progress(self, cur: int, tot: int, msg: str) -> None:
        if tot > 0:
            self.progress.setValue(int(cur * 100 / tot))
        self.lbl_status.setText(msg)

    def _on_plan_ready(self, plan: fs.SortPlan) -> None:
        self._plan = plan
        self._render_plan(plan)
        self.progress.setValue(100)
        self.lbl_status.setText(f'预览就绪：共 {plan.total_images} 张（人脸 {plan.face_detected_count} / 无人脸 {plan.no_face_count}，聚类 {plan.person_count} 人）· {plan.face_backend} / {plan.semantic_backend} · {plan.elapsed_sec:.2f}s')

    def _render_plan(self, plan: fs.SortPlan) -> None:
        self._syncing_cluster_table = True
        try:
            self.tbl_clusters.setRowCount(len(plan.clusters))
            for _v6, _v0 in enumerate(plan.clusters):
                _v2 = QTableWidgetItem(f'人物_{_v0.person_id:03d}')
                _v2.setFlags(_v2.flags() & ~Qt.ItemFlag.ItemIsEditable)
                _v2.setData(Qt.ItemDataRole.UserRole, _v0.person_id)
                _v3 = QTableWidgetItem(_v0.default_folder_name)
                _v4 = QTableWidgetItem(f"{_v0.dominant_semantic} ({','.join(_v0.outfit_variants[:3])})")
                _v4.setFlags(_v4.flags() & ~Qt.ItemFlag.ItemIsEditable)
                _v1 = QTableWidgetItem(str(_v0.image_count))
                _v1.setFlags(_v1.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.tbl_clusters.setItem(_v6, 0, _v2)
                self.tbl_clusters.setItem(_v6, 1, _v3)
                self.tbl_clusters.setItem(_v6, 2, _v4)
                self.tbl_clusters.setItem(_v6, 3, _v1)
        finally:
            self._syncing_cluster_table = False
        self.tbl_moves.setRowCount(len(plan.moves))
        for _v6, _v5 in enumerate(plan.moves):
            _v7 = _v5.semantic_prefix
            if _v5.custom_tags:
                _v7 += f" [{', '.join(_v5.custom_tags)}]"
            self.tbl_moves.setItem(_v6, 0, QTableWidgetItem(Path(_v5.source_path).name))
            self.tbl_moves.setItem(_v6, 1, QTableWidgetItem(f'人物_{_v5.person_id:03d}' if _v5.person_id > 0 else '无人脸'))
            self.tbl_moves.setItem(_v6, 2, QTableWidgetItem(_v7))
            self.tbl_moves.setItem(_v6, 3, QTableWidgetItem(_v5.target_rel_dir))
            self.tbl_moves.setItem(_v6, 4, QTableWidgetItem(str(len(_v5.sidecar_moves))))

    def _on_cluster_name_edited(self, item: QTableWidgetItem) -> None:
        if self._syncing_cluster_table or self._plan is None or item.column() != 1:
            return
        _v0 = self.tbl_clusters.item(item.row(), 0)
        if _v0 is None:
            return
        _v1 = int(_v0.data(Qt.ItemDataRole.UserRole) or 0)
        if _v1 <= 0:
            return
        self._plan.config.custom_folder_names[_v1] = fs.sanitize_folder_name(item.text().strip(), fallback=f'人物_{_v1:03d}')
        self._rebuild_preview_from_cache()

    def _rebuild_preview_from_cache(self) -> None:
        if self._plan is None:
            return
        _v0 = self._build_config()
        self._plan = fs.build_sort_plan_from_items(self._plan.items, self._plan.output_dir, _v0, face_backend=self._plan.face_backend, semantic_backend=self._plan.semantic_backend, failed_items=self._plan.failed_items, elapsed_sec=self._plan.elapsed_sec)
        self._render_plan(self._plan)

    def _start_execute(self) -> None:
        if self._plan is None or not self._plan.moves:
            return
        self._rebuild_preview_from_cache()
        self._cancel_event.clear()
        self._set_busy(True)
        self.progress.setValue(0)
        self.lbl_status.setText('正在后台执行分拣归档…')
        _v0 = FaceSortExecuteWorker(self._plan, self._cancel_event)
        _v0.progress_changed.connect(self._on_progress)
        _v0.executed.connect(self._on_executed)
        _v0.failed.connect(self._on_worker_failed)
        _v0.finished.connect(self._on_worker_finished)
        self._worker = _v0
        _v0.start()

    def _on_executed(self, res: fs.SortExecutionResult) -> None:
        self._last_tx_file = res.transaction_file
        self.progress.setValue(100)
        _v0 = '移动' if res.operation == 'move' else '复制'
        self.lbl_status.setText(f'分拣完成：已{_v0} {res.moved_images} 张图片与 {res.moved_sidecars} 个伴生配方（错误 {len(res.errors)}），支持「一键撤销上次分拣」回滚。')

    def _start_undo(self) -> None:
        if not self._last_tx_file or not Path(self._last_tx_file).is_file():
            QMessageBox.information(self, '提示', '暂无可撤销的分拣事务记录。')
            return
        self._set_busy(True)
        self.lbl_status.setText('正在回滚上次分拣操作…')
        _v0 = FaceSortUndoWorker(self._last_tx_file)
        _v0.undone.connect(self._on_undone)
        _v0.failed.connect(self._on_worker_failed)
        _v0.finished.connect(self._on_worker_finished)
        self._worker = _v0
        _v0.start()

    def _on_undone(self, report: dict) -> None:
        self._last_tx_file = ''
        self.lbl_status.setText(f"已撤销回滚：还原 {report.get('restored', 0)} 个文件、清理副本 {report.get('removed_copies', 0)} 个、清理空目录 {report.get('cleaned_dirs', 0)} 个。")

    def _on_worker_failed(self, err: str) -> None:
        self.lbl_status.setText(f'分拣失败：{err}')
        QMessageBox.warning(self, '分拣异常', err)

    def _on_worker_finished(self) -> None:
        self._worker = None
        self._set_busy(False)
