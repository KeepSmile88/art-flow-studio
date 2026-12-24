#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import time
from pathlib import Path
import qtawesome as qta
from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QLayout, QLineEdit, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget
from flow_studio.core import status_snapshot as snap
from flow_studio.ui import themes
from flow_studio.ui.ui_widgets import WideComboBox
from flow_studio.ui.ui_zoom import CtrlWheelZoom, ZoomPersister, clamp_zoom, zoom_after

def captcha_paused_platforms(engine) -> list[str]:
    if engine is None:
        return []
    return sorted(engine.captcha_pause_snapshot())
DENSITIES = ('compact', 'standard', 'detail')
_CARD_BASE = {'compact': (156, 58), 'standard': (236, 138), 'detail': (240, 196)}
_ALERT_STATUSES = ('error', 'rate_limited', 'logged_out')
_STATUS_FILTERS = [('', '全部状态'), ('busy', '运行中'), ('cooldown', '冷却'), ('alert', '异常'), ('idle', '空闲'), ('logged_out', '掉线')]

class FlowLayout(QLayout):

    def __init__(self, parent=None, spacing: int=8):
        super().__init__(parent)
        self._items: list = []
        self._spacing = spacing
        self.setContentsMargins(2, 2, 2, 2)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        _v2 = QSize()
        for _v0 in self._items:
            _v2 = _v2.expandedTo(_v0.minimumSize())
        _v1 = self.contentsMargins()
        return _v2 + QSize(_v1.left() + _v1.right(), _v1.top() + _v1.bottom())

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        _v3 = self.contentsMargins()
        _v6 = rect.x() + _v3.left()
        _v7 = rect.y() + _v3.top()
        _v4 = rect.right() - _v3.right()
        _v2 = 0
        for _v1 in self._items:
            _v5 = _v1.sizeHint().width()
            _v0 = _v1.sizeHint().height()
            if _v6 + _v5 > _v4 and _v2 > 0:
                _v6 = rect.x() + _v3.left()
                _v7 += _v2 + self._spacing
                _v2 = 0
            if not test_only:
                _v1.setGeometry(QRect(QPoint(_v6, _v7), QSize(_v5, _v0)))
            _v6 += _v5 + self._spacing
            _v2 = max(_v2, _v0)
        return _v7 + _v2 + _v3.bottom() - rect.y()

class _MetricBlock(QWidget):

    def __init__(self, label: str):
        super().__init__()
        self._init_ui(label)

    def _init_ui(self, label: str):
        _v0 = QVBoxLayout(self)
        _v0.setContentsMargins(10, 4, 10, 4)
        _v0.setSpacing(0)
        self.value = QLabel('—')
        self.value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.value.setStyleSheet('font-size:22px; font-weight:bold;')
        self.caption = QLabel(label)
        self.caption.setObjectName('muted')
        self.caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.caption.setStyleSheet('font-size:11px;')
        _v0.addWidget(self.value)
        _v0.addWidget(self.caption)
        self._shown = None

    def set_value(self, text: str) -> None:
        if text != self._shown:
            self._shown = text
            self.value.setText(text)

