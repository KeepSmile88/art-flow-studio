#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import time
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget
from flow_studio.common.app_meta import MINI_WINDOW_TITLE
from flow_studio.ui.edge_hide import EdgeHide, set_always_on_top
_STATUS_DOT = {'idle': '🟢', 'busy': '🔵', 'cooldown': '🟡', 'rate_limited': '🟠', 'error': '🔴', 'logged_out': '⚪', 'unusable': '⛔'}

class MiniWindow(QWidget):

    def __init__(self, app_context, on_open_main):
        super().__init__()
        self.ctx = app_context
        self.on_open_main = on_open_main
        self._init_ui(app_context, on_open_main)

    def _init_ui(self, app_context, on_open_main):
        self.setWindowTitle(MINI_WINDOW_TITLE)
        self.setWindowFlag(Qt.WindowType.Tool, True)
        self.resize(330, 320)
        from flow_studio.ui import themes as _themes
        self._theme_id = _themes.current_global_theme() or str(app_context.config.get('general.theme', 'pastel') or 'pastel')
        self._font_family = str(app_context.config.get('ui.font_family', '') or '')
        self._font_size = int(app_context.config.get('ui.font_size', 10) or 10)
        if not _themes.current_global_theme():
            self.apply_theme(self._theme_id)
        _v2 = QVBoxLayout(self)
        self.progress_label = QLabel('队列：0/0')
        self.progress_label.setStyleSheet('font-weight:bold; font-size:14px;')
        _v2.addWidget(self.progress_label)
        self.metrics_label = QLabel('')
        self.metrics_label.setWordWrap(True)
        _v2.addWidget(self.metrics_label)
        self.captcha_label = QLabel('')
        self.captcha_label.setWordWrap(True)
        self.captcha_label.setStyleSheet('color:#c62828; font-weight:bold;')
        self.captcha_label.hide()
        _v2.addWidget(self.captcha_label)
        self.accounts_label = QLabel('账号池为空')
        self.accounts_label.setWordWrap(True)
        _v2.addWidget(self.accounts_label)
        self.current_label = QLabel('')
        self.current_label.setWordWrap(True)
        _v2.addWidget(self.current_label)
        from flow_studio.ui.ui_widgets import FlowLayout
        _v5 = FlowLayout()
        self.pause_btn = QPushButton('暂停')
        self.pause_btn.setToolTip('暂停/继续任务队列调度')
        self.pause_btn.clicked.connect(self._toggle_pause)
        _v5.addWidget(self.pause_btn)
        _v6 = QPushButton('浏览器全显')
        _v6.setToolTip('显示全部账号浏览器窗口')
        _v6.clicked.connect(lambda: self.ctx.set_browsers_visible(True))
        _v5.addWidget(_v6)
        _v1 = QPushButton('全隐')
        _v1.setToolTip('隐藏全部浏览器（保持运行）')
        _v1.clicked.connect(lambda: self.ctx.set_browsers_visible(False))
        _v5.addWidget(_v1)
        _v3 = QPushButton('主窗口')
        self.main_btn = _v3
        _v3.setToolTip('打开/唤回主窗口（也可双击迷你窗任意处）')
        _v3.clicked.connect(self.on_open_main)
        _v5.addWidget(_v3)
        _v2.addLayout(_v5)
        _v0 = self.ctx.config
        self.edge_hide = EdgeHide(self, enabled=bool(_v0.get('general.mini_edge_hide', True)))
        set_always_on_top(self, bool(_v0.get('general.mini_always_on_top', True)))
        from flow_studio.ui.ui_widgets import WindowStateSaver, restore_window_geometry
        restore_window_geometry(self, _v0, 'mini')
        self._window_saver = WindowStateSaver(self, _v0, 'mini')
        _v4 = round(14 * self._font_size / 10)
        self.progress_label.setStyleSheet(f'font-weight:bold; font-size:{_v4}px;')
        self._timer = QTimer(self)
        self._timer.timeout.connect(lambda: self.refresh(_from_timer=True))
        self._timer.start(1000)
        self.refresh()

    def apply_theme(self, theme_id: str) -> None:
        from flow_studio.ui import themes
        self._theme_id = theme_id
        themes.apply_global_theme(theme_id, getattr(self, '_font_family', ''), getattr(self, '_font_size', 10))

    def apply_font(self, family: str='', points: int=10) -> None:
        if family:
            self._font_family = family
        if points:
            self._font_size = max(8, min(20, int(points)))
        from flow_studio.ui import themes
        themes.apply_global_theme(getattr(self, '_theme_id', 'pastel'), self._font_family, self._font_size)
        if hasattr(self, 'progress_label'):
            _v0 = round(14 * self._font_size / 10)
            self.progress_label.setStyleSheet(f'font-weight:bold; font-size:{_v0}px;')

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()

    def mouseDoubleClickEvent(self, event) -> None:
        self.on_open_main()
        super().mouseDoubleClickEvent(event)

    def _toggle_pause(self) -> None:
        if self.ctx.engine.paused:
            self.ctx.engine.resume()
            self.pause_btn.setText('暂停')
        else:
            self.ctx.engine.pause()
            self.pause_btn.setText('继续')

    def refresh(self, _from_timer: bool=False) -> None:
        if _from_timer and (not self.isVisible()):
            return
        from flow_studio.core import status_snapshot as snap
        _v13 = self.ctx.ledger.all()
        _v1 = self.ctx.pool.list()
        _v7 = snap.global_metrics(_v13, _v1)
        _v3 = _v7['done'] + _v7['failed']
        _v11 = [_v12 for _v12 in _v13 if _v12.state == 'RUNNING']
        self.progress_label.setText(f'队列：{_v3}/{len(_v13)} 完成' + (f" · {_v7['running']} 运行中" if _v7['running'] else '') + (f" · {_v7['pending']} 待处理" if _v7['pending'] else '') + (' · 已暂停' if self.ctx.engine.paused else ''))
        self.pause_btn.setText('继续' if self.ctx.engine.paused else '暂停')
        from flow_studio.ui.ui_monitor import captcha_paused_platforms
        _v2 = captcha_paused_platforms(getattr(self.ctx, 'engine', None))
        if _v2:
            self.captcha_label.setText(f"⚠ 验证码暂停：{','.join(_v2)}（过码后在主窗口恢复调度）")
            self.captcha_label.show()
        else:
            self.captcha_label.setText('')
            self.captcha_label.hide()
        _v10 = '—' if _v7['success_rate'] is None else f"{_v7['success_rate']:.0f}%"
        self.metrics_label.setText(f"今日产量 {_v7['today_done']} · 成功率 {_v10} · 可用账号 {_v7['available_accounts']} · 冷却中 {_v7['cooling_accounts']}")
        _v8 = time.time()
        _v6 = []
        for _v0 in _v1:
            _v4 = _STATUS_DOT.get(_v0.status, '⚪')
            _v5 = ''
            if _v0.cooldown_until > _v8:
                _v5 = f' 冷却{int((_v0.cooldown_until - _v8) / 60)}分'
            _v9 = '不限额' if getattr(_v0, 'unlimited', False) else f'{_v0.points:.0f}点'
            _v6.append(f'{_v4} {_v0.platform}/{_v0.id} {_v9}{_v5}')
        self.accounts_label.setText('\n'.join(_v6) or '账号池为空')
        self.current_label.setText('当前：' + '；'.join((f'{_v12.product_name}/{_v12.segment_name}@{_v12.account_id}' for _v12 in _v11[:3])) if _v11 else '')
