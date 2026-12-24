#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import logging
import sys
import time
from dataclasses import dataclass
from pathlib import Path
import qtawesome as qta
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget
from flow_studio.common.app_meta import APP_ID, APP_NAME
from flow_studio.ui.ui_widgets import WideComboBox
_log = logging.getLogger('flow_studio.ui_interaction')
SHORTCUTS: list[tuple[str, str, str]] = [('Ctrl+Return', '提交全部草稿', '批量刷图'), ('Ctrl+V', '粘贴导入 Prompt（表格外）', '批量刷图'), ('Ctrl+F', '聚焦当前页搜索框', '全局'), ('Ctrl+S', '保存草稿', '批量刷图'), ('Ctrl+Z', '撤销删除/清空/批量修改', '批量刷图'), ('Ctrl+Shift+Z', '重做', '批量刷图'), ('Delete', '删除选中草稿行（可撤销）', '批量刷图'), ('Ctrl+A', '全选行', '表格'), ('Esc', '清空搜索 / 关闭弹窗 / 取消操作', '全局'), ('Ctrl+1 … Ctrl+7', '切换 Tab 页', '全局'), ('Ctrl++ / Ctrl+-', '全局字号放大 / 缩小', '全局'), ('Ctrl+0', '缩放复位', '全局'), ('Ctrl+滚轮', '动态调整卡片/行高大小', '大屏/表格'), ('F1', '打开当前页对应的帮助章节', '全局'), ('Ctrl+Q', '退出程序', '全局')]

def shortcuts_html() -> str:
    _v0 = ''.join((f'<tr><td><code>{k}</code></td><td>{a}</td><td>{s}</td></tr>' for k, a, s in SHORTCUTS))
    return f'<table><tr><th>快捷键</th><th>作用</th><th>范围</th></tr>{_v0}</table>'

class ShortcutHelpDialog(QDialog):

    def __init__(self, parent=None):
        super().__init__(parent)
        self._init_ui(parent)

    def _init_ui(self, parent=None):
        self.setWindowTitle('快捷键一览')
        self.setMinimumSize(460, 420)
        _v5 = QVBoxLayout(self)
        _v8 = QTableWidget(len(SHORTCUTS), 3)
        _v8.setHorizontalHeaderLabels(['快捷键', '作用', '范围'])
        _v8.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        _v8.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        for _v6, (_v4, _v0, _v7) in enumerate(SHORTCUTS):
            for _v2, _v9 in enumerate((_v4, _v0, _v7)):
                _v8.setItem(_v6, _v2, QTableWidgetItem(_v9))
        _v8.resizeColumnsToContents()
        _v8.horizontalHeader().setStretchLastSection(True)
        _v5.addWidget(_v8)
        self.table = _v8
        _v1 = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        _v1.rejected.connect(self.reject)
        _v1.accepted.connect(self.accept)
        _v3 = _v1.button(QDialogButtonBox.StandardButton.Close)
        if _v3 is not None:
            _v3.setDefault(True)
            _v3.clicked.connect(self.accept)
        _v5.addWidget(_v1)

def confirm_danger(parent, title: str, text: str, confirm_text: str='确认删除', count: int | None=None, undoable: bool=False) -> bool:
    if count is not None:
        text = f'{text}\n\n共 {count} 项。'
    if undoable:
        text += '\n（操作后可按 Ctrl+Z 撤销）'
    _v0 = QMessageBox(parent)
    _v0.setIcon(QMessageBox.Icon.Warning)
    _v0.setWindowTitle(title)
    _v0.setText(text)
    _v2 = _v0.addButton(confirm_text, QMessageBox.ButtonRole.DestructiveRole)
    _v1 = _v0.addButton('取消', QMessageBox.ButtonRole.RejectRole)
    _v0.setDefaultButton(_v1)
    _v0.setEscapeButton(_v1)
    _v0.exec()
    return _v0.clickedButton() is _v2