class _CardBodyScrollArea(QScrollArea):

    def __init__(self, card_parent: 'WorkerCard'):
        super().__init__(card_parent)
        self._card = card_parent
        self._last_synced = -1
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.viewport().setAutoFillBackground(False)
        self.setStyleSheet('QScrollArea { background: transparent; border: none; }QScrollArea > QWidget > QWidget { background: transparent; }QScrollBar:vertical { width: 6px; background: transparent; margin: 0px; }QScrollBar::handle:vertical { background: rgba(140, 140, 155, 130); min-height: 16px; border-radius: 3px; }QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }')

    def sync_content_geometry(self) -> None:
        _v1 = self.widget()
        if _v1 is None or self._card is None:
            return
        _v12 = float(getattr(self._card, 'zoom', 1.0) or 1.0)
        _v6 = max(4, round(10 * _v12))
        _v2 = max(36, int(self._card.width() - 2 * _v6 - 12))
        _v3 = _v1.layout()
        if _v3 is not None:
            _v5 = _v3.contentsMargins()
            _v10 = _v5.top() + _v5.bottom()
            _v8 = max(0, _v3.spacing())
        else:
            _v10 = 0
            _v8 = 2
        _v11 = 0
        for _v4 in (getattr(self._card, 'sub', None), getattr(self._card, 'task', None)):
            if _v4 is None or _v4.isHidden() or (not _v4.text()):
                continue
            _v11 += 1
            _v0 = _v4.heightForWidth(_v2)
            _v7 = _v4.fontMetrics().boundingRect(0, 0, _v2, 10000, int(Qt.TextFlag.TextWordWrap), _v4.text()).height() + 6
            _v10 += max(0, _v0, _v7)
        if _v11 > 1:
            _v10 += _v8 * (_v11 - 1)
        _v9 = max(0, _v10)
        if _v9 != self._last_synced:
            self._last_synced = _v9
            _v1.setMinimumHeight(_v9)

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            event.ignore()
            return
        _v1 = self.verticalScrollBar()
        if _v1 is None or _v1.maximum() <= 0:
            event.ignore()
            return
        _v0 = event.angleDelta().y()
        if _v0 > 0 and _v1.value() <= _v1.minimum() or (_v0 < 0 and _v1.value() >= _v1.maximum()):
            event.ignore()
            return
        super().wheelEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._card is not None:
            self._card.clicked.emit(self._card.key)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if self._card is not None:
            self._card.mouseDoubleClickEvent(event)
            return
        super().mouseDoubleClickEvent(event)

