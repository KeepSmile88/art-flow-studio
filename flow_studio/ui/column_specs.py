#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
BASE_FONT_POINTS = 10.0

def _col(width, align='center', min_width=24, stretch=False, resizable=True):
    return {'width': int(width), 'min_width': int(min_width), 'align': align, 'stretch': bool(stretch), 'resizable': bool(resizable)}
PROMPT_COLUMN_SPEC: dict[str, dict] = {'序号': _col(36), '状态': _col(148), '收藏': _col(48, min_width=44), '批次': _col(56, align='left'), '平台': _col(48), '分组': _col(66), '模式': _col(60), '模型': _col(84, align='left'), '时长': _col(42), '分辨率': _col(52), '下载分辨率': _col(88, min_width=84), '宽高比': _col(48), '数量': _col(44), '参考图': _col(68, align='left'), '尾帧图': _col(68, align='left'), 'Prompt': _col(320, align='left', min_width=160, stretch=True), 'QC 规则': _col(76, align='left'), '操作': _col(116, resizable=False)}
POOL_COLUMN_SPEC: dict[str, dict] = {'选': _col(36, resizable=False), '账号': _col(236, align='left', min_width=120), '平台': _col(80), '分组': _col(68), '状态': _col(76), '浏览器': _col(210, min_width=100), '积分': _col(132), '每日额度': _col(142), '距上次使用': _col(100, min_width=96), '冷却差值': _col(84), '成功/失败': _col(88, min_width=84), '备注': _col(160, align='left', min_width=80, stretch=True)}
TABLE_COLUMN_SPECS = {'prompt': PROMPT_COLUMN_SPEC, 'pool': POOL_COLUMN_SPEC}

def effective_scale(font_points: float, dpr: float=1.0) -> float:
    _v0 = float(font_points or BASE_FONT_POINTS)
    return max(0.5, min(3.0, _v0 / BASE_FONT_POINTS)) * float(dpr or 1.0)

def scaled_width(base_width: float, font_points: float, min_width: int=24) -> int:
    return max(int(min_width), round(float(base_width) * effective_scale(font_points)))

class TableColumnManager:

    def __init__(self, table, spec: dict, config=None, config_key: str='', font_points: float=BASE_FONT_POINTS):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QHeaderView
        self.table = table
        self.spec = spec
        self.config = config
        self.config_key = config_key
        self.font_points = float(font_points or BASE_FONT_POINTS)
        self._applying = False
        self.names = list(spec)
        self._base_widths = {_v5: float(spec[_v5]['width']) for _v5 in self.names}
        _v7 = config.get(config_key, None) if config and config_key else None
        if isinstance(_v7, list):
            for _v6, _v8 in zip(self.names, _v7):
                if isinstance(_v8, (int, float)) and _v8 > 0:
                    self._base_widths[_v6] = float(_v8)
        _v3 = table.horizontalHeader()
        _v3.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        _v3.setStretchLastSection(False)
        _v3.setMinimumSectionSize(36)
        _v1 = {}
        for _v4, _v6 in enumerate(self.names):
            _v0 = (Qt.AlignmentFlag.AlignCenter if spec[_v6]['align'] == 'center' else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter
            _v1[_v4] = _v0
            _v2 = table.horizontalHeaderItem(_v4)
            if _v2 is not None:
                _v2.setTextAlignment(_v0)
            if spec[_v6]['stretch']:
                _v3.setSectionResizeMode(_v4, QHeaderView.ResizeMode.Stretch)
            elif not spec[_v6]['resizable']:
                _v3.setSectionResizeMode(_v4, QHeaderView.ResizeMode.Fixed)
        table._column_alignments = _v1
        table._column_manager = self
        _v3.sectionResized.connect(self._on_section_resized)
        self.apply()

    @property
    def scale(self) -> float:
        return effective_scale(self.font_points)

    def apply(self) -> None:
        self._applying = True
        try:
            _v2 = self.table.horizontalHeader().fontMetrics()
            for _v1, _v3 in enumerate(self.names):
                if self.spec[_v3]['stretch']:
                    continue
                _v0 = _v2.horizontalAdvance(_v3) + 18
                self.table.setColumnWidth(_v1, max(_v0, scaled_width(self._base_widths[_v3], self.font_points, self.spec[_v3]['min_width'])))
        finally:
            self._applying = False

    def set_font_size(self, font_points: float) -> None:
        _v0 = float(font_points or BASE_FONT_POINTS)
        if _v0 == self.font_points:
            return
        self.font_points = _v0
        self.apply()

    def _on_section_resized(self, index, _old, new_size) -> None:
        if self._applying or not 0 <= index < len(self.names):
            return
        _v0 = self.names[index]
        if self.spec[_v0]['stretch'] or not self.spec[_v0]['resizable']:
            return
        self._base_widths[_v0] = float(new_size) / self.scale
        self.persist()

    def persist(self) -> None:
        if self.config is not None and self.config_key:
            self.config.set(self.config_key, [round(self._base_widths[_v0], 1) for _v0 in self.names])

    def reset_defaults(self) -> None:
        self._base_widths = {_v0: float(self.spec[_v0]['width']) for _v0 in self.names}
        self.apply()
        self.persist()

    def base_width(self, name: str) -> float:
        return self._base_widths[name]

    def current_width(self, name: str) -> int:
        return self.table.columnWidth(self.names.index(name))