def show_error(parent, title: str, reason: str, next_step: str='', detail: str='') -> None:
    _v3 = reason
    if next_step:
        _v3 += f'\n\n下一步：{next_step}'
    _v0 = QMessageBox(parent)
    _v0.setIcon(QMessageBox.Icon.Critical)
    _v0.setWindowTitle(title)
    _v0.setText(_v3)
    if detail:
        _v0.setDetailedText(detail)
    _v1 = _v0.addButton('复制错误详情', QMessageBox.ButtonRole.ActionRole)
    _v2 = _v0.addButton('知道了', QMessageBox.ButtonRole.AcceptRole)
    _v0.setDefaultButton(_v2)

    def _copy():
        from flow_studio.ui.ui_widgets import copy_text
        copy_text(f'{title}\n{reason}\n{next_step}\n{detail}'.strip())
    _v1.clicked.connect(_copy)
    _v0.exec()

class EmptyState(QWidget):

    def __init__(self, icon: str, title: str, hint: str, action_text: str='', parent=None):
        super().__init__(parent)
        self._init_ui(icon, title, hint, action_text, parent)

    def _init_ui(self, icon: str, title: str, hint: str, action_text: str='', parent=None):
        _v2 = QVBoxLayout(self)
        _v2.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _v1 = QLabel()
        _v1.setPixmap(qta.icon(icon, color='#9e9e9e').pixmap(40, 40))
        _v1.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _v2.addWidget(_v1)
        _v4 = QLabel(title)
        _v4.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _v4.setStyleSheet('font-size: 15px; font-weight: bold;')
        _v2.addWidget(_v4)
        _v0 = QLabel(hint)
        _v0.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _v0.setWordWrap(True)
        _v2.addWidget(_v0)
        self.action_btn = None
        if action_text:
            self.action_btn = QPushButton(action_text)
            self.action_btn.setToolTip(hint)
            self.action_btn.setMinimumHeight(32)
            _v3 = QHBoxLayout()
            _v3.addStretch()
            _v3.addWidget(self.action_btn)
            _v3.addStretch()
            _v2.addLayout(_v3)

class Notifier(QObject):

    def __init__(self, config, tray=None, status_cb=None, parent=None):
        super().__init__(parent)
        self.config = config
        self.tray = tray
        self.status_cb = status_cb
        self.sent: list[tuple[str, str]] = []

    @property
    def enabled(self) -> bool:
        return bool(self.config.get('ui.desktop_notify', True))

    @property
    def sound_enabled(self) -> bool:
        return bool(self.config.get('ui.notify_sound', False))

    def notify(self, title: str, message: str, *, kind: str='info') -> bool:
        if not self.enabled:
            return False
        self.sent.append((title, message))
        _v1 = False
        if self.tray is not None:
            try:
                from PySide6.QtWidgets import QSystemTrayIcon
                _v0 = QSystemTrayIcon.MessageIcon.Critical if kind == 'error' else QSystemTrayIcon.MessageIcon.Information
                self.tray.showMessage(title, message, _v0, 6000)
                _v1 = True
            except Exception:
                _v1 = False
        if self.status_cb is not None:
            self.status_cb(f'{title}：{message}')
            _v1 = True
        if self.sound_enabled:
            QApplication.beep()
        return _v1

class RecentItems:

    def __init__(self, config, key: str, limit: int=8):
        self.config = config
        self.key = key
        self.limit = limit

    def list(self) -> list[str]:
        _v0 = self.config.get(self.key, [])
        return [str(_v1) for _v1 in _v0] if isinstance(_v0, list) else []

    def add(self, item: str) -> list[str]:
        item = (item or '').strip()
        if not item:
            return self.list()
        _v0 = [_v1 for _v1 in self.list() if _v1 != item]
        _v0.insert(0, item)
        _v0 = _v0[:self.limit]
        self.config.set(self.key, _v0)
        return _v0

    def clear(self) -> None:
        self.config.set(self.key, [])

def clean_paste_text(text: str, *, trim: bool=True) -> str:
    text = (text or '').replace('\u200b', '').replace('\ufeff', '')
    return text.strip() if trim else text

def is_valid_url(text: str) -> bool:
    text = (text or '').strip()
    if not text or ' ' in text:
        return False
    from urllib.parse import urlparse
    _v0 = urlparse(text)
    return _v0.scheme in ('http', 'https') and bool(_v0.netloc)

def path_state(text: str) -> str:
    text = (text or '').strip()
    if not text:
        return 'empty'
    return 'exists' if Path(text).expanduser().exists() else 'missing'