class WorkerCard(QFrame):
    clicked = Signal(str)

    def __init__(self, key: str):
        super().__init__()
        self.key = key
        self._init_ui(key)

    def _init_ui(self, key: str):
        self.setObjectName('workerCard')
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        _v2 = QVBoxLayout(self)
        self._layout = _v2
        _v2.setContentsMargins(10, 8, 10, 8)
        _v2.setSpacing(3)
        _v1 = QHBoxLayout()
        _v1.setSpacing(4)
        self.dot = QLabel('●')
        self.dot.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        _v1.addWidget(self.dot)
        self.title = QLabel(key)
        self.title.setMinimumWidth(40)
        self.title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        _v1.addWidget(self.title, stretch=1)
        self.status_label = QLabel('')
        self.status_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        _v1.addWidget(self.status_label)
        _v2.addLayout(_v1)
        self.body_scroll = _CardBodyScrollArea(self)
        self._body_host = QWidget(self.body_scroll)
        self._body_host.setAutoFillBackground(False)
        _v0 = QVBoxLayout(self._body_host)
        self._body_layout = _v0
        _v0.setContentsMargins(0, 1, 2, 1)
        _v0.setSpacing(2)
        self.sub = QLabel('')
        self.sub.setObjectName('muted')
        self.sub.setWordWrap(True)
        _v0.addWidget(self.sub)
        self.task = QLabel('—')
        self.task.setWordWrap(True)
        self.task.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        _v0.addWidget(self.task)
        _v0.addStretch(1)
        self.body_scroll.setWidget(self._body_host)
        _v2.addWidget(self.body_scroll, stretch=1)
        self.meta = QLabel('')
        _v2.addWidget(self.meta)
        self.shot = QLabel()
        self.shot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.shot.hide()
        _v2.addWidget(self.shot)
        self.hint = QLabel('点击显示浏览器')
        self.hint.setObjectName('hint')
        _v2.addWidget(self.hint)
        self._cache: dict[str, str] = {}
        self._full_title = key
        self._shot_path = ''
        self._breath_on = True
        self._theme_id = 'pastel'
        self._status = 'idle'
        self.set_density_zoom('standard', 1.0)

    def _refresh_elided_title(self) -> None:
        _v2 = str(getattr(self, '_full_title', '') or self.key)
        _v0 = max(48, int(self.width() - round(68 * getattr(self, 'zoom', 1.0))))
        _v1 = self.title.fontMetrics().elidedText(_v2, Qt.TextElideMode.ElideRight, _v0)
        self.title.setText(_v1)
        self.title.setToolTip(_v2)

    def set_density_zoom(self, density: str, zoom: float) -> None:
        self.density = density
        self.zoom = zoom
        _v6, _v2 = _CARD_BASE[density]
        self.setFixedSize(round(_v6 * zoom), round(_v2 * zoom))
        _v5 = max(10, round(13 * zoom))
        _v0 = max(9, round(12 * zoom))
        _v4 = max(8, round(11 * zoom))
        self.dot.setStyleSheet(f'font-size:{max(10, round(15 * zoom))}px; color:{themes.status_color(self._theme_id, self._status)};')
        self.title.setStyleSheet(f'font-weight:bold; font-size:{_v5}px;')
        self.status_label.setStyleSheet(f'font-size:{_v4}px;')
        self.sub.setStyleSheet(f'font-size:{_v4}px;')
        self.task.setStyleSheet(f'font-size:{_v0}px;')
        self.meta.setStyleSheet(f'font-size:{_v4}px;')
        self.hint.setStyleSheet(f'font-size:{max(8, round(10 * zoom))}px;')
        _v3 = max(4, round(10 * zoom))
        self._layout.setContentsMargins(_v3, round(_v3 * 0.8), _v3, round(_v3 * 0.8))
        self._layout.setSpacing(max(1, round(3 * zoom)))
        _v1 = density == 'compact'
        self.sub.setVisible(not _v1)
        self.body_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff if _v1 else Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.hint.setVisible(density == 'detail')
        if _v1 or density == 'standard':
            self.shot.hide()
        elif self._shot_path and Path(self._shot_path).exists():
            self.shot.show()
        self._refresh_elided_title()
        self.body_scroll._last_synced = -1
        self.body_scroll.sync_content_geometry()

    def set_theme(self, theme_id: str) -> None:
        self._theme_id = theme_id
        self._paint_dot()

    def _set(self, name: str, label: QLabel, text: str) -> None:
        if self._cache.get(name) != text:
            self._cache[name] = text
            label.setText(text)

    def update_card(self, card: dict) -> None:
        self._status = card['status']
        if self._cache.get('title') != card['title']:
            self._cache['title'] = card['title']
            self._full_title = card['title']
            self._refresh_elided_title()
        self._set('status', self.status_label, card['status_label'])
        _v8 = card['platform']
        if card.get('source') == 'attached':
            _v0 = str(card.get('browser_display') or '').strip()
            _v8 += f' · 复用({_v0})' if _v0 else ' · 复用浏览器'
        if card['email_masked']:
            _v8 += f" · {card['email_masked']}"
        _v4 = self._cache.get('sub')
        _v5 = self._cache.get('task')
        self._set('sub', self.sub, _v8)
        if _v4 != _v8:
            self.sub.setToolTip(_v8)
        if card['task_label']:
            _v9 = f"{card['task_label']} · {card['stage']}"
            if card['elapsed_sec'] is not None:
                _v9 += f" · {snap.fmt_duration(card['elapsed_sec'])}"
        elif card['note']:
            _v9 = card['note']
        else:
            _v9 = '无当前任务'
        self._set('task', self.task, _v9)
        if _v4 != _v8 or _v5 != _v9:
            self.task.setToolTip(_v9)
            self.body_scroll.setToolTip(f'{_v8}\n{_v9}')
            self.body_scroll._last_synced = -1
            self.body_scroll.sync_content_geometry()
        _v6 = card.get('quota_text', '')
        if self.density == 'compact':
            _v2 = f"{('积分' if _v6 else '点数')} {card['points']:.0f}"
            if _v6:
                _v2 += f" · 错峰 {card['offpeak_left']}/{card['offpeak_daily']}"
            if card['cooldown_left_sec'] > 0:
                _v2 += f" · 冷却 {snap.fmt_duration(card['cooldown_left_sec'])}"
        else:
            _v2 = f"{('积分' if _v6 else '点数')} {card['points']:.0f} · 成 {card['success']}/败 {card['fail']}"
            if _v6:
                _v2 += f'\n{_v6}'
                if card.get('reset_left_sec'):
                    _v2 += f" · {snap.fmt_duration(card['reset_left_sec'])}后重置"
            if card['cooldown_left_sec'] > 0:
                _v2 += f" · 冷却 {snap.fmt_duration(card['cooldown_left_sec'])}"
        self._set('meta', self.meta, _v2)
        if card.get('source') == 'attached':
            _v1 = '复用浏览器未连接 · 点击连接' if card['visible'] is None else '复用浏览器已连接 · 点击置前（不能隐藏）'
        else:
            _v1 = '浏览器未打开 · 点击打开' if card['visible'] is None else '浏览器显示中 · 点击隐藏' if card['visible'] else '点击显示浏览器'
        self._set('hint', self.hint, _v1)
        self._paint_dot()
        _v7 = card['screenshot']
        if _v7 != self._shot_path:
            self._shot_path = _v7
            if self.density == 'detail' and _v7 and Path(_v7).exists():
                _v3 = QPixmap(_v7)
                if not _v3.isNull():
                    self.shot.setPixmap(_v3.scaled(round(190 * self.zoom), round(90 * self.zoom), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                    self.shot.setToolTip('最近失败截图，点击放大')
                    self.shot.show()
                else:
                    self.shot.hide()
            else:
                self.shot.hide()

    def _paint_dot(self) -> None:
        if self._status == 'busy' and (not self._breath_on):
            _v0 = themes.breath_colors(self._theme_id)[1]
        else:
            _v0 = themes.status_color(self._theme_id, self._status)
        if self._cache.get('dot_color') != _v0:
            self._cache['dot_color'] = _v0
            self.dot.setStyleSheet(f'font-size:{max(10, round(15 * self.zoom))}px; color:{_v0};')

    def breathe(self, busy: bool) -> None:
        if not busy:
            if not self._breath_on:
                self._breath_on = True
                self._paint_dot()
            return
        self._breath_on = not self._breath_on
        self._paint_dot()

    def mousePressEvent(self, event) -> None:
        if self.shot.isVisible() and self.shot.geometry().contains(event.position().toPoint()) and self._shot_path:
            _v0 = QDialog(self)
            _v0.setWindowTitle('失败截图')
            _v2 = QVBoxLayout(_v0)
            _v1 = QLabel()
            _v1.setPixmap(QPixmap(self._shot_path).scaled(1000, 700, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            _v2.addWidget(_v1)
            _v0.exec()
            return
        self.clicked.emit(self.key)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        from flow_studio.ui.ui_widgets import copy_text
        copy_text(self.key, getattr(self, 'on_copied', None))
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:
        from PySide6.QtWidgets import QMenu
        from flow_studio.ui.ui_widgets import copy_text
        _v1 = QMenu(self)
        _v0 = _v1.addAction('复制账号标识')
        _v0.triggered.connect(lambda: copy_text(self.key, getattr(self, 'on_copied', None)))
        _v1.exec(event.globalPos())

class MonitorSummaryBar(QFrame):
    open_monitor = Signal()

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self._init_ui(ctx)

    def _init_ui(self, ctx):
        self.setObjectName('summaryBar')
        _v1 = QHBoxLayout(self)
        _v1.setContentsMargins(12, 4, 12, 4)
        self.label = QLabel('浏览器状态：—')
        self.label.setStyleSheet('font-weight:bold;')
        _v1.addWidget(self.label)
        _v1.addStretch()
        _v0 = QPushButton(qta.icon('fa5s.tv'), '打开监控大屏')
        _v0.clicked.connect(self.open_monitor.emit)
        _v1.addWidget(_v0)

    def refresh(self) -> None:
        _v4 = snap.global_metrics(self.ctx.ledger.all(), self.ctx.pool.list())
        _v2 = ''
        _v5: list[str] = []
        _v3 = getattr(self.ctx, 'engine', None)
        if _v3 is not None:
            _v0 = _v3.concurrency_snapshot()
            _v2 = f"并发 {_v0['inflight']}/{_v0['global_cap']} · 排队 {len(_v0['queue'])} · "
            _v5 = sorted(_v0['captcha_paused'])
        _v1 = f"⚠ 验证码暂停 {','.join(_v5)} · " if _v5 else ''
        self.label.setText(f"{_v1}{_v2}运行中 {_v4['running']} · 待处理 {_v4['pending']} · 今日完成 {_v4['today_done']} · 失败 {_v4['failed']} · 可用账号 {_v4['available_accounts']}/{_v4['total_accounts']} · 冷却 {_v4['cooling_accounts']}")

class MonitorPanel(QWidget):

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self._init_ui(ctx)

    def _init_ui(self, ctx):
        self._theme_id = str(ctx.config.get('general.theme', 'pastel'))
        self.density = str(ctx.config.get('ui.monitor_density', 'standard'))
        if self.density not in DENSITIES:
            self.density = 'standard'
        self.zoom = clamp_zoom(float(ctx.config.get('ui.monitor_zoom', 1.0)))
        self._zoom_persister = ZoomPersister(ctx.config, 'ui.monitor_zoom', self)
        from flow_studio.ui.ui_widgets import page_layout
        _v6 = page_layout(self)
        _v7 = QHBoxLayout()
        self.metrics: dict[str, _MetricBlock] = {}
        for _v4, _v5 in [('pending', '队列待处理'), ('running', '运行中'), ('done', '已完成'), ('failed', '失败'), ('today_done', '今日产量'), ('success_rate', '成功率'), ('avg_sec', '平均单任务'), ('accounts', '可用/冷却账号')]:
            _v3 = _MetricBlock(_v5)
            self.metrics[_v4] = _v3
            _v7.addWidget(_v3)
        _v6.addLayout(_v7)
        self.scheduler_label = QLabel('调度：—')
        self.scheduler_label.setWordWrap(True)
        self.scheduler_label.setToolTip('有效上限=min(最大线程数,同IP上限,平台上限)；轮换顺序=登录态浏览器最久未用优先，完成释放名额后下一个顶替；设置页「调度与线程池」可改')
        _v6.addWidget(self.scheduler_label)
        self.captcha_strip = QFrame()
        self.captcha_strip.setObjectName('captchaStrip')
        self._captcha_row = QHBoxLayout(self.captcha_strip)
        self._captcha_row.setContentsMargins(12, 4, 12, 4)
        self.captcha_label = QLabel('')
        self.captcha_label.setStyleSheet('font-weight:bold;')
        self.captcha_label.setToolTip('该平台触发验证码后调度已暂停（防风控扩大）：请到对应浏览器人工完成验证码，再点恢复调度')
        self._captcha_row.addWidget(self.captcha_label)
        self._captcha_row.addStretch()
        self._captcha_buttons: dict[str, QPushButton] = {}
        self._captcha_shown: tuple = ()
        self.captcha_strip.hide()
        _v6.addWidget(self.captcha_strip)
        from flow_studio.ui.ui_widgets import LabeledComboBox
        _v2 = QHBoxLayout()
        _v2.setSpacing(6)
        self.density_combo = LabeledComboBox([('紧凑', 'compact'), ('标准', 'standard'), ('详细', 'detail')], tooltip='卡片密度', category='密度')
        self.density_combo.setCurrentIndex(self.density_combo.findData(self.density))
        self.density_combo.currentIndexChanged.connect(lambda: self.set_density(self.density_combo.currentData()))
        _v2.addWidget(self.density_combo)
        self.status_filter = LabeledComboBox([(_v8, _v9) for _v9, _v8 in _STATUS_FILTERS], tooltip='按状态筛选', category='状态')
        self.status_filter.currentIndexChanged.connect(lambda: self.refresh())
        _v2.addWidget(self.status_filter)
        self.platform_filter = WideComboBox()
        self.platform_filter.setMinimumWidth(130)
        self.platform_filter.addItem('全部平台', '')
        self.platform_filter.currentIndexChanged.connect(lambda: self.refresh())
        _v2.addWidget(self.platform_filter)
        self.group_combo = LabeledComboBox([('不分组', 'none'), ('按平台', 'platform'), ('按状态', 'status')], tooltip='分组方式', category='分组')
        self.group_combo.currentIndexChanged.connect(lambda: self.refresh())
        _v2.addWidget(self.group_combo)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText('搜索账号 / 邮箱…')
        self.search_edit.setMinimumWidth(220)
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(lambda: self.refresh())
        _v2.addWidget(self.search_edit, stretch=1)
        from flow_studio.ui.ui_widgets import LabeledSlider
        self.zoom_slider = LabeledSlider('缩放', 60, 180, round(self.zoom * 100), 100, unit='%')
        self.zoom_slider.setToolTip('卡片缩放（双击恢复 100%，也可 Ctrl+滚轮）')
        self.zoom_slider.valueChanged.connect(lambda v: self.set_zoom(v / 100.0, from_slider=True))
        _v2.addWidget(self.zoom_slider)
        self.zoom_label = self.zoom_slider.value_label
        _v6.addLayout(_v2)
        self.alert_strip = QFrame()
        self.alert_strip.setObjectName('alertStrip')
        _v1 = QHBoxLayout(self.alert_strip)
        _v1.setContentsMargins(12, 4, 12, 4)
        self.alert_label = QLabel('')
        self.alert_label.setStyleSheet('font-weight:bold;')
        _v1.addWidget(self.alert_label)
        _v1.addStretch()
        _v0 = QPushButton('只看异常')
        _v0.clicked.connect(self._filter_alerts)
        _v1.addWidget(_v0)
        self.alert_strip.hide()
        _v6.addWidget(self.alert_strip)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._sections_host = QWidget()
        self._sections_layout = QVBoxLayout(self._sections_host)
        self._sections_layout.setContentsMargins(0, 0, 0, 0)
        self._sections_layout.setSpacing(10)
        self.scroll.setWidget(self._sections_host)
        _v6.addWidget(self.scroll, stretch=1)
        self.empty_label = QLabel('账号池为空——浏览器平台先到「账号池」添加账号；Codex 为 CLI 平台，无账号池，终端 codex login 后直接提交')
        _v6.addWidget(self.empty_label)
        self._wheel_zoom = CtrlWheelZoom(self._on_wheel_zoom, self)
        self.scroll.viewport().installEventFilter(self._wheel_zoom)
        self.cards: dict[str, WorkerCard] = {}
        self._layout_signature = None
        self._breath_timer = QTimer(self)
        self._breath_timer.timeout.connect(self._breathe)
        self._breath_timer.start(600)

    def set_density(self, density: str) -> None:
        if density not in DENSITIES:
            return
        self.density = density
        self.ctx.config.set('ui.monitor_density', density)
        if self.density_combo.currentData() != density:
            self.density_combo.blockSignals(True)
            self.density_combo.setCurrentIndex(self.density_combo.findData(density))
            self.density_combo.blockSignals(False)
        for _v0 in self.cards.values():
            _v0.set_density_zoom(density, self.zoom)
        self._relayout()

    def set_zoom(self, zoom: float, from_slider: bool=False) -> None:
        zoom = clamp_zoom(zoom)
        if zoom == self.zoom:
            return
        self.zoom = zoom
        self.zoom_label.setText(f'{zoom:.0%}')
        if not from_slider:
            self.zoom_slider.blockSignals(True)
            self.zoom_slider.setValue(round(zoom * 100))
            self.zoom_slider.blockSignals(False)
        for _v0 in self.cards.values():
            _v0.set_density_zoom(self.density, zoom)
        self._zoom_persister.schedule(zoom)
        self._relayout()

    def _on_wheel_zoom(self, steps: int) -> None:
        self.set_zoom(zoom_after(self.zoom, steps))

    def set_theme(self, theme_id: str) -> None:
        self._theme_id = theme_id
        for _v0 in self.cards.values():
            _v0.set_theme(theme_id)

    def _filter_alerts(self) -> None:
        _v0 = self.status_filter.findData('alert')
        if _v0 >= 0:
            self.status_filter.setCurrentIndex(_v0)

    def _breathe(self) -> None:
        for _v0 in self.cards.values():
            if _v0.isVisible():
                _v0.breathe(_v0._status == 'busy')

    def _visible_accounts(self, accounts):
        _v4 = self.status_filter.currentData() or ''
        _v3 = self.platform_filter.currentData() or ''
        _v1 = self.search_edit.text().strip().lower()
        _v2 = []
        for _v0 in accounts:
            if _v3 and _v0.platform != _v3:
                continue
            if _v4 == 'alert' and _v0.status not in _ALERT_STATUSES:
                continue
            if _v4 and _v4 != 'alert' and (_v0.status != _v4):
                continue
            if _v1 and _v1 not in f'{_v0.id} {_v0.label} {_v0.email} {_v0.platform}'.lower():
                continue
            _v2.append(_v0)
        return _v2

    def _group_key(self, account) -> str:
        _v0 = self.group_combo.currentData() or 'none'
        if _v0 == 'platform':
            return account.platform
        if _v0 == 'status':
            return snap.STATUS_STYLE.get(account.status, (account.status,))[0]
        return ''

    def _relayout(self) -> None:
        self._layout_signature = None
        self.refresh()

    def _rebuild_sections(self, visible) -> None:
        for _v1 in self.cards.values():
            _v1.setParent(None)
        while self._sections_layout.count():
            _v7 = self._sections_layout.takeAt(0)
            _v9 = _v7.widget()
            if _v9 is not None:
                _v9.setParent(None)
                _v9.deleteLater()
        _v4: dict[str, list] = {}
        for _v0 in visible:
            _v4.setdefault(self._group_key(_v0), []).append(_v0)
        for _v3, _v8 in _v4.items():
            if _v3:
                _v5 = QLabel(f'<b>{_v3}</b>（{len(_v8)}）')
                self._sections_layout.addWidget(_v5)
            _v6 = QWidget()
            _v2 = FlowLayout(_v6, spacing=max(4, round(6 * self.zoom)))
            for _v0 in _v8:
                _v1 = self.cards[f'{_v0.platform}/{_v0.id}']
                _v2.addWidget(_v1)
                _v1.show()
            _v6.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            self._sections_layout.addWidget(_v6)
        self._sections_layout.addStretch()

    def refresh(self) -> None:
        _v15 = time.time()
        _v22 = self.ctx.ledger.all()
        _v1 = self.ctx.pool.list()
        _v12 = snap.global_metrics(_v22, _v1, _v15)
        self.metrics['pending'].set_value(str(_v12['pending']))
        self.metrics['running'].set_value(str(_v12['running']))
        self.metrics['done'].set_value(str(_v12['done']))
        self.metrics['failed'].set_value(str(_v12['failed']))
        self.metrics['today_done'].set_value(str(_v12['today_done']))
        self.metrics['success_rate'].set_value('—' if _v12['success_rate'] is None else f"{_v12['success_rate']:.0f}%")
        self.metrics['avg_sec'].set_value('—' if _v12['avg_sec'] is None else snap.fmt_duration(_v12['avg_sec']))
        self.metrics['accounts'].set_value(f"{_v12['available_accounts']}/{_v12['cooling_accounts']}")
        _v6 = getattr(self.ctx, 'engine', None)
        _v21 = _v6.concurrency_snapshot() if _v6 is not None else None
        self._refresh_scheduler(_v21)
        self._refresh_captcha_strip(sorted(_v21['captcha_paused']) if _v21 is not None else [])
        _v17 = sorted({_v0.platform for _v0 in _v1})
        if [self.platform_filter.itemData(_v7) for _v7 in range(self.platform_filter.count())] != [''] + _v17:
            _v5 = self.platform_filter.currentData()
            self.platform_filter.blockSignals(True)
            self.platform_filter.clear()
            self.platform_filter.addItem('全部平台', '')
            for _v16 in _v17:
                self.platform_filter.addItem(_v16, _v16)
            _v8 = self.platform_filter.findData(_v5 or '')
            self.platform_filter.setCurrentIndex(max(0, _v8))
            self.platform_filter.blockSignals(False)
        _v2 = [_v0 for _v0 in _v1 if _v0.status in _ALERT_STATUSES]
        if _v2:
            _v14 = '、'.join((f'{_v0.label or _v0.id}({snap.STATUS_STYLE.get(_v0.status, (_v0.status,))[0]})' for _v0 in _v2[:6]))
            _v13 = f' 等 {len(_v2)} 个' if len(_v2) > 6 else ''
            self.alert_label.setText(f'⚠ 异常账号 {len(_v2)} 个：{_v14}{_v13}')
            self.alert_strip.show()
        else:
            self.alert_strip.hide()
        _v10 = [f'{_v0.platform}/{_v0.id}' for _v0 in _v1]
        for _v9 in list(self.cards):
            if _v9 not in _v10:
                _v3 = self.cards.pop(_v9)
                _v3.setParent(None)
                _v3.deleteLater()
        for _v9 in _v10:
            if _v9 not in self.cards:
                _v3 = WorkerCard(_v9)
                _v3.set_theme(self._theme_id)
                _v3.set_density_zoom(self.density, self.zoom)
                _v3.clicked.connect(self._on_card_clicked)
                self.cards[_v9] = _v3
        _v23 = self._visible_accounts(_v1)
        _v24 = {f'{_v0.platform}/{_v0.id}' for _v0 in _v23}
        _v20 = (self.group_combo.currentData(), tuple((f'{_v0.platform}/{_v0.id}:{self._group_key(_v0)}' for _v0 in _v23)))
        if _v20 != self._layout_signature:
            self._layout_signature = _v20
            for _v9, _v3 in self.cards.items():
                if _v9 not in _v24:
                    _v3.hide()
            self._rebuild_sections(_v23)
        self.empty_label.setVisible(not _v1)
        _v19 = getattr(self.ctx.browser, 'sessions', {})
        _v4 = getattr(self.ctx.browser, 'is_plugin_account_connected', None)
        _v11 = getattr(self.ctx.engine, 'live_stage', {})
        for _v0 in _v23:
            _v9 = f'{_v0.platform}/{_v0.id}'
            _v18 = bool(_v4(_v0.platform, _v0.id) if callable(_v4) else False)
            self.cards[_v9].update_card(snap.account_card(_v0, _v22, session=_v19.get(_v9), live_stage=_v11, now=_v15, plugin_connected=_v18))

    def _refresh_captcha_strip(self, paused=None) -> None:
        if paused is None:
            paused = captcha_paused_platforms(getattr(self.ctx, 'engine', None))
        paused = tuple(paused)
        if paused == self._captcha_shown:
            return
        self._captcha_shown = paused
        for _v0 in self._captcha_buttons.values():
            self._captcha_row.removeWidget(_v0)
            _v0.setParent(None)
            _v0.deleteLater()
        self._captcha_buttons = {}
        if not paused:
            self.captcha_strip.hide()
            return
        self.captcha_label.setText(f"⚠ 验证码暂停调度：{', '.join(paused)}（人工完成验证码后点恢复）")
        for _v1 in paused:
            _v0 = QPushButton(f'恢复 {_v1} 调度')
            _v0.setToolTip(f'确认已人工完成 {_v1} 验证码后恢复该平台任务调度')
            _v0.clicked.connect(lambda _c=False, p=_v1: self.resume_captcha_platform(p))
            self._captcha_row.addWidget(_v0)
            self._captcha_buttons[_v1] = _v0
        self.captcha_strip.show()

    def resume_captcha_platform(self, platform: str) -> bool:
        _v0 = getattr(self.ctx, 'engine', None)
        _v1 = getattr(_v0, 'resume_platform_scheduling', None)
        if not callable(_v1):
            return False
        _v2 = bool(_v1(platform))
        self._captcha_shown = ()
        self._refresh_captcha_strip()
        return _v2

    def _refresh_scheduler(self, c=None) -> None:
        if c is None:
            _v1 = getattr(self.ctx, 'engine', None)
            if _v1 is None:
                self.scheduler_label.setText('调度：引擎未就绪')
                return
            c = _v1.concurrency_snapshot()
        _v5 = '自动轮换' if c['assignment_mode'] == 'auto' else '手动指定'
        _v6 = [f"并发占用 {c['inflight']}/{c['global_cap']}（最大线程 {c['max_threads']} · 同IP {c['max_active_per_ip']} · 线程池 {c['thread_pool']['threads']}/{c['thread_pool']['capacity']}）", f'分配：{_v5}', f"排队 {len(c['queue'])}", f"登录轮询 {c['login_poll_seconds']}s" if c['login_poll_seconds'] else '登录轮询关']
        for _v7, _v9 in sorted(c['rotation'].items()):
            _v8 = '→'.join((_v4['account_id'].replace('account_', '#') for _v4 in _v9['rotation'][:8]))
            _v0 = ','.join((a.replace('account_', '#') for a in _v9['busy']))
            _v6.append(f"{_v7} 登录态 {_v9['logged_in']} · 占用 {_v9['running']}/{_v9['cap']}" + (f'（{_v0}）' if _v0 else '') + (f' · 轮换队列 {_v8}' if _v8 else ''))
        _v3 = c.get('heartbeat') or {}
        if _v3:
            _v10 = {}
            for _v4 in _v3.values():
                _v10[_v4.get('state', '')] = _v10.get(_v4.get('state', ''), 0) + 1
            _v6.append('心跳 ' + ' · '.join((f'{k}{v}' for k, v in sorted(_v10.items()) if k)))
        if c['queue']:
            _v2 = c['queue'][0]
            _v6.append(f"队首 #{_v2['position']}：{_v2['wait_reason']}")
        self.scheduler_label.setText('调度：' + ' ｜ '.join(_v6))

    def _on_card_clicked(self, key: str) -> None:
        _v2, _v1 = key.split('/', 1)
        _v0 = self.ctx.pool.get(_v2, _v1)
        if _v0:
            self.ctx.toggle_browser_visible(_v0)
