#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import logging
import time
import qtawesome as qta
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QGroupBox, QHBoxLayout, QLabel, QProgressBar, QPushButton
from flow_studio.core.login_manager import totp as totp_code
from flow_studio.ui.ui_widgets import copy_text
_log = logging.getLogger('flow_studio.ui_totp')

class TotpPanel(QGroupBox):

    def __init__(self, ctx, on_copied=None):
        super().__init__('TOTP 验证码（选中账号 · 双击复制）')
        self.ctx = ctx
        self.on_copied = on_copied
        self.account = None
        self._secret = ''
        self._revealed_until = 0.0
        self._init_ui(ctx, on_copied)

    def _init_ui(self, ctx, on_copied=None):
        _v1 = QHBoxLayout(self)
        _v1.setContentsMargins(8, 2, 8, 4)
        _v1.setSpacing(8)
        self.account_label = QLabel('未选中账号')
        self.account_label.setToolTip('在上方账号表选中一行查看其验证码')
        _v1.addWidget(self.account_label)
        self.code_label = QLabel('------')
        _v0 = self.code_label.font()
        _v0.setPixelSize(22)
        _v0.setBold(True)
        _v0.setFamily('Consolas')
        self.code_label.setFont(_v0)
        self.code_label.setToolTip('当前 6 位验证码（双击复制；密钥永不显示）')
        self.code_label.setCursor(Qt.CursorShape.PointingHandCursor)
        _v1.addWidget(self.code_label)
        self.countdown = QProgressBar()
        self.countdown.setRange(0, 30)
        self.countdown.setMaximumWidth(120)
        self.countdown.setToolTip('验证码剩余有效秒数（30 秒一换）')
        _v1.addWidget(self.countdown)
        self.eye_btn = QPushButton(qta.icon('fa5s.eye'), '显示')
        self.eye_btn.setToolTip('显示验证码（默认遮挡防肩窥，稍后自动重新遮挡）')
        self.eye_btn.clicked.connect(self.reveal)
        _v1.addWidget(self.eye_btn)
        self.copy_btn = QPushButton(qta.icon('fa5s.copy'), '复制验证码')
        self.copy_btn.setToolTip('一键复制当前 6 位验证码到剪贴板')
        self.copy_btn.clicked.connect(self.copy_code)
        _v1.addWidget(self.copy_btn)
        _v1.addStretch()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(500)
        self.refresh()

    def set_account(self, account) -> None:
        self.account = account
        self._secret = ''
        self._revealed_until = 0.0
        if account is None:
            self.account_label.setText('未选中账号')
        else:
            self.account_label.setText(f'{account.platform}/{account.id}')
            if not self.ctx.vault.unlocked:
                self.account_label.setText(f'{account.platform}/{account.id}（保险库未解锁）')
            else:
                _v0 = self.ctx.vault.get_credential(f'{account.platform}/{account.id}') or {}
                self._secret = _v0.get('totp_secret', '') or ''
                if not self._secret:
                    self.account_label.setText(f'{account.platform}/{account.id}（无 2FA 密钥）')
        self.refresh()

    def current_code(self, now: float | None=None) -> str:
        if not self._secret:
            return ''
        try:
            return totp_code(self._secret, now=now)
        except Exception:
            _log.debug('可预期异常回退默认值（current_code）', exc_info=True)
            return ''

    @property
    def revealed(self) -> bool:
        return time.time() < self._revealed_until

    def reveal(self) -> None:
        _v0 = float(self.ctx.config.get('ui.totp_reveal_sec', 15))
        self._revealed_until = time.time() + max(3.0, _v0)
        self.refresh()

    def copy_code(self) -> bool:
        _v0 = self.current_code()
        if not _v0:
            return False
        return copy_text(_v0, self.on_copied)

    def refresh(self) -> None:
        _v1 = time.time()
        _v2 = 30 - int(_v1 % 30)
        self.countdown.setValue(_v2)
        self.countdown.setFormat(f'{_v2}s')
        _v0 = self.current_code(_v1)
        if not _v0:
            self.code_label.setText('------')
            self.eye_btn.setEnabled(False)
            self.copy_btn.setEnabled(False)
            return
        self.eye_btn.setEnabled(True)
        self.copy_btn.setEnabled(True)
        self.code_label.setText(_v0 if self.revealed else '••••••')
        self.eye_btn.setText('已显示' if self.revealed else '显示')

    def mouseDoubleClickEvent(self, event) -> None:
        if self.code_label.geometry().contains(self.mapFromGlobal(event.globalPosition().toPoint())):
            self.copy_code()
        super().mouseDoubleClickEvent(event)