def apply_path_validation(edit, *, required: bool=False) -> str:
    _v0 = path_state(edit.text())
    if _v0 == 'missing' or (required and _v0 == 'empty'):
        edit.setStyleSheet('border: 1px solid #e53935;')
        edit.setToolTip('路径不存在，请检查或点「选择」重新选')
    elif _v0 == 'exists':
        edit.setStyleSheet('border: 1px solid #43a047;')
        edit.setToolTip('路径存在 ✓')
    else:
        edit.setStyleSheet('')
    return _v0

def mark_required(label_text: str, required: bool=True) -> str:
    return f'{label_text} *' if required else label_text

def first_missing_required(fields: list[tuple[str, object]]) -> str:
    for _v0, _v2 in fields:
        _v1 = ''
        if hasattr(_v2, 'text'):
            _v1 = _v2.text()
        elif hasattr(_v2, 'currentText'):
            _v1 = _v2.currentText()
        if not str(_v1 or '').strip():
            if hasattr(_v2, 'setFocus'):
                _v2.setFocus()
            return _v0
    return ''

def clamp_hint(value: float, lo: float, hi: float) -> tuple[float, str]:
    _v0 = max(lo, min(hi, value))
    if _v0 != value:
        return (_v0, f'已钳制到范围 {lo}–{hi}（{_v0:g}）')
    return (_v0, '')

@dataclass
class PreflightReport:
    total: int
    available: int
    unavailable: list[str]
    warnings: list[str]

    @property
    def ok(self) -> bool:
        return self.available > 0

    def summary(self) -> str:
        _v0 = [f'账号预检：共 {self.total} 个，可用 {self.available} 个']
        if self.unavailable:
            _v0.append('不可用：')
            _v0.extend((f'  · {x}' for x in self.unavailable[:12]))
            if len(self.unavailable) > 12:
                _v0.append(f'  · …另有 {len(self.unavailable) - 12} 个')
        if self.warnings:
            _v0.append('预警：')
            _v0.extend((f'  · {x}' for x in self.warnings[:12]))
        return '\n'.join(_v0)

def preflight_accounts(accounts, *, now: float | None=None, low_points: float=10.0) -> PreflightReport:
    now = time.time() if now is None else now
    _v4: list[str] = []
    _v5: list[str] = []
    _v1 = 0
    for _v0 in accounts:
        _v2 = f'{_v0.platform}/{_v0.id}'
        _v3 = []
        if _v0.status in ('unusable', 'error'):
            _v3.append(_v0.note or '账号异常')
        elif _v0.status == 'rate_limited':
            _v3.append('限流中')
        elif not _v0.logged_in:
            _v3.append('未登录/登录过期')
            _v5.append(f'{_v2} 登录过期，建议一键重登')
        elif _v0.cooldown_until > now:
            _v3.append(f'冷却中（还差 {(_v0.cooldown_until - now) / 60:.0f} 分钟）')
        elif _v0.points <= 0 and (not getattr(_v0, 'buckets', False)) and (not getattr(_v0, 'unlimited', False)):
            _v3.append('积分已耗尽')
        if _v3:
            _v4.append(f"{_v2}：{'；'.join(_v3)}")
        else:
            _v1 += 1
            if 0 < _v0.points <= low_points:
                _v5.append(f'{_v2} 积分将耗尽（剩 {_v0.points:.0f} 点）')
    return PreflightReport(total=len(accounts), available=_v1, unavailable=_v4, warnings=_v5)

def sample_rows():
    from flow_studio.common import prompt_rows as pr
    return [pr.PromptRow(batch_name='示例', platform='flow', prompt='清晨集市，年轻女子侧身闭眼祷告，暖色逆光，纪实摄影风格，竖构图。\n\n第二段：背景人群虚化，主体在画面前方领头突出，情绪饱满。'), pr.PromptRow(batch_name='示例', platform='flow', prompt='雨后街道，老匠人修补渔网，手部特写，柔和散射光，胶片质感。'), pr.PromptRow(batch_name='示例', platform='vidu', prompt='海边日出，渔船缓缓离港，海鸥掠过镜头，电影感运镜，5 秒。')]
