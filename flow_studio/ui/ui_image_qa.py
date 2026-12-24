#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import logging
import os
from pathlib import Path
import qtawesome as qta
from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QCheckBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QPlainTextEdit, QProgressBar, QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget
from flow_studio.common.app_meta import APP_SHORT_NAME, app_icon
from flow_studio.core import color_grader as cg
from flow_studio.core import image_qa_scorer as iqa
from flow_studio.ui.color_studio_dialog import BatchQaWorker, ObjectVocabDictDialog, _widen_labeled_combo, resolve_luts_dir, resolve_qa_models_dir
from flow_studio.ui.edge_hide import set_always_on_top
from flow_studio.ui.ui_drop import enable_drop
from flow_studio.ui.ui_widgets import LabeledComboBox, PersistentSplitter, WindowStateSaver, attach_term_dropdown, copy_text, restore_window_geometry, style_button
_log = logging.getLogger('flow_studio.ui_image_qa')
QA_ALWAYS_ON_TOP_KEY = 'general.image_qa_always_on_top'

class _NumericTableItem(QTableWidgetItem):

    def __init__(self, text: str, sort_val: float) -> None:
        super().__init__(text)
        self._sort_val = float(sort_val)
        self.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

    def __lt__(self, other) -> bool:
        if isinstance(other, _NumericTableItem):
            return self._sort_val < other._sort_val
        return super().__lt__(other)