FIRST_RUN_WELCOME_AND_DISCLAIMER_HTML = "<div style='line-height:1.58; font-size:13px;'><p style='margin:0 0 6px 0;'><b>👋 欢迎使用 AFS！</b>不用懂复杂设置，不管是单次做几张，还是<b>大批量生产、全天全自动化连续挂机运行</b>（这正是 AFS 的拿手强项），都能帮你自动跑完：</p><ul style='margin:0 0 8px 0; padding-left:18px;'><li><b>短视频链接翻版出新图</b>：参考视频人物风格提炼生成词，<b>纯靠文字画出全新原创高清大图</b>（不直接搬用原视频人脸，避免版权风险），还能配好热门文案自动传网盘；</li><li><b>参考照片做图 / 多角度套图</b>：<b>你自己的照片</b>垫着原图生成，保证长相不走样；<b>拿别人的图翻版创新</b>则只学风格纯靠文字出新图，自动挑好图、调好颜色；</li><li><b>直接批量刷图 / 生视频</b>：在「账号池」连上浏览器账号，把几条或几百条生成词放进「批量刷图」表格（或接上 AI 聊天直接发想法），一键排队出片、高清放大并把关质量。</li></ul><p style='margin:0 0 8px 0;'><b>🔒 3 条安全承诺，请放心使用：</b><br/>• <b>不碰私人文件</b>：只在软件指定的做图文件夹干活，绝不翻看其他私人文件与账号密码；<br/>• <b>不改电脑系统</b>：绝不偷偷装其他软件，绝不乱改你电脑的任何系统设置；<br/>• <b>省心不浪费次数</b>：正常做图一口气干完不烦你；重画几次仍不理想会自动停下喊你看一眼。</p><div style='margin:8px 0 4px 0; padding:10px 12px; background-color:#FFF4D6; color:#8A3B00; border-left:5px solid #E67E22; border-radius:4px; font-weight:bold;'>⚠️ 【重要免责声明 · 使用前必读】<br/>最终的出图质量或视频效果与 AFS 软件本身无关——软件只是为了提高效率、自动化完成重复操作流程！<br/>如果对生成的画面效果不满意，请自行优化或调整你的 prompt / 提示词 / 生成词，或者多尝试调整、学习、提高与 AI 大脑 / 类 GPT 工具沟通表达想法的能力！</div></div>"

class FirstRunWizard(QDialog):

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._init_ui(ctx, parent)

    def _init_ui(self, ctx, parent=None):
        from PySide6.QtWidgets import QScrollArea
        from flow_studio.common.app_meta import format_version
        from flow_studio.ui import themes
        from flow_studio.ui.ui_widgets import keep_button_text_visible
        self.setWindowTitle(f'欢迎使用 {APP_NAME} {format_version()} — 使用说明与免责声明')
        self.setMinimumSize(640, 520)
        self.resize(680, 560)
        _v6 = QVBoxLayout(self)
        _v6.setSpacing(10)
        _v9 = QScrollArea(self)
        _v9.setWidgetResizable(True)
        _v2 = QWidget()
        _v3 = QVBoxLayout(_v2)
        _v3.setContentsMargins(8, 6, 8, 6)
        self.welcome_label = QLabel(FIRST_RUN_WELCOME_AND_DISCLAIMER_HTML)
        self.welcome_label.setTextFormat(Qt.TextFormat.RichText)
        self.welcome_label.setWordWrap(True)
        _v3.addWidget(self.welcome_label)
        _v3.addStretch(1)
        _v9.setWidget(_v2)
        _v6.addWidget(_v9, 1)
        _v8 = QHBoxLayout()
        _v8.addWidget(QLabel('界面主题'))
        self.theme_combo = WideComboBox()
        for _v10, _v7 in themes.theme_options():
            self.theme_combo.addItem(_v7, _v10)
        _v4 = str(ctx.config.get('general.theme', 'pastel'))
        self.theme_combo.setCurrentIndex(max(0, self.theme_combo.findData(_v4)))
        _v8.addWidget(self.theme_combo, 1)
        _v6.addLayout(_v8)
        _v5 = bool(ctx.config.get('ui.disclaimer_accepted', False))
        self.load_sample = QCheckBox('载入 3 条示例任务方便体验（随时可一键清除）')
        self.load_sample.setChecked(not _v5)
        _v6.addWidget(self.load_sample)
        self.go_pool = QCheckBox('进入后先打开「账号池」连接浏览器账号')
        self.go_pool.setChecked(not _v5)
        _v6.addWidget(self.go_pool)
        _v11 = QLabel('点击「同意并进入 AFS」即表示你已阅读并同意上述说明与免责声明；不同意将直接退出软件。')
        _v11.setWordWrap(True)
        _v6.addWidget(_v11)
        _v0 = QHBoxLayout()
        _v0.setContentsMargins(0, 4, 0, 0)
        self.dont_show_again = QCheckBox('下次启动不再显示')
        self.dont_show_again.setChecked(bool(ctx.config.get('ui.hide_welcome_disclaimer', False)))
        _v0.addWidget(self.dont_show_again)
        _v0.addStretch(1)
        _v1 = QDialogButtonBox()
        self.reject_btn = _v1.addButton('不同意并退出', QDialogButtonBox.ButtonRole.RejectRole)
        self.accept_btn = _v1.addButton('同意并进入 AFS', QDialogButtonBox.ButtonRole.AcceptRole)
        self.accept_btn.setDefault(True)
        keep_button_text_visible(self.reject_btn)
        keep_button_text_visible(self.accept_btn)
        self.reject_btn.clicked.connect(lambda *_: self.reject())
        self.accept_btn.clicked.connect(lambda *_: self.accept())
        _v0.addWidget(_v1)
        _v6.addLayout(_v0)

    def choices(self) -> dict:
        return {'theme': self.theme_combo.currentData(), 'load_sample': self.load_sample.isChecked(), 'go_pool': self.go_pool.isChecked(), 'dont_show_again': self.dont_show_again.isChecked()}

class SingleInstance(QObject):
    show_requested = Signal()
    mcp_stdio_requested = Signal()

    def __init__(self, name: str='flow_studio_single', parent=None):
        super().__init__(parent)
        self.name = name
        self._server = None

    def try_acquire(self) -> bool:
        from PySide6.QtNetwork import QLocalServer, QLocalSocket
        _v0 = QLocalSocket()
        _v0.connectToServer(self.name)
        if _v0.waitForConnected(300):
            _v0.write(b'show')
            _v0.flush()
            _v0.waitForBytesWritten(300)
            _v0.disconnectFromServer()
            return False
        QLocalServer.removeServer(self.name)
        self._server = QLocalServer(self)
        if not self._server.listen(self.name):
            return True
        self._server.newConnection.connect(self._on_connection)
        return True

    def close(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None
        from PySide6.QtNetwork import QLocalServer
        QLocalServer.removeServer(self.name)

    def _on_connection(self):
        _v0 = self._server.nextPendingConnection()
        if _v0 is not None:
            _v0.readyRead.connect(lambda conn=_v0: self._on_message(conn))
            _v0.disconnected.connect(_v0.deleteLater)

    def _on_message(self, conn):
        _v0 = bytes(conn.readAll()).decode('utf-8', 'replace')
        if 'mcp_stdio_blocked' in _v0:
            self.mcp_stdio_requested.emit()
        else:
            self.show_requested.emit()

def notify_running_instance(message: bytes, name: str='flow_studio_single') -> bool:
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtNetwork import QLocalSocket
    _v0 = QCoreApplication.instance() or QCoreApplication([])
    _v1 = QLocalSocket()
    _v1.connectToServer(name)
    if not _v1.waitForConnected(500):
        return False
    _v1.write(message)
    _v1.flush()
    _v1.waitForBytesWritten(500)
    _v1.disconnectFromServer()
    return True
AUTOSTART_NAME = APP_ID
MACOS_LAUNCH_AGENT_LABEL = 'com.flowstudiopro.autostart'

def _macos_plist_path(home: Path) -> Path:
    return home / 'Library' / 'LaunchAgents' / f'{MACOS_LAUNCH_AGENT_LABEL}.plist'

def autostart_enabled(*, home: Path | None=None, platform_name: str | None=None) -> bool:
    _v2 = (platform_name or sys.platform).lower()
    if home is None and _v2.startswith('win'):
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Software\\Microsoft\\Windows\\CurrentVersion\\Run') as _v1:
                winreg.QueryValueEx(_v1, AUTOSTART_NAME)
                return True
        except OSError:
            return False
    _v0 = home or Path.home()
    if _v2 == 'darwin':
        return _macos_plist_path(_v0).exists()
    return (_v0 / '.config' / 'autostart' / 'flow-studio.desktop').exists()

def set_autostart(enabled: bool, command: str='', *, home: Path | None=None, platform_name: str | None=None) -> bool:
    _v7 = (platform_name or sys.platform).lower()
    if not command:
        from flow_studio.common.app_meta import app_launch_argv
        _v1 = app_launch_argv()
        command = ' '.join((f'"{a}"' for a in _v1))
    if home is None and _v7.startswith('win'):
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Software\\Microsoft\\Windows\\CurrentVersion\\Run', 0, winreg.KEY_SET_VALUE) as _v4:
                if enabled:
                    winreg.SetValueEx(_v4, AUTOSTART_NAME, 0, winreg.REG_SZ, command)
                else:
                    try:
                        winreg.DeleteValue(_v4, AUTOSTART_NAME)
                    except OSError:
                        _log.debug('可预期异常已忽略（set_autostart）', exc_info=True)
            return True
        except OSError:
            return False
    _v2 = home or Path.home()
    if _v7 == 'darwin':
        import plistlib
        import shlex
        _v8 = _macos_plist_path(_v2)
        try:
            if enabled:
                _v8.parent.mkdir(parents=True, exist_ok=True)
                _v0 = shlex.split(command) or [sys.executable]
                _v6 = {'Label': MACOS_LAUNCH_AGENT_LABEL, 'ProgramArguments': _v0, 'RunAtLoad': True}
                with _v8.open('wb') as _v3:
                    plistlib.dump(_v6, _v3)
            elif _v8.exists():
                _v8.unlink()
            return True
        except (OSError, ValueError):
            return False
    _v5 = _v2 / '.config' / 'autostart' / 'flow-studio.desktop'
    try:
        if enabled:
            _v5.parent.mkdir(parents=True, exist_ok=True)
            _v5.write_text(f'[Desktop Entry]\nType=Application\nName={AUTOSTART_NAME}\nExec={command}\nIcon=flow-studio-pro\nX-GNOME-Autostart-enabled=true\n', encoding='utf-8')
        elif _v5.exists():
            _v5.unlink()
        return True
    except OSError:
        return False

def reduce_motion(config) -> bool:
    return bool(config.get('ui.reduce_motion', False))
_ime_state = {'composing': False}
try:
    from PySide6.QtCore import QEvent as _QEvent
    _IME_EVENT = _QEvent.Type.InputMethod
    _FOCUS_OUT = _QEvent.Type.FocusOut
except Exception:
    _IME_EVENT = _FOCUS_OUT = None

class _ImeFilter(QObject):

    def eventFilter(self, obj, event):
        _v0 = event.type()
        if _v0 == _IME_EVENT:
            _ime_state['composing'] = bool(getattr(event, 'preeditString', lambda: '')())
        elif _v0 == _FOCUS_OUT:
            _ime_state['composing'] = False
        return False

def install_ime_guard(app=None) -> _ImeFilter:
    app = app or QApplication.instance()
    if app is not None and getattr(app, '_ime_guard', None) is not None:
        return app._ime_guard
    _v0 = _ImeFilter(app)
    if app is not None:
        app.installEventFilter(_v0)
        app._ime_guard = _v0
    return _v0

def ime_composing() -> bool:
    return bool(_ime_state['composing'])

def clipboard_text() -> str:
    _v0 = QApplication.instance()
    return _v0.clipboard().text() if _v0 is not None else ''

def parse_clipboard_paths(text: str) -> list[str]:
    _v2 = []
    for _v1 in (text or '').splitlines():
        _v0 = _v1.strip().strip('"').strip("'")
        if _v0 and Path(_v0).expanduser().exists():
            _v2.append(str(Path(_v0).expanduser()))
    return _v2

def parse_proxy_clipboard(text: str) -> str:
    _v4 = clean_paste_text(text)
    if not _v4:
        raise ValueError('剪贴板为空')
    from flow_studio.common.proxy_util import ProxyError, parse_proxy, proxy_url
    try:
        return proxy_url(parse_proxy(_v4))
    except ProxyError:
        _log.debug('可预期异常已忽略（parse_proxy_clipboard）', exc_info=True)
    _v1 = _v4.split(':')
    if len(_v1) == 4 and _v1[1].isdigit():
        _v0, _v3, _v5, _v2 = _v1
        return proxy_url({'scheme': 'http', 'host': _v0, 'port': int(_v3), 'username': _v5, 'password': _v2})
    raise ValueError(f'识别不了的代理格式：{_v4[:60]}（支持 host:port、host:port:账号:密码、完整代理 URL）')

def clean_totp_secret(text: str) -> str:
    from flow_studio.core.login_manager import extract_secret
    return extract_secret(text or '')