class ImageQaWindow(QWidget):
    always_on_top_changed = Signal(bool)

    def __init__(self, ctx=None, parent=None, *, on_send_color_studio=None, on_send_upscale=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.on_send_color_studio = on_send_color_studio
        self.on_send_upscale = on_send_upscale
        self.items: list[dict] = []
        self._visible_indices: list[int] = []
        self.always_on_top: bool = False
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
        self._qa_worker: BatchQaWorker | None = None
        self._reference_face_path: str = ''
        self._last_batch_summary: dict = {}
        self.setWindowTitle(f'{APP_SHORT_NAME} · 全维度离线图像一致性与真实度自动化质检台（SHA-256 安全锁）')
        _v0 = app_icon()
        if not _v0.isNull():
            self.setWindowIcon(_v0)
        self.resize(1220, 740)
        self.setMinimumSize(900, 560)
        _v2 = QVBoxLayout(self)
        _v2.setContentsMargins(6, 6, 6, 6)
        _v2.setSpacing(5)
        _v2.addLayout(self._build_top_toolbar())
        _v2.addLayout(self._build_second_filter_bar())
        if ctx is not None:
            _v3 = PersistentSplitter(ctx.config, 'image_qa.splitter_sizes', [830, 360], orientation=Qt.Orientation.Horizontal)
            _v3.addWidget(self._build_table_panel())
            _v3.addWidget(self._build_detail_card_panel())
            _v3.finish()
        else:
            _v3 = QSplitter(Qt.Orientation.Horizontal)
            _v3.addWidget(self._build_table_panel())
            _v3.addWidget(self._build_detail_card_panel())
            _v3.setSizes([830, 360])
        _v2.addWidget(_v3, stretch=1)
        _v2.addLayout(self._build_bottom_bar())
        enable_drop(self, kinds={'dir', 'file'}, on_drop=lambda paths, *_: self.add_files(paths), extensions=set(cg.SUPPORTED_IMAGE_EXTS), hint='松开鼠标将图片或文件夹载入离线全维度质检列表', on_reject=self._set_status_msg)
        _v1 = bool(self._cfg_get(QA_ALWAYS_ON_TOP_KEY, False))
        self.apply_always_on_top(_v1, persist=False)
        if ctx is not None:
            restore_window_geometry(self, ctx.config, 'image_qa')
            self._window_saver = WindowStateSaver(self, ctx.config, 'image_qa')

    def _build_top_toolbar(self) -> QHBoxLayout:
        _v0 = QHBoxLayout()
        _v0.setSpacing(5)
        self.add_img_btn = style_button(QPushButton('添加图片…'))
        self.add_img_btn.clicked.connect(lambda *_: self._pick_images())
        _v0.addWidget(self.add_img_btn)
        self.open_dir_btn = style_button(QPushButton('打开目录…'))
        self.open_dir_btn.clicked.connect(lambda *_: self._pick_directory())
        _v0.addWidget(self.open_dir_btn)
        self.clear_btn = style_button(QPushButton('清空列表'))
        self.clear_btn.clicked.connect(lambda *_: self.clear_items())
        _v0.addWidget(self.clear_btn)
        self.ref_face_btn = style_button(QPushButton('👤 选择参考人脸…'))
        self.ref_face_btn.setToolTip('可选：指定主角参考人脸图片；未指定时自动通过余弦相似度聚类识别整组 1~3 个核心主角中心')
        self.ref_face_btn.clicked.connect(lambda *_: self._pick_reference_face())
        _v0.addWidget(self.ref_face_btn)
        self.clear_ref_btn = style_button(QPushButton('清除参考'))
        self.clear_ref_btn.setEnabled(False)
        self.clear_ref_btn.clicked.connect(lambda *_: self.set_reference_face(''))
        _v0.addWidget(self.clear_ref_btn)
        self.run_selected_btn = style_button(QPushButton('🔍 检测选中图片'))
        self.run_selected_btn.setToolTip('支持在表格中 Ctrl / Shift 多选或单选图片后立即离线质检')
        self.run_selected_btn.clicked.connect(lambda *_: self.start_qa_evaluation(selected_only=True))
        _v0.addWidget(self.run_selected_btn)
        self.run_all_btn = style_button(QPushButton('🔍 整组一致性联合质检'), 'primary')
        self.run_all_btn.setToolTip('对全部未淘汰图片执行整组 CIEDE2000 色差、人物连贯性、解剖比例与毛孔真实度联合检测')
        self.run_all_btn.clicked.connect(lambda *_: self.start_qa_evaluation(selected_only=False))
        _v0.addWidget(self.run_all_btn)
        self.stop_btn = style_button(QPushButton('⏹ 停止'))
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(lambda *_: self.stop_qa_evaluation())
        _v0.addWidget(self.stop_btn)
        _v0.addStretch(1)
        self.auto_dl_check = QCheckBox('按需下载ONNX模型')
        self.auto_dl_check.setChecked(False)
        self.auto_dl_check.setToolTip('启用后若 models/qa/ 缺失 ONNX 模型，按锁定的 40位 Commit 与 64位 SHA-256 自动拉取校验')
        _v0.addWidget(self.auto_dl_check)
        self.pin_btn = style_button(QPushButton('置顶'))
        self.pin_btn.setCheckable(True)
        try:
            self.pin_btn.setIcon(qta.icon('fa5s.thumbtack'))
        except Exception:
            pass
        self.pin_btn.toggled.connect(lambda checked: self.apply_always_on_top(checked, persist=True))
        _v0.addWidget(self.pin_btn)
        return _v0

    def _build_second_filter_bar(self) -> QHBoxLayout:
        _v0 = QHBoxLayout()
        _v0.setSpacing(6)
        self.batch_score_badge = QLabel('整组汇总：待检测（支持单选/多选检测或整组联合检测，结果自动存入 .grade.json）')
        self.batch_score_badge.setStyleSheet('font-weight: 600;')
        _v0.addWidget(self.batch_score_badge)
        _v0.addStretch(1)
        self.custom_obj_edit = QLineEdit(str(self._cfg_get('image_qa.custom_objects_query', '') or ''))
        self.custom_obj_edit.setPlaceholderText('关键物体一致性(如: 十字架、祭披、礼服、圣经)')
        self.custom_obj_edit.setMinimumWidth(210)
        self.custom_obj_edit.setMaximumWidth(250)
        self.custom_obj_edit.setToolTip('输入中文或英文关键道具名称（支持逗号/顿号分隔），自动剔除金属反光与背景干扰，\n跨整组计算同类物体主色 ΔE2000 色差并告警颜色突变')
        self.custom_obj_edit.editingFinished.connect(lambda: self._cfg_set('image_qa.custom_objects_query', self.custom_obj_edit.text().strip()))
        attach_term_dropdown(self.custom_obj_edit, lambda: list(iqa.load_custom_object_vocab().keys()), on_changed=lambda txt: self._cfg_set('image_qa.custom_objects_query', txt.strip()))
        _v0.addWidget(self.custom_obj_edit)
        self.vocab_dict_btn = style_button(QPushButton('📖 物体词典…'))
        self.vocab_dict_btn.setToolTip('查看或自定义修改中英开放词汇关键物体视觉映射词典')
        self.vocab_dict_btn.clicked.connect(lambda *_: self.open_vocab_dialog())
        _v0.addWidget(self.vocab_dict_btn)
        _v1 = [('显示全部未淘汰', 'active'), ('全部（含 X 淘汰）', 'all'), ('🏆 高分精选 (≥85分)', 'qa_high'), ('⚠️ 跳色/饱和度偏离 (ΔE≥8)', 'qa_color_outlier'), ('⚠️ 关键物体颜色不一致', 'qa_obj_outlier'), ('⚠️ 人物漂移/变脸废片', 'qa_face_outlier'), ('⚠️ 视觉穿帮/低分告警图', 'qa_low')]
        self.filter_combo = LabeledComboBox(_v1, category='筛选', tooltip='快速筛选跳色图送入调色工作台，或筛选人物漂移废片一键淘汰')
        _widen_labeled_combo(self.filter_combo, 226)
        self.filter_combo.changed.connect(lambda *_: self._rebuild_table_rows())
        _v0.addWidget(self.filter_combo)
        return _v0

    def _build_table_panel(self) -> QWidget:
        _v3 = QWidget()
        _v2 = QVBoxLayout(_v3)
        _v2.setContentsMargins(0, 0, 2, 0)
        _v2.setSpacing(4)
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(['文件名', '综合总分', '👤 人物一致', '🎨 色彩统一', 'ΔE2000', '🧍 解剖比例', '✨ 肤质毛发', '星标 / 诊断结论'])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSortingEnabled(True)
        self.table.verticalHeader().setVisible(False)
        _v1 = self.table.horizontalHeader()
        _v1.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(0, 175)
        for _v0 in range(1, 7):
            _v1.setSectionResizeMode(_v0, QHeaderView.ResizeMode.ResizeToContents)
        _v1.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._on_table_selection_changed)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_table_context_menu)
        _v2.addWidget(self.table, stretch=1)
        return _v3

    def _build_detail_card_panel(self) -> QWidget:
        _v1 = QWidget()
        _v1.setMinimumWidth(310)
        _v0 = QVBoxLayout(_v1)
        _v0.setContentsMargins(4, 0, 0, 0)
        _v0.setSpacing(5)
        self.preview_label = QLabel('选中左侧图片查看预览与详细体检卡')
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMinimumHeight(230)
        self.preview_label.setStyleSheet('QLabel { background: #181a20; border: 1px solid #383e4c; border-radius: 6px; }')
        _v0.addWidget(self.preview_label, stretch=1)
        self.report_box = QPlainTextEdit()
        self.report_box.setReadOnly(True)
        self.report_box.setPlaceholderText('全维度体检卡详情：\n• 人脸身份余弦相似度\n• CIEDE2000 国际色差与冷暖偏向\n• 头身比与头肩比解剖诊断\n• 皮肤毛孔与毛发微纹理能量')
        self.report_box.setMinimumHeight(190)
        _v0.addWidget(self.report_box, stretch=1)
        return _v1

    def _build_bottom_bar(self) -> QHBoxLayout:
        _v0 = QHBoxLayout()
        _v0.setSpacing(6)
        self.status_label = QLabel('就绪 · 支持拖入单张/多张图片或文件夹，多选或整组离线质检')
        _v0.addWidget(self.status_label, stretch=1)
        self.auto_star_btn = style_button(QPushButton('⭐ 一键按分自动打星'))
        self.auto_star_btn.setToolTip('≥85分自动标 5★、75~84分 4★、65~74分 3★ 并写入 .grade.json')
        self.auto_star_btn.clicked.connect(lambda *_: self.auto_rate_all_scored())
        _v0.addWidget(self.auto_star_btn)
        self.reject_drift_btn = style_button(QPushButton('🗑 淘汰低分变脸废片'))
        self.reject_drift_btn.setToolTip('将人物漂移/变脸或严重比例畸形废片写入 .grade.json 淘汰标记')
        self.reject_drift_btn.clicked.connect(lambda *_: self.reject_drift_outliers())
        _v0.addWidget(self.reject_drift_btn)
        self.send_jump_color_btn = style_button(QPushButton('🎨 跳色图送调色台'), 'primary')
        self.send_jump_color_btn.setToolTip('一键将跳色图或选中图片送入《调色工作台》统一校色')
        self.send_jump_color_btn.clicked.connect(lambda *_: self.send_outliers_or_selected_to_color())
        _v0.addWidget(self.send_jump_color_btn)
        self.progress_bar = QProgressBar()
        self.progress_bar.setMaximumWidth(150)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        _v0.addWidget(self.progress_bar)
        return _v0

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
            self._cfg_set(QA_ALWAYS_ON_TOP_KEY, self.always_on_top)
        self.always_on_top_changed.emit(self.always_on_top)

    def _set_status_msg(self, msg: str) -> None:
        self.status_label.setText(str(msg))

    def add_files(self, paths) -> int:
        _v2 = {os.path.normcase(_v4['path']) for _v4 in self.items}
        _v3: list[Path] = []
        for _v7 in paths or []:
            if not _v7:
                continue
            _v6 = Path(str(_v7)).expanduser()
            if _v6.is_file() and _v6.suffix.lower() in cg.SUPPORTED_IMAGE_EXTS:
                _v3.append(_v6.resolve())
            elif _v6.is_dir():
                try:
                    for _v9 in sorted(_v6.iterdir()):
                        if _v9.is_file() and _v9.suffix.lower() in cg.SUPPORTED_IMAGE_EXTS:
                            _v3.append(_v9.resolve())
                except OSError:
                    pass
        _v0 = 0
        for _v1 in _v3:
            _v5 = os.path.normcase(str(_v1))
            if _v5 in _v2:
                continue
            _v2.add(_v5)
            _v8 = cg.load_grade_sidecar(_v1)
            self.items.append({'path': str(_v1), 'record': _v8})
            _v0 += 1
        if _v0:
            self._rebuild_table_rows()
            self._set_status_msg(f'已载入 {_v0} 张图片（当前列表共 {len(self.items)} 张）')
        return _v0

    def clear_items(self) -> None:
        if self._qa_worker is not None and self._qa_worker.isRunning():
            return
        self.items.clear()
        self._visible_indices.clear()
        self.table.setRowCount(0)
        self.preview_label.setPixmap(QPixmap())
        self.preview_label.setText('选中左侧图片查看预览与详细体检卡')
        self.report_box.setPlainText('')
        self.batch_score_badge.setText('整组汇总：待检测')

    def _pick_images(self) -> None:
        _v0, _ = QFileDialog.getOpenFileNames(self, '选择要质检打分的图片（支持单选或多选）', '', '图片文件 (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)')
        if _v0:
            self.add_files(_v0)

    def _pick_directory(self) -> None:
        _v0 = QFileDialog.getExistingDirectory(self, '选择要整组质检的图片文件夹')
        if _v0:
            self.add_files([_v0])

    def set_reference_face(self, path: str) -> None:
        _v0 = str(path or '').strip()
        if _v0 and Path(_v0).is_file():
            self._reference_face_path = str(Path(_v0).resolve())
            _v1 = Path(self._reference_face_path).name
            if len(_v1) > 16:
                _v1 = _v1[:13] + '…'
            self.ref_face_btn.setText(f'👤 参考: {_v1}')
            self.clear_ref_btn.setEnabled(True)
            self._set_status_msg(f'已指定参考人脸：{Path(_v0).name}')
        else:
            self._reference_face_path = ''
            self.ref_face_btn.setText('👤 选择参考人脸…')
            self.clear_ref_btn.setEnabled(False)
            self._set_status_msg('已清除参考人脸，将采用整组自动多主角聚类')

    def _pick_reference_face(self) -> None:
        _v0, _ = QFileDialog.getOpenFileName(self, '选择标准参考人脸图片', '', '图片文件 (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)')
        if _v0:
            self.set_reference_face(_v0)

    def selected_paths(self) -> list[str]:
        _v5 = sorted({_v0.row() for _v0 in self.table.selectionModel().selectedRows()})
        _v3: list[str] = []
        for _v4 in _v5:
            _v1 = self.table.item(_v4, 0)
            if _v1 is not None:
                _v2 = str(_v1.data(Qt.ItemDataRole.UserRole) or '')
                if _v2:
                    _v3.append(_v2)
        return _v3

    def _matches_filter(self, rec: cg.ImageGradeRecord, mode: str) -> bool:
        if mode == 'all':
            return True
        if rec.rejected:
            return False
        _v0 = rec.qa_report if isinstance(rec.qa_report, dict) else None
        if mode == 'qa_high':
            return _v0 is not None and float(_v0.get('overall_score', 0.0)) >= 85.0
        if mode == 'qa_color_outlier':
            return _v0 is not None and bool(_v0.get('color_outlier'))
        if mode == 'qa_obj_outlier':
            return _v0 is not None and bool(_v0.get('object_color_outlier'))
        if mode == 'qa_face_outlier':
            return _v0 is not None and bool(_v0.get('identity_outlier'))
        if mode == 'qa_low':
            return _v0 is not None and (float(_v0.get('overall_score', 100.0)) < 70.0 or bool(_v0.get('color_outlier')) or bool(_v0.get('object_color_outlier')) or bool(_v0.get('identity_outlier')) or bool(_v0.get('proportion_outlier')) or bool(_v0.get('plastic_skin_warning')) or bool(_v0.get('severe_issues')))
        return True

    def _rebuild_table_rows(self) -> None:
        _v11 = str(self.filter_combo.currentData() or 'active')
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        self._visible_indices.clear()
        for _v9, _v4 in enumerate(self.items):
            _v20: cg.ImageGradeRecord = _v4['record']
            if not self._matches_filter(_v20, _v11):
                continue
            _v22 = self.table.rowCount()
            self.table.insertRow(_v22)
            self._visible_indices.append(_v9)
            _v15 = Path(_v4['path'])
            _v12 = QTableWidgetItem(_v15.name)
            _v12.setData(Qt.ItemDataRole.UserRole, _v4['path'])
            _v12.setToolTip(_v4['path'])
            self.table.setItem(_v22, 0, _v12)
            _v18 = str(_v4.get('qa_error') or '').strip()
            _v21 = _v20.qa_report if isinstance(_v20.qa_report, dict) else None
            if _v18:
                _v12.setForeground(QColor(245, 98, 98))
                for _v2 in range(1, 7):
                    _v5 = _NumericTableItem('失败', -2.0)
                    _v5.setForeground(QColor(245, 98, 98))
                    self.table.setItem(_v22, _v2, _v5)
                _v19 = QTableWidgetItem(f'❌ 读取失败：{_v18}')
                _v19.setForeground(QColor(245, 98, 98))
                _v19.setToolTip(_v18)
                self.table.setItem(_v22, 7, _v19)
                continue
            if _v21 is None:
                for _v2 in range(1, 7):
                    self.table.setItem(_v22, _v2, _NumericTableItem('—', -1.0))
                _v24 = '[X 淘汰]' if _v20.rejected else '★' * _v20.rating if _v20.rating else '待检测'
                self.table.setItem(_v22, 7, QTableWidgetItem(_v24))
                continue
            _v13 = float(_v21.get('overall_score', 0.0))
            _v7 = _v21.get('face_similarity_score')
            _v1 = float(_v21.get('color_consistency_score', 100.0))
            _v3 = float(_v21.get('delta_e_2000', 0.0))
            _v16 = float(_v21.get('proportion_score', 82.0))
            _v8 = _v21.get('head_to_body_ratio')
            _v25 = float(_v21.get('texture_realism_score', 80.0))
            _v14 = _NumericTableItem(f'{_v13:.1f}', _v13)
            if _v13 >= 85.0:
                _v14.setForeground(QColor(82, 214, 128))
            elif _v13 < 65.0:
                _v14.setForeground(QColor(245, 98, 98))
            self.table.setItem(_v22, 1, _v14)
            if _v7 is not None:
                _v6 = _NumericTableItem(f'{float(_v7):.1f}', float(_v7))
                if _v21.get('identity_outlier'):
                    _v6.setForeground(QColor(245, 98, 98))
            else:
                _v6 = _NumericTableItem('无人物', -0.5)
            self.table.setItem(_v22, 2, _v6)
            _v0 = _NumericTableItem(f'{_v1:.1f}', _v1)
            if _v21.get('color_outlier'):
                _v0.setForeground(QColor(245, 178, 72))
            self.table.setItem(_v22, 3, _v0)
            self.table.setItem(_v22, 4, _NumericTableItem(f'{_v3:.1f}', _v3))
            _v17 = f'{_v16:.0f} ({_v8:.1f}头身)' if isinstance(_v8, (int, float)) else f'{_v16:.0f} (半身)'
            self.table.setItem(_v22, 5, _NumericTableItem(_v17, _v16))
            self.table.setItem(_v22, 6, _NumericTableItem(f'{_v25:.1f}', _v25))
            _v26: list[str] = []
            if _v20.rejected:
                _v26.append('[X淘汰]')
            elif _v20.rating > 0:
                _v26.append('★' * _v20.rating)
            _v23 = _v21.get('severe_issues') or []
            _v10 = _v21.get('minor_hints') or []
            if _v23:
                _v26.append(f'🔴严重穿帮({len(_v23)}): ' + '；'.join(_v23))
            elif _v10:
                _v26.append(f'🟡轻微提示({len(_v10)}): ' + '；'.join(_v10))
            else:
                _v27 = _v21.get('warnings') or []
                _v26.append('；'.join(_v27) if _v27 else '✓ 全项合格')
            self.table.setItem(_v22, 7, QTableWidgetItem(' '.join(_v26)))
        self.table.setSortingEnabled(True)
        if self.table.rowCount() > 0 and (not self.selected_paths()):
            self.table.selectRow(0)

    def _on_table_selection_changed(self) -> None:
        _v5 = self.selected_paths()
        if not _v5:
            return
        cur_p = _v5[0]
        _v3 = QPixmap(cur_p)
        if not _v3.isNull():
            _v4 = _v3.scaled(QSize(max(220, self.preview_label.width() - 12), 260), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            self.preview_label.setPixmap(_v4)
        _v2 = next((it for it in self.items if it['path'] == cur_p), None)
        if _v2 is not None and _v2.get('qa_error'):
            self.preview_label.setPixmap(QPixmap())
            self.preview_label.setText('图片损坏或无法读取')
            self.report_box.setPlainText(f"文件：{Path(cur_p).name}\n路径：{cur_p}\n\n❌ 质检读取失败（已自动跳过）：\n{_v2['qa_error']}")
        elif _v2 is not None and isinstance(_v2['record'].qa_report, dict):
            _v1 = _v2['record'].qa_report.get('tooltip_card', '')
            if not _v1:
                _v0, _v1 = iqa.format_qa_badge_and_card(_v2['record'].qa_report)
            self.report_box.setPlainText(f'文件：{Path(cur_p).name}\n\n{_v1}')
        else:
            self.report_box.setPlainText(f'文件：{Path(cur_p).name}\n\n尚未运行质检打分，请点击顶栏「🔍 检测选中图片」或「🔍 整组一致性联合质检」。')

    def open_vocab_dialog(self) -> bool:
        _v0 = ObjectVocabDictDialog(parent=self)
        if _v0.exec() == QDialog.DialogCode.Accepted:
            self._set_status_msg(f'✓ 已更新关键物体中英映射词典（共 {len(_v0.saved_vocab())} 个词条）')
            return True
        return False

    def start_qa_evaluation(self, *, selected_only: bool=False) -> bool:
        if self._qa_worker is not None and self._qa_worker.isRunning():
            return False
        if not self.items:
            self._set_status_msg('列表为空，请先添加图片或文件夹')
            return False
        if selected_only:
            _v2 = self.selected_paths()
            if not _v2:
                self._set_status_msg('请先在表格中单选或多选要检测的图片')
                return False
        else:
            _v2 = [_v0['path'] for _v0 in self.items if not _v0['record'].rejected]
            if not _v2:
                self._set_status_msg('没有未淘汰的可检测图片')
                return False
        _v1 = self.custom_obj_edit.text().strip()
        self._cfg_set('image_qa.custom_objects_query', _v1)
        self.run_all_btn.setEnabled(False)
        self.run_selected_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.progress_bar.setRange(0, max(1, len(_v2)))
        self.progress_bar.setValue(0)
        _v3 = BatchQaWorker(_v2, reference_face_path=self._reference_face_path, custom_objects_query=_v1, models_dir=resolve_qa_models_dir(self.ctx), luts_dir=resolve_luts_dir(self.ctx), auto_download=self.auto_dl_check.isChecked(), parent=self)
        _v3.progress_updated.connect(self._on_worker_progress)
        _v3.qa_finished.connect(self._on_worker_finished)
        self._qa_worker = _v3
        _v3.start()
        return True

    def stop_qa_evaluation(self) -> None:
        if self._qa_worker is not None and self._qa_worker.isRunning():
            self.stop_btn.setEnabled(False)
            self._qa_worker.request_cancel()
            self._set_status_msg('正在取消后台质检任务…')

    def _on_worker_progress(self, cur: int, total: int, msg: str) -> None:
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(cur)
        self._set_status_msg(msg)

    def _on_worker_finished(self, summary: dict, err: str) -> None:
        self.run_all_btn.setEnabled(True)
        self.run_selected_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        if err:
            self._set_status_msg(f'✗ 质检中止：{err}')
            return
        if summary.get('cancelled'):
            self._set_status_msg('已停止质检任务')
            return
        self._last_batch_summary = summary
        _v22: dict = summary.get('reports') or {}
        _v19: dict = summary.get('failed_items') or {}
        _v13: dict[str, str] = {}
        for _v8, _v20 in _v19.items():
            _v13[str(_v8)] = str(_v20)
            try:
                _v13[str(Path(_v8).resolve())] = str(_v20)
            except OSError:
                pass
        _v0: dict[str, dict] = {}
        for _v11 in self.items:
            _v0[_v11['path']] = _v11
            try:
                _v0[str(Path(_v11['path']).resolve())] = _v11
            except OSError:
                pass
        for _v17, _v21 in _v22.items():
            _v23 = _v0.get(_v17)
            if _v23 is not None:
                _v23['qa_error'] = ''
                _v23['record'].qa_report = _v21
        for _v8, _v20 in _v13.items():
            _v23 = _v0.get(_v8)
            if _v23 is not None:
                _v23['qa_error'] = _v20
                _v23['record'].qa_report = None
        _v24 = int(summary.get('total', 0) or 0)
        _v5 = int(summary.get('failed_count', len(_v19)) or 0)
        _v6 = [Path(_v12).name for _v12 in _v19.keys()]
        _v18 = '、'.join(_v6[:3]) + (f' 等 {_v5} 张' if _v5 > 3 else '')
        if _v24 == 0:
            if _v5 > 0:
                self.batch_score_badge.setText(f'⚠️ 无有效可读图片（共 {_v5} 张损坏或无法读取，未生成得分）')
            else:
                self.batch_score_badge.setText('尚未检出有效可读图片')
            self._rebuild_table_rows()
            self._on_table_selection_changed()
            if _v19:
                _v4 = [f'• {Path(_v12).name}：{_v25}' for _v12, _v25 in _v19.items()]
                self.report_box.setPlainText('❌ 本次质检所有图片均无法读取，未生成整组评分：\n\n' + '\n'.join(_v4))
                self._set_status_msg(f'✗ 质检未检出有效图片：{_v5} 张读取失败（{_v18}）')
            else:
                self._set_status_msg('未发现可检测的有效图片')
            return
        _v2 = float(summary.get('batch_color_score') or 0.0)
        _v10 = float(summary.get('batch_identity_score') or 0.0)
        _v16 = float(summary.get('batch_overall_score') or 0.0)
        _v1 = summary.get('color_outlier_count', 0)
        _v9 = summary.get('identity_outlier_count', 0)
        _v14 = summary.get('object_color_outlier_count', 0)
        _v7 = summary.get('visual_flaw_image_count', 0)
        _v15 = f'  |  🎯 关键物体跳色 {_v14} 张' if summary.get('queried_objects') else ''
        _v3 = f'  |  ⚠️ 跳过坏图 {_v5} 张' if _v5 > 0 else ''
        self.batch_score_badge.setText(f'整组综合 {_v16:.1f} 分  |  🎨 色彩统一 {_v2:.1f} 分（跳色 {_v1} 张）  |  👤 人物连贯 {_v10:.1f} 分（变脸 {_v9} 张）  |  🔍 视觉穿帮 {_v7} 张{_v15}{_v3}')
        self._rebuild_table_rows()
        self._on_table_selection_changed()
        if _v5 > 0:
            self._set_status_msg(f'✓ 已完成 {_v24} 张图片质检并写入 .grade.json（⚠️ 已跳过 {_v5} 张无法读取的图片：{_v18}）')
        else:
            self._set_status_msg(f'✓ 已完成 {_v24} 张图片离线质检并同步写入 .grade.json')

    def _update_sidecar(self, it: dict, mutate) -> None:
        _v0 = cg.load_grade_sidecar(it['path'])
        if not isinstance(_v0.qa_report, dict):
            _v0.qa_report = it['record'].qa_report
        mutate(_v0)
        cg.save_grade_sidecar(it['path'], _v0, luts_dir=resolve_luts_dir(self.ctx))
        it['record'] = _v0

    def auto_rate_all_scored(self, high_threshold: float=85.0) -> int:
        _v0 = 0
        for _v1 in self.items:
            _v3: cg.ImageGradeRecord = _v1['record']
            if not isinstance(_v3.qa_report, dict) or _v3.rejected:
                continue
            _v2 = float(_v3.qa_report.get('overall_score', 0.0))
            _v4 = 5 if _v2 >= high_threshold else 4 if _v2 >= 75 else 3 if _v2 >= 65 else 2
            self._update_sidecar(_v1, lambda r, _s=_v4: setattr(r, 'rating', _s))
            _v0 += 1
        self._rebuild_table_rows()
        self._set_status_msg(f'⭐ 已按质检总分为 {_v0} 张图片写入自动星标 (.grade.json)')
        return _v0

    def reject_drift_outliers(self) -> int:
        _v0 = 0
        for _v1 in self.items:
            _v2: cg.ImageGradeRecord = _v1['record']
            _v3 = _v2.qa_report
            if not isinstance(_v3, dict) or _v2.rejected:
                continue
            if bool(_v3.get('identity_outlier')) or bool(_v3.get('proportion_outlier')) or float(_v3.get('overall_score', 100.0)) < 58.0:
                self._update_sidecar(_v1, lambda r: setattr(r, 'rejected', True))
                _v0 += 1
        self._rebuild_table_rows()
        self._set_status_msg(f'🗑 已淘汰 {_v0} 张人物漂移/变脸或严重比例失调废片')
        return _v0

    def send_outliers_or_selected_to_color(self) -> None:
        _v1 = [_v0['path'] for _v0 in self.items if isinstance(_v0['record'].qa_report, dict) and bool(_v0['record'].qa_report.get('color_outlier')) and (not _v0['record'].rejected)]
        _v2 = _v1 or self.selected_paths() or [_v0['path'] for _v0 in self.items]
        if not _v2:
            return
        if callable(self.on_send_color_studio):
            self.on_send_color_studio(_v2)
            return
        from flow_studio.ui.color_studio_dialog import ColorStudioWindow
        _v3 = getattr(self, '_standalone_color_win', None)
        if _v3 is None:
            _v3 = ColorStudioWindow(self.ctx, parent=None)
            self._standalone_color_win = _v3
        _v3.add_files(_v2)
        _v3.show()
        _v3.raise_()
        _v3.activateWindow()

    def _show_table_context_menu(self, pos) -> None:
        sel = self.selected_paths()
        if not sel:
            return
        _v0 = QMenu(self)
        _v0.addAction(f'🔍 检测选中图片 ({len(sel)} 张)', lambda: self.start_qa_evaluation(selected_only=True))
        _v0.addAction(f'🎨 送入专业批量调色工作台 ({len(sel)} 张)…', lambda: self._open_in_color_studio(sel))
        if callable(self.on_send_upscale):
            _v0.addAction(f'送入本地无损 2K 放大 ({len(sel)} 张)…', lambda: self.on_send_upscale(sel))
        _v0.addSeparator()
        _v0.addAction('打开所在文件夹', lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(sel[0]).parent))))
        _v0.addAction('复制图片路径', lambda: copy_text(sel[0]))
        _v0.exec(self.table.viewport().mapToGlobal(pos))

    def _open_in_color_studio(self, paths: list[str]) -> None:
        if callable(self.on_send_color_studio):
            self.on_send_color_studio(paths)
        else:
            self.send_outliers_or_selected_to_color()

    def closeEvent(self, event) -> None:
        if self._qa_worker is not None and self._qa_worker.isRunning():
            self._qa_worker.request_cancel()
            self._qa_worker.wait(1500)
        super().closeEvent(event)
