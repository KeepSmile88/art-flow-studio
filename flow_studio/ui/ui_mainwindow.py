#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import logging
import os
from pathlib import Path
import qtawesome as qta
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QTabWidget, QWidget
from flow_studio.common.app_meta import APP_NAME, WINDOW_TITLE
from flow_studio.platforms import registered_platforms
from flow_studio.ui import themes
from flow_studio.ui.edge_hide import EdgeHide, set_always_on_top
from flow_studio.ui.ui_gdrive import DrivePanel
from flow_studio.ui.ui_monitor import MonitorPanel, MonitorSummaryBar
from flow_studio.ui.ui_output import OutputPanel
from flow_studio.ui.ui_prompt_table import PromptTableWidget
from flow_studio.ui.ui_widgets import WideComboBox, qt_object_alive, safe_emit
MIN_WINDOW_WIDTH = 900
MIN_WINDOW_HEIGHT = 600

def clamp_geometry(x: int, y: int, width: int, height: int, avail) -> tuple[int, int, int, int]:
    _v2, _v3, _v1, _v0 = avail
    width = max(1, min(width, _v1))
    height = max(1, min(height, _v0))
    x = max(_v2, min(x, _v2 + _v1 - width))
    y = max(_v3, min(y, _v3 + _v0 - height))
    return (x, y, width, height)
from flow_studio.ui.settings_schema import SETTINGS_SCHEMA
from flow_studio.ui.ui_pool_page import PoolPageMixin
from flow_studio.ui.ui_settings_page import SettingsPageMixin
_log = logging.getLogger('flow_studio.ui_mainwindow')
_MENU_ICONS = {'import_paste': 'fa5s.paste', 'export_backup': 'fa5s.lock', 'import_backup': 'fa5s.file-import', 'quit': 'fa5s.sign-out-alt', 'load_sample': 'fa5s.flask', 'clear_sample': 'fa5s.eraser', 'export_view': 'fa5s.table', 'export_config': 'fa5s.file-export', 'import_config': 'fa5s.file-import', 'submit_all': 'fa5s.play', 'submit_selected': 'fa5s.check', 'pause': 'fa5s.pause', 'resume': 'fa5s.play', 'search': 'fa5s.search', 'save_draft': 'fa5s.save', 'undo': 'fa5s.undo', 'redo': 'fa5s.redo', 'preflight': 'fa5s.clipboard-check', 'clear_drafts': 'fa5s.trash', 'font_bigger': 'fa5s.search-plus', 'font_smaller': 'fa5s.search-minus', 'zoom_reset': 'fa5s.compress', 'edge_hide': 'fa5s.arrow-left', 'always_on_top': 'fa5s.thumbtack', 'frame_always_on_top': 'fa5s.thumbtack', 'prompt_lab_always_on_top': 'fa5s.thumbtack', 'prompt_lab_window': 'fa5s.flask', 'mini_window': 'fa5s.window-minimize', 'drive_upload': 'fa5b.google-drive', 'probe': 'fa5s.stethoscope', 'open_output': 'fa5s.folder-open', 'open_logs': 'fa5s.file-alt', 'log_viewer': 'fa5s.list-alt', 'show_browsers': 'fa5s.eye', 'hide_browsers': 'fa5s.eye-slash', 'guide': 'fa5s.book', 'shortcuts': 'fa5s.keyboard', 'about': 'fa5s.info-circle'}

class MainWindow(QMainWindow, PoolPageMixin, SettingsPageMixin):
    _SETTINGS_ATTRS = frozenset({'_advanced_setting_boxes', '_basic_setting_boxes', '_gpu_probe_signals', '_setting_widgets', '_settings_grid_rows', '_settings_grids', '_settings_label_w', '_settings_theme_combo', 'advanced_settings_container', 'cuda_cmd_copy_btn', 'font_family_combo', 'font_preview_label', 'font_size_label', 'font_size_slider', 'gallery_exclude_edit', 'proxy_test_btn', 'show_advanced_settings_check', 'transcribe_align_check', 'transcribe_batch_spin', 'transcribe_compute_combo', 'transcribe_device_combo', 'transcribe_vad_combo', 'whisperx_gpu_label', 'whisperx_settings_label'})
    _proxy_result = Signal(bool, str, str)
    _probe_result = Signal(object, object)
    _points_result = Signal(object, object, object)
    _menu_feedback = Signal(str, str, bool)
    _clipboard_request = Signal(str)

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self._probe_result.connect(self._on_probe_done)
        self._points_result.connect(self._on_points_done)
        self._menu_feedback.connect(self._on_menu_feedback)
        self._clipboard_request.connect(self._copy_text)
        ctx.feedback = lambda t, m, ok: safe_emit(self._menu_feedback, t, m, ok)
        ctx.clipboard_setter = self._threadsafe_set_sensitive_clipboard
        self._proxy_result.connect(lambda ok, why, url: QMessageBox.information(self, '代理连通性', f"{url}\n{('✓ 连通' if ok else '✗ 不通')}：{why}"))
        self._init_ui(ctx)

    def __getattr__(self, name):
        if name in MainWindow._SETTINGS_ATTRS and self.__dict__.get('_settings_built') is False:
            self._ensure_settings_built()
            if name in self.__dict__:
                return self.__dict__[name]
        raise AttributeError(name)

    def _build_settings_if_current(self, index: int) -> None:
        if not self.__dict__.get('_settings_built', True) and self.tabs.widget(index) is self.__dict__.get('_settings_placeholder'):
            self._ensure_settings_built()

    def _ensure_settings_built(self) -> QWidget:
        if self.__dict__.get('_settings_built'):
            return self.settings_tab_widget
        self._settings_built = True
        _v6 = self._build_settings_tab()
        _v2 = self._settings_placeholder
        _v1 = self.tabs.indexOf(_v2)
        if _v1 >= 0:
            from PySide6.QtCore import QSignalBlocker
            _v5 = self.tabs.currentIndex() == _v1
            _v0 = self.tabs.tabIcon(_v1)
            _v3 = self.tabs.tabText(_v1)
            _v4 = self.tabs.tabToolTip(_v1)
            with QSignalBlocker(self.tabs):
                self.tabs.removeTab(_v1)
                self.tabs.insertTab(_v1, _v6, _v0, _v3)
                self.tabs.setTabToolTip(_v1, _v4)
                self._apply_tab_colors()
                if _v5:
                    self.tabs.setCurrentIndex(_v1)
            _v2.deleteLater()
        from flow_studio.ui.ui_widgets import enable_clear_buttons
        enable_clear_buttons(_v6)
        return _v6

    def _init_ui(self, ctx):
        self.setWindowTitle(WINDOW_TITLE)
        self.resize(1180, 760)
        self.setMinimumSize(MIN_WINDOW_WIDTH, MIN_WINDOW_HEIGHT)
        self.theme_id = str(ctx.config.get('general.theme', 'pastel'))
        self.font_family = str(ctx.config.get('ui.font_family', '') or '')
        self.font_size = max(8, min(20, int(ctx.config.get('ui.font_size', 10) or 10)))
        themes.apply_global_theme(self.theme_id, self.font_family, self.font_size)
        self.tabs = QTabWidget()
        self.nav_tabs = self.tabs
        self.tabs.addTab(self._build_batch_tab(), qta.icon('fa5s.images'), '批量刷图')
        self.monitor = MonitorPanel(self.ctx)
        self.tabs.addTab(self.monitor, qta.icon('fa5s.tv'), '监控大屏')
        self.tabs.addTab(self._build_download_tab(), qta.icon('fa5s.download'), '视频素材采集')
        self.tabs.addTab(self._build_pool_tab(), qta.icon('fa5s.users'), '账号池')
        self.drive_panel = DrivePanel(self.ctx)
        self.tabs.addTab(self.drive_panel, qta.icon('fa5b.google-drive'), 'Drive 上传')
        self.output_panel = OutputPanel(self.ctx)
        self.tabs.addTab(self.output_panel, qta.icon('fa5s.sliders-h'), '输出与接口')
        self._settings_built = False
        self._settings_placeholder = QWidget()
        self.settings_tab_widget = self._settings_placeholder
        self.tabs.addTab(self._settings_placeholder, qta.icon('fa5s.cog'), '系统设置')
        self.tabs.currentChanged.connect(self._build_settings_if_current)
        for _v2, _v6 in enumerate(['批量提交 Prompt 生成任务（一行一任务，长 Prompt 不拆行）', '全屏查看每个浏览器账号的运行状态', '下载 Facebook Reels 等参考视频素材', '管理多账号：冷却、积分、登录状态', '把本地目录批量增量上传到 Google Drive', '配置输出目录、命名规则、下载后命令、API 与 MCP 接口', '主题、冷却、浏览器等系统级设置']):
            self.tabs.setTabToolTip(_v2, _v6)
        _v0 = QWidget()
        _v1 = QHBoxLayout(_v0)
        _v1.setContentsMargins(0, 0, 4, 0)
        _v1.addWidget(QLabel('主题'))
        self.theme_combo = WideComboBox()
        for _v5, _v3 in themes.theme_options():
            self.theme_combo.addItem(_v3, _v5)
        self.theme_combo.setCurrentIndex(max(0, self.theme_combo.findData(self.theme_id)))
        self.theme_combo.currentIndexChanged.connect(lambda: self.apply_theme(self.theme_combo.currentData()))
        _v1.addWidget(self.theme_combo)
        self.tabs.setCornerWidget(_v0, Qt.Corner.TopRightCorner)
        self.setCentralWidget(self.tabs)
        self._build_menu_bar()
        self._build_status_bar()
        self._apply_tab_colors()
        from flow_studio.ui.ui_widgets import enable_clear_buttons
        enable_clear_buttons(self)
        self.edge_hide = EdgeHide(self, enabled=bool(ctx.config.get('general.main_edge_hide', True)))
        self._edge_hider = self.edge_hide
        set_always_on_top(self, bool(ctx.config.get('general.main_always_on_top', False)))
        self._timer = QTimer(self)
        self._timer.timeout.connect(lambda: self._refresh_dynamic(_from_timer=True))
        self._timer.start(1000)
        self._load_draft()
        self._refresh_dynamic()
        from flow_studio.ui.ui_widgets import WindowStateSaver, restore_window_geometry
        if not restore_window_geometry(self, ctx.config, 'main'):
            self.clamp_to_current_screen()
        from flow_studio.ui.ui_widgets import watch_screen_changes
        watch_screen_changes(self)
        self._window_saver = WindowStateSaver(self, ctx.config, 'main')
        _v4 = int(ctx.config.get('ui.current_tab', 0) or 0)
        if 0 <= _v4 < self.tabs.count():
            self.tabs.setCurrentIndex(_v4)
        self.tabs.currentChanged.connect(lambda i: ctx.config.set('ui.current_tab', int(i)))
        self.tabs.currentChanged.connect(lambda _i: self._refresh_dynamic(force=True))
        self.tabs.currentChanged.connect(lambda _i: self.refresh_whisperx_group(refresh=True) if self.tabs.currentWidget() is getattr(self, 'settings_tab_widget', None) else None)
        self.tabs.currentChanged.connect(lambda _i: self.download_panel.sync_from_config() if self.tabs.currentWidget() is getattr(self, 'download_panel', None) and hasattr(self.download_panel, 'sync_from_config') else None)
        self.apply_font(family=self.font_family or None, points=self.font_size)
        self._restore_column_widths()
        self._setup_interaction()
        from PySide6.QtGui import QKeySequence, QShortcut
        self._paste_shortcut = QShortcut(QKeySequence('Ctrl+V'), self)
        self._paste_shortcut.activated.connect(self._on_ctrl_v)

    def _on_ctrl_v(self) -> None:
        from PySide6.QtWidgets import QApplication, QTextEdit
        _v1 = QApplication.focusWidget()
        _v0 = self.tabs.currentWidget()
        if _v0 is getattr(self, 'download_panel', None) and (not isinstance(_v1, QLineEdit)):
            self.download_panel._paste_urls()
            return
        if isinstance(_v1, (QLineEdit, QPlainTextEdit, QTextEdit)):
            _v1.paste()
            return
        if self.tabs.currentIndex() == 0:
            self.prompt_table.paste_from_clipboard()

    def _setup_interaction(self) -> None:
        from flow_studio.ui.ui_interaction import Notifier, RecentItems, install_ime_guard
        install_ime_guard()
        self.recent_dirs = RecentItems(self.ctx.config, 'ui.recent_dirs')
        self.tray = None
        try:
            from PySide6.QtWidgets import QSystemTrayIcon
            if QSystemTrayIcon.isSystemTrayAvailable():
                from flow_studio.common.app_meta import app_icon
                self.tray = QSystemTrayIcon(app_icon(), self)
                self.tray.setToolTip(APP_NAME)
                from PySide6.QtWidgets import QMenu
                _v0 = QMenu(self)
                _v0.addAction(qta.icon('fa5s.window-maximize'), '显示主窗口', self._show_from_tray)
                _v0.addAction(qta.icon('fa5s.compress'), '显示迷你窗口', self._show_mini)
                _v0.addAction(qta.icon('fa5s.pause'), '暂停/继续队列', self._toggle_pause_queue)
                _v0.addAction(qta.icon('fa5s.eye'), '显示全部浏览器', lambda: self.ctx.set_browsers_visible(True))
                _v0.addAction(qta.icon('fa5s.eye-slash'), '隐藏全部浏览器', lambda: self.ctx.set_browsers_visible(False))
                _v2 = _v0.addMenu(qta.icon('fa5s.palette'), '切换主题')
                for _v3, _v1 in themes.theme_options():
                    _v2.addAction(_v1, lambda _=False, t=_v3: self.apply_theme(t))
                _v0.addSeparator()
                _v0.addAction(qta.icon('fa5s.sign-out-alt'), '退出', self._quit_app)
                self.tray.setContextMenu(_v0)
                self.tray_menu = _v0
                self.tray.activated.connect(self._tray_activated)
                self.tray.show()
        except Exception:
            self.tray = None
        self.notifier = Notifier(self.ctx.config, tray=self.tray, status_cb=lambda msg: self.statusBar().showMessage(msg, 6000), parent=self)
        self._alerted_accounts: set[str] = set()
        self._eye_rest_timer = QTimer(self)
        self._eye_rest_timer.timeout.connect(self._eye_rest_remind)
        self._restart_eye_rest_timer()
        if bool(self.ctx.config.get('ui.reduce_motion', False)):
            self.edge_hide.set_reduce_motion(True)
        self._refresh_recent_menu()
        _v4 = bool(self.ctx.config.get('ui.clean_exit', True))
        self.ctx.config.set('ui.clean_exit', False)
        if not _v4 and self.prompt_table.rows:
            self.statusBar().showMessage(f'检测到上次未正常退出，已自动恢复 {len(self.prompt_table.rows)} 行草稿', 10000)

    def _restart_eye_rest_timer(self) -> None:
        _v0 = int(self.ctx.config.get('ui.eye_rest_minutes', 0) or 0)
        if _v0 > 0:
            self._eye_rest_timer.start(_v0 * 60 * 1000)
        else:
            self._eye_rest_timer.stop()

    def _eye_rest_remind(self) -> None:
        self.notifier.notify('护眼提醒', '已连续使用一段时间，看看远处休息一下眼睛')

    def _tray_activated(self, reason) -> None:
        from PySide6.QtWidgets import QSystemTrayIcon
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            _v0 = getattr(self, '_edge_hider', None) or getattr(self, 'edge_hide', None)
            if _v0 is not None and (_v0.is_strip() or _v0._anim_to_strip):
                self._show_from_tray()
            elif self.isVisible() and (not self.isMinimized()):
                self._enter_tray_background()
            else:
                self._show_from_tray()

    def _update_tray_state(self, running: int, failed: int, captcha=()) -> None:
        if getattr(self, 'tray', None) is None:
            return
        _v0 = bool(failed or captcha)
        _v1 = '#c62828' if _v0 else '#2e9e5b' if running else '#9e9e9e'
        _v2 = f"验证码暂停 {','.join(captcha)}" if captcha else '异常' if failed else '运行中' if running else '空闲'
        self.tray.setIcon(qta.icon('fa5s.layer-group', color=_v1))
        self.tray.setToolTip(f'{APP_NAME} · {_v2}')

    def _record_terminal_baseline(self) -> tuple[int, int]:
        from flow_studio.core.status_snapshot import global_metrics
        _v1 = global_metrics(self.ctx.ledger.all(), self.ctx.pool.list())
        _v0 = (int(_v1['done']), int(_v1['failed']))
        self._terminal_baseline = _v0
        self._last_terminal_count = _v0[0] + _v0[1]
        return _v0

    def _pause_panel_timers(self) -> None:
        for _v1, _v0 in self._panel_timers():
            _v1.stop()

    def _resume_active_timers(self) -> None:
        _v2 = getattr(self, '_timer', None)
        if _v2 is not None and (not _v2.isActive()):
            _v2.start(1000)
        for _v1, _v0 in self._panel_timers():
            if not _v1.isActive():
                _v1.start(_v0)
        if hasattr(self, '_eye_rest_timer'):
            self._restart_eye_rest_timer()

    def _enter_tray_background(self) -> None:
        self._record_terminal_baseline()
        self._pause_panel_timers()
        self.hide()

    def present_main_window(self) -> None:
        _v0 = getattr(self, '_edge_hider', None) or getattr(self, 'edge_hide', None) or getattr(self, '_edge_hide', None)
        if _v0 is not None:
            _v0.restore_from_hidden()
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self._resume_active_timers()

    def _show_from_tray(self) -> None:
        self.present_main_window()

    def _toggle_pause_queue(self) -> None:
        if self.ctx.engine.paused:
            self.ctx.engine.resume()
        else:
            self.ctx.engine.pause()

    def should_show_startup_wizard(self) -> bool:
        return not bool(self.ctx.config.get('ui.hide_welcome_disclaimer', False))

    def begin_startup(self, force_wizard: bool=False) -> str:
        from PySide6.QtWidgets import QApplication as _QA
        if self.should_show_startup_wizard() and (force_wizard or _QA.platformName() != 'offscreen'):
            self._show_first_run(on_done=self._show_main_after_wizard)
            return 'wizard'
        self._show_main_after_wizard()
        return 'main'

    def _show_main_after_wizard(self) -> None:
        self._startup_declined = False
        self.show()
        self.raise_()
        self.activateWindow()
        _v0 = getattr(self.ctx, 'mini_window', None)
        if _v0 is not None and bool(self.ctx.config.get('ui.mini_resident', False)):
            _v0.show()
        if not bool(self.ctx.config.get('ui.tip_batch_seen', False)):
            self.statusBar().showMessage('小提示：Ctrl+Return 提交全部，Ctrl+Z 撤销删除，F1 查看本页帮助', 8000)
            self.ctx.config.set('ui.tip_batch_seen', True)
        QTimer.singleShot(900, self, self._check_first_run_dependencies)

    def _check_first_run_dependencies(self) -> None:
        from PySide6.QtWidgets import QApplication as _QA
        if _QA.platformName() == 'offscreen':
            return
        if bool(self.ctx.config.get('ui.skip_dep_wizard_prompt', False)):
            return
        try:
            from flow_studio.ui.ui_dependency_installer import build_installer_for_ctx
            _v5 = build_installer_for_ctx(self.ctx).missing_required()
        except Exception:
            return
        if not _v5:
            return
        _v6 = '、'.join((st.spec.name for st in _v5))
        _v0 = QMessageBox(self)
        _v0.setWindowTitle('首次装机一键配置')
        _v0.setIcon(QMessageBox.Icon.Information)
        _v0.setText(f'检测到 {len(_v5)} 项必备运行组件尚未就绪：\n{_v6}\n\n是否立即一键联网下载、安全校验并自动放入对应目录？\n（后续也可随时在「帮助 → 一键安装与更新依赖」中打开）')
        _v3 = _v0.addButton('⚡ 立即一键配置', QMessageBox.ButtonRole.AcceptRole)
        _v1 = _v0.addButton('稍后再说', QMessageBox.ButtonRole.RejectRole)
        _v2 = _v0.addButton('不再自动提醒', QMessageBox.ButtonRole.DestructiveRole)
        _v0.setDefaultButton(_v3)
        _v0.exec()
        _v4 = _v0.clickedButton()
        if _v4 == _v2:
            self.ctx.config.set('ui.skip_dep_wizard_prompt', True)
        elif _v4 == _v3:
            self.open_dependency_installer(auto_mode_hint=True)
        _ = _v1

    def open_dependency_installer(self, *, auto_mode_hint: bool=False) -> None:
        from flow_studio.ui.ui_dependency_installer import DependencyInstallerDialog
        _v0 = DependencyInstallerDialog(self.ctx, self, auto_mode_hint=auto_mode_hint)
        _v0.exec()

    def _show_first_run(self, on_done=None) -> None:
        from PySide6.QtWidgets import QApplication as _QA
        from flow_studio.ui.ui_interaction import FirstRunWizard, sample_rows
        wizard = FirstRunWizard(self.ctx, None)
        self._first_run_wizard = wizard
        self._startup_declined = False

        def _done(result):
            if result == wizard.DialogCode.Accepted:
                _v0 = wizard.choices()
                self.ctx.config.set('ui.disclaimer_accepted', True)
                if _v0.get('dont_show_again'):
                    self.ctx.config.set('ui.hide_welcome_disclaimer', True)
                    self.ctx.config.set('ui.first_run_done', True)
                else:
                    self.ctx.config.set('ui.hide_welcome_disclaimer', False)
                self.apply_theme(_v0['theme'])
                if _v0['load_sample'] and (not self.prompt_table.rows):
                    self.prompt_table.add_rows(sample_rows())
                if _v0['go_pool']:
                    self.tabs.setCurrentIndex(3)
                if on_done is not None:
                    on_done()
                return
            self._startup_declined = True
            self._stop_window_timers()
            _v1 = getattr(self.ctx, 'mini_window', None)
            if _v1 is not None:
                _v1.hide()
                _v1.close()
            self.hide()
            if _QA.platformName() != 'offscreen':
                _QA.quit()
        wizard.finished.connect(_done)
        wizard.show()
        wizard.raise_()
        wizard.activateWindow()

    def _running_task_count(self) -> int:
        return sum((1 for t in self.ctx.ledger.all() if t.state in ('RUNNING', 'DOWNLOADED', 'SPLIT', 'QC_PENDING')))

    def closeEvent(self, event) -> None:
        from PySide6.QtWidgets import QApplication
        _v5 = self._running_task_count()
        if QApplication.platformName() == 'offscreen':
            self._stop_window_timers()
            if not _v5:
                self.ctx.config.set('ui.clean_exit', True)
            event.accept()
            return
        if bool(self.ctx.config.get('ui.minimize_to_tray', False)) and self.tray is not None:
            event.ignore()
            self._enter_tray_background()
            self.notifier.notify('已最小化到托盘', f'{_v5} 个任务继续在后台运行，双击托盘图标恢复' if _v5 else '程序在托盘后台运行，双击托盘图标恢复')
            return
        if _v5:
            _v1 = QMessageBox(self)
            _v1.setIcon(QMessageBox.Icon.Warning)
            _v1.setWindowTitle('任务运行中')
            _v1.setText(f'还有 {_v5} 个任务在运行/排队。关闭窗口后任务在后台继续（迷你窗/托盘可恢复），退出程序则中断任务。')
            _v0 = _v1.addButton('后台继续', QMessageBox.ButtonRole.AcceptRole)
            _v4 = _v1.addButton('退出程序', QMessageBox.ButtonRole.DestructiveRole)
            _v2 = _v1.addButton('取消', QMessageBox.ButtonRole.RejectRole)
            _v1.setDefaultButton(_v0)
            _v1.setEscapeButton(_v2)
            _v1.exec()
            _v3 = _v1.clickedButton()
            if _v3 is _v2:
                event.ignore()
                return
            if _v3 is _v4:
                self._stop_window_timers()
                self._quit_app(force=True)
                event.accept()
                return
            self._background_continue(_v5)
            event.ignore()
            return
        self._stop_window_timers()
        self._quit_app(force=True)
        event.accept()

    def _panel_timers(self):
        _v4 = []
        _v0 = self.__dict__.get('monitor')
        if _v0 is not None:
            _v4.append((getattr(_v0, '_breath_timer', None), 600))
        _v5 = self.__dict__.get('totp_panel')
        if _v5 is not None:
            _v4.append((getattr(_v5, '_timer', None), 500))
        _v2 = self.__dict__.get('prompt_table')
        if _v2 is not None:
            _v4.append((getattr(_v2, '_cooldown_timer', None), 1000))
        return [(_v3, _v1) for _v3, _v1 in _v4 if _v3 is not None]

    def _background_continue(self, running: int=0) -> None:
        _v0 = getattr(self, '_timer', None)
        if _v0 is not None and (not _v0.isActive()):
            _v0.start(1000)
        if hasattr(self, '_eye_rest_timer'):
            self._restart_eye_rest_timer()
        self._enter_tray_background()
        if getattr(self, 'tray', None) is None:
            self._show_mini()
        if hasattr(self, 'notifier'):
            self.notifier.notify('已在后台继续', f'{running} 个任务继续运行，托盘/迷你窗可恢复主窗口' if running else '程序在后台运行，托盘/迷你窗可恢复主窗口')

    def _stop_window_timers(self) -> None:
        for _v1 in ('_timer', '_eye_rest_timer'):
            _v2 = getattr(self, _v1, None)
            if _v2 is not None:
                _v2.stop()
        for _v2, _v0 in self._panel_timers():
            _v2.stop()
    TAB_COLORS = ['#ec407a', '#1e88e5', '#fb8c00', '#43a047', '#00897b', '#8e24aa', '#757575']
    TAB_ICONS = ['fa5s.images', 'fa5s.tv', 'fa5s.download', 'fa5s.users', 'fa5b.google-drive', 'fa5s.sliders-h', 'fa5s.cog']

    def _apply_tab_colors(self) -> None:
        _v2 = themes.palette(self.theme_id)['dark']
        for _v3 in range(min(self.tabs.count(), len(self.TAB_COLORS))):
            _v1 = self.TAB_COLORS[_v3]
            if _v2:
                _v0 = QColor(_v1).lighter(140)
                _v1 = _v0.name()
            self.tabs.setTabIcon(_v3, qta.icon(self.TAB_ICONS[_v3], color=_v1))
            self.tabs.tabBar().setTabTextColor(_v3, QColor(_v1))

    def apply_font_size(self, points: int) -> None:
        self.apply_font(family=None, points=points)

    def apply_font(self, family: str | None=None, points: int | None=None) -> None:
        from PySide6.QtGui import QFont
        from PySide6.QtWidgets import QApplication
        if points is not None:
            self.font_size = max(8, min(20, int(points)))
            self.ctx.config.set('ui.font_size', self.font_size)
        if family is not None:
            from flow_studio.ui.ui_settings_page import DEFAULT_FONT_LABEL
            _v1 = '' if family in ('', DEFAULT_FONT_LABEL) else str(family)
            self.font_family = _v1
            self.ctx.config.set('ui.font_family', _v1)
            _v3 = self.__dict__.get('font_family_combo')
            if _v3 is not None:
                _v3.blockSignals(True)
                try:
                    if not _v1:
                        _v3.setCurrentIndex(0)
                    else:
                        _v4 = _v3.findText(_v1)
                        if _v4 >= 0:
                            _v3.setCurrentIndex(_v4)
                        else:
                            _v3.setCurrentText(_v1)
                finally:
                    _v3.blockSignals(False)
        _v0 = QApplication.instance()
        themes.apply_global_theme(getattr(self, 'theme_id', 'pastel'), getattr(self, 'font_family', ''), getattr(self, 'font_size', 10))
        _v7 = getattr(self, 'font_size', 10)
        _v2 = [getattr(getattr(self, 'prompt_table', None), 'column_manager', None)]
        _v11 = self.__dict__.get('pool_workspace')
        if _v11 is not None:
            _v2.extend(_v11.col_managers.values())
        else:
            _v2.append(getattr(self, 'pool_column_manager', None))
        for _v5 in _v2:
            if _v5 is not None:
                _v5.set_font_size(_v7)
        _v9 = getattr(self, 'prompt_table', None)
        if _v9 is not None and hasattr(_v9, 'set_font_points'):
            _v9.set_font_points(_v7)
        if hasattr(self, 'pool_table') and hasattr(self, '_apply_pool_zoom'):
            self._apply_pool_zoom()
        _v6 = getattr(self.ctx, 'mini_window', None)
        if _v6 is not None and hasattr(_v6, 'apply_font'):
            _v6.apply_font(getattr(self, 'font_family', ''), getattr(self, 'font_size', 10))
        if hasattr(self, 'status_theme_label'):
            self._refresh_status_bar()
        _v8 = self.__dict__.get('font_preview_label')
        if _v8 is not None:
            _v8.setFont(_v0.font() if _v0 else QFont())
        _v10 = self.__dict__.get('font_size_slider')
        if _v10 is not None and _v10.value() != getattr(self, 'font_size', 10):
            _v10.blockSignals(True)
            _v10.setValue(self.font_size)
            _v10.blockSignals(False)
            _v10.value_label.setText(f'{self.font_size}pt')

    def _restore_column_widths(self) -> None:
        _v4 = self.prompt_table.table
        _v2 = self.ctx.config.get('ui.prompt_hidden_columns', [])
        if isinstance(_v2, list):
            _v1 = []
            for _v3 in _v2:
                try:
                    _v0 = int(_v3)
                except (TypeError, ValueError):
                    continue
                if 0 <= _v0 < _v4.columnCount() and _v0 not in _v1:
                    _v1.append(_v0)
            if len(_v1) >= _v4.columnCount() and _v1:
                _v1 = _v1[1:]
            for _v0 in _v1:
                _v4.setColumnHidden(_v0, True)

    def clamp_to_current_screen(self) -> None:
        if QGuiApplication.primaryScreen() is None:
            return
        from flow_studio.ui.edge_hide import clamp_to_screen
        _v0 = self.geometry()
        _v1 = clamp_to_screen(_v0)
        if _v1 != _v0:
            self.setGeometry(_v1)
    clamp_to_primary_screen = clamp_to_current_screen

    def showEvent(self, event) -> None:
        super().showEvent(event)
        _v0 = getattr(self, 'edge_hide', None)
        _v1 = bool(_v0 is not None and _v0.is_expanding())
        if not self.isMaximized() and (not self.isMinimized()) and (not _v1) and (not getattr(self, '_edge_strip_active', False)):
            self.clamp_to_current_screen()
        if hasattr(self, 'pool_table'):
            self._refresh_dynamic(force=True)
        _v4 = getattr(self, '_timer', None)
        if _v4 is not None and (not _v4.isActive()):
            _v4.start(1000)
        for _v3, _v2 in self._panel_timers():
            if not _v3.isActive():
                _v3.start(_v2)
        if hasattr(self, '_eye_rest_timer'):
            self._restart_eye_rest_timer()

    def _menu_add(self, menu, key, text, slot, tip, shortcut=None, checkable=False):
        from PySide6.QtGui import QAction, QKeySequence
        _v0 = QAction(text, self, checkable=checkable)
        if key in _MENU_ICONS:
            _v0.setIcon(qta.icon(_MENU_ICONS[key]))
        _v0.setToolTip(tip)
        if shortcut:
            _v0.setShortcut(QKeySequence(shortcut))
        if checkable:
            _v0.triggered.connect(lambda checked=False, _slot=slot: _slot(checked))
        else:
            _v0.triggered.connect(lambda _checked=False, _slot=slot: _slot())
        menu.addAction(_v0)
        self.menu_actions[key] = _v0
        return _v0

    def _build_menu_bar(self) -> None:
        _v0 = self.menuBar()
        self.menu_actions: dict = {}
        self._build_file_menu(_v0)
        self._build_task_menu(_v0)
        self._build_view_menu(_v0)
        self._build_tools_menu(_v0)
        self._build_help_menu(_v0)

    def _build_file_menu(self, bar) -> None:
        _v0 = bar.addMenu('文件(&F)')
        self._menu_add(_v0, 'import_paste', '粘贴导入 Prompt', lambda: (self.tabs.setCurrentIndex(0), self.prompt_table.paste_from_clipboard()), '从剪贴板粘贴 Excel/Sheets 表格导入任务行')
        self._menu_add(_v0, 'export_backup', '加密备份导出…', self._export_backup, '把账号凭据与配置加密导出（等于全账号钥匙，妥善保管）')
        self._menu_add(_v0, 'import_backup', '备份导入…', self._import_backup, '导入之前导出的加密备份包')
        _v0.addSeparator()
        self._menu_add(_v0, 'load_sample', '载入示例数据', self._load_sample, '载入 3 行示例任务（批次「示例」，可一键清除）')
        self._menu_add(_v0, 'clear_sample', '清除示例数据', self._clear_sample, '删除全部示例行（Ctrl+Z 可撤销）')
        self._menu_add(_v0, 'export_view', '复制当前视图（TSV）', lambda: self.prompt_table.copy_view_to_clipboard(), '把当前筛选的任务行复制为 TSV，可粘回 Excel')
        self._menu_add(_v0, 'export_config', '导出配置…', self._export_config, '把 config.toml 导出备份')
        self._menu_add(_v0, 'import_config', '导入配置…', self._import_config, '导入 config.toml（覆盖当前配置，需确认）')
        self.recent_menu = _v0.addMenu('最近输出目录')
        _v0.addSeparator()
        self._menu_add(_v0, 'quit', '退出', self._quit_app, '退出程序（运行中任务会中断）', 'Ctrl+Q')

    def _build_task_menu(self, bar) -> None:
        _v0 = bar.addMenu('任务(&T)')
        self._menu_add(_v0, 'submit_all', '提交全部草稿', lambda: self.prompt_table.submit_rows(None), '把表格里全部草稿行提交到任务队列', 'Ctrl+Return')
        self._menu_add(_v0, 'submit_selected', '提交选中行', lambda: self.prompt_table.submit_rows(self.prompt_table.selected_rows()), '只提交表格中选中的行')
        self._menu_add(_v0, 'pause', '暂停队列', self.ctx.engine.pause, '暂停调度新任务（正在跑的任务不受影响）')
        self._menu_add(_v0, 'resume', '继续队列', self.ctx.engine.resume, '恢复调度队列中的任务')
        self._menu_add(_v0, 'search', '搜索当前页', self._focus_search, '聚焦当前页的搜索框', 'Ctrl+F')
        self._menu_add(_v0, 'save_draft', '保存草稿', self._save_draft_now, '立即保存 Prompt 表格草稿', 'Ctrl+S')
        self._menu_add(_v0, 'undo', '撤销', lambda: self.prompt_table.undo(), '撤销删除/清空/批量修改', 'Ctrl+Z')
        self._menu_add(_v0, 'redo', '重做', lambda: self.prompt_table.redo(), '重做已撤销操作', 'Ctrl+Shift+Z')
        self._menu_add(_v0, 'preflight', '提交前预检报告', self._show_preflight, '查看各账号可用性、积分与登录预警')
        _v0.addSeparator()
        self._menu_add(_v0, 'clear_drafts', '清空草稿行', self._clear_drafts, '删除表格里全部未提交草稿行（Ctrl+Z 可撤销）')

    def _build_view_menu(self, bar) -> None:
        _v8 = bar.addMenu('视图(&V)')
        _v5 = ['批量刷图', '监控大屏', '视频素材采集', '账号池', 'Drive 上传', '输出与接口', '系统设置']
        for _v3, _v4 in enumerate(_v5):
            self._menu_add(_v8, f'tab_{_v3}', _v4, lambda _=False, idx=_v3: self.tabs.setCurrentIndex(idx), f'切换到「{_v4}」页', f'Ctrl+{_v3 + 1}')
        _v8.addSeparator()
        _v6 = _v8.addMenu('主题')
        for _v7, _v4 in themes.theme_options():
            self._menu_add(_v6, f'theme_{_v7}', _v4, lambda _=False, t=_v7: self.apply_theme(t), f'切换界面主题为{_v4}')
        _v2 = _v8.addMenu('大屏密度')
        for _v1, _v4 in [('compact', '紧凑'), ('standard', '标准'), ('detail', '详细')]:
            self._menu_add(_v2, f'density_{_v1}', _v4, lambda _=False, d=_v1: self.monitor.set_density(d), f'监控大屏卡片{_v4}密度')
        self._menu_add(_v8, 'font_bigger', '字体放大', lambda: self.apply_font_size(self.font_size + 1), '全局 UI 字号 +1', 'Ctrl++')
        self._menu_add(_v8, 'font_smaller', '字体缩小', lambda: self.apply_font_size(self.font_size - 1), '全局 UI 字号 -1', 'Ctrl+-')
        self._menu_add(_v8, 'zoom_reset', '缩放复位', lambda: (self.monitor.set_zoom(1.0), self.prompt_table.set_zoom(1.0)), '大屏与表格 Ctrl+滚轮缩放恢复 100%', 'Ctrl+0')
        _v8.addSeparator()
        self._edge_action = self._menu_add(_v8, 'edge_hide', '主窗口贴边隐藏', self._toggle_edge_hide, '拖到屏幕边缘自动缩成窄条，悬停展开', checkable=True)
        self._edge_action.setChecked(self.edge_hide.enabled if hasattr(self, 'edge_hide') else True)
        self._top_action = self._menu_add(_v8, 'always_on_top', '主窗口置顶', self._toggle_top, '主窗口始终显示在其他窗口前面', checkable=True)
        self._top_action.setChecked(bool(self.ctx.config.get('general.main_always_on_top', False)))
        self._frame_top_action = self._menu_add(_v8, 'frame_always_on_top', '抽帧窗口置顶', self._toggle_frame_top, '视频抽帧窗口始终显示在其他窗口前面（抽帧窗顶栏图钉按钮同开关）', checkable=True)
        _v0 = self.ctx.config.get('general.frame_always_on_top', None)
        if _v0 is None:
            _v0 = self.ctx.config.get('general.mini_always_on_top', False)
        self._frame_top_action.setChecked(bool(_v0))
        self._upscaler_top_action = self._menu_add(_v8, 'upscaler_always_on_top', '超分窗口置顶', self._toggle_upscaler_top, '本地无损 2K 放大窗口始终显示在其他窗口前面（超分窗顶栏图钉按钮同开关）', checkable=True)
        self._upscaler_top_action.setChecked(bool(self.ctx.config.get('general.upscaler_always_on_top', False)))
        self._color_studio_top_action = self._menu_add(_v8, 'color_studio_always_on_top', '调色工作台置顶', self._toggle_color_studio_top, '专业批量调色工作台始终显示在其他窗口前面（调色台顶栏图钉按钮同开关）', checkable=True)
        self._color_studio_top_action.setChecked(bool(self.ctx.config.get('general.color_studio_always_on_top', False)))
        self._image_qa_top_action = self._menu_add(_v8, 'image_qa_always_on_top', '图像质检台置顶', self._toggle_image_qa_top, '全维度离线图像质检打分窗口始终显示在其他窗口前面（质检窗顶栏图钉按钮同开关）', checkable=True)
        self._image_qa_top_action.setChecked(bool(self.ctx.config.get('general.image_qa_always_on_top', False)))
        self._prompt_lab_top_action = self._menu_add(_v8, 'prompt_lab_always_on_top', 'Prompt 实验室置顶', self._toggle_prompt_lab_top, 'Prompt 实验室与爆款共性提炼工作台始终显示在其他窗口前面（实验室顶栏置顶按钮同开关）', checkable=True)
        self._prompt_lab_top_action.setChecked(bool(self.ctx.config.get('general.prompt_lab_always_on_top', False)))
        self._viral_pipe_top_action = self._menu_add(_v8, 'viral_pipeline_always_on_top', '爆款闭环工作台置顶', self._toggle_viral_pipeline_top, 'FB 爆款全链路闭环流水线工作台始终显示在其他窗口前面', checkable=True)
        self._viral_pipe_top_action.setChecked(bool(self.ctx.config.get('general.viral_pipeline_always_on_top', False)))
        self._menu_add(_v8, 'mini_window', '显示迷你窗口', self._show_mini, '打开迷你状态窗口（队列进度与快捷操作）')

    def _build_tools_menu(self, bar) -> None:
        _v0 = bar.addMenu('工具(&O)')
        self._menu_add(_v0, 'viral_pipeline_window', 'FB 爆款全链路闭环流水线（采集→生词→刷图→超分→质检→Drive）…', lambda: self.open_viral_pipeline_window(), '端到端阶段批处理闭环工作台：输入参考链接/视频自动提取爆款基因、三级预过滤人物帧、生词组图生词拆行、刷图组并发、2K锁色超分、质检调色自愈/熔断及灯箱放行上传 Drive')
        _v0.addSeparator()
        self._menu_add(_v0, 'transcribe_window', 'WhisperX 转录（本地文件）…', lambda: self.open_transcribe_window(), '独立转录窗口：拖拽本地音视频、批量队列、模型管理')
        self._menu_add(_v0, 'frame_extract_window', '视频抽帧（关键帧/分镜）…', lambda: self.open_frame_extract_window(), '独立抽帧窗口：拖拽本地视频、间隔/fps/总帧数/场景检测、缩略图网格与分镜拼图')
        self._menu_add(_v0, 'local_upscaler_window', '本地无损 2K 放大（色彩锁死）…', lambda: self.open_local_upscaler_window(), '独立离线超分窗口：spandrel 安全权重放大至精确 1536×2752 + LAB 频率分离原图色彩物理锁死，0% 拉伸零色差')
        self._menu_add(_v0, 'color_studio_window', '专业批量调色工作台（AI 校色）…', lambda: self.open_color_studio_window(), '独立 32 位浮点非破坏性调色台：AI 自动白平衡、自动影调、多图亮度拉平、HSL 七色域、分离色调、3D LUT 与 .grade.json 批量配方同步', 'Ctrl+Shift+G')
        self._menu_add(_v0, 'image_qa_window', '全维度图像质检打分（一致性/肤质/比例）…', lambda: self.open_image_qa_window(), '纯本地离线全维度单图与整组一致性自动化质检打分：人物身份连贯性、CIEDE2000 跳色检测、头身比解剖比例与皮肤毛孔真实度检测（支持单选/多选）')
        self._menu_add(_v0, 'face_sorter_window', '智能人脸与语义分拣（人物/服饰自动归档）…', lambda: self.open_face_sorter_window(), '纯本地双引擎分拣器：YuNet+SFace 人脸增量聚类 + SigLIP/OpenCV 上半身服饰与角色语义命名（人物_001_蓝衣女 / 蓝衣女/人物_001）、同步迁移 .grade.json 并支持一键撤销回滚')
        self._menu_add(_v0, 'picture_splitter_window', '智能图片切分（九宫格/自定义行列）…', lambda: self.open_picture_splitter_window(), '独立多信号自适应切图工具：自动识别黑/白/彩色分割线并剔除残边，支持 2×2/3×3/自定义行列与红蓝分割线预览，切完可一键送入 2K 放大或调色工作台')
        self._menu_add(_v0, 'prompt_lab_window', 'Prompt 实验室（长文体检/Diff/爆款共性）…', lambda: self.open_prompt_lab_window(), '独立 Prompt 实验室：128K+ 长上下文注意力稀释与矛盾词体检、多版本字符级/词组级高亮 Diff 对比、多组优质 Prompt 爆款共性母版提炼', 'Ctrl+Shift+P')
        self._menu_add(_v0, 'gallery_window', '产出图库（全部产出图片）…', lambda: self.open_gallery_window(), '递归显示全局输出目录全部图片，按日期分类、缩放查看、当日/当月统计核对任务量')
        self._menu_add(_v0, 'gallery_stats_window', '产出统计（每目录合格数）…', lambda: self.open_gallery_stats_window(), '每目录当前合格数/递归总数/占比，今日/本月绩效合计')
        self._menu_add(_v0, 'drive_upload', 'Drive 批量上传…', lambda: self.tabs.setCurrentWidget(self.drive_panel), '打开 Drive 上传页批量增量上传')
        self._menu_add(_v0, 'probe', '诊断探针（选中账号）', self._probe, '只读定位全部元素并报告命中/兜底/缺失，不点击不提交；报告可复制/保存')
        self._menu_add(_v0, 'open_output', '打开输出目录', lambda: self._open_dir(self.ctx.engine.output_root()), '在文件管理器打开今天的输出目录（不存在自动创建）')
        self._menu_add(_v0, 'log_viewer', '查看日志（全局运行日志）…', lambda: self.open_log_viewer_window(), '实时尾随全局运行日志：级别筛选、关键词搜索高亮、暂停/继续、复制/导出、崩溃日志入口')
        self._menu_add(_v0, 'open_logs', '打开日志目录', lambda: self._open_dir(self.ctx.dirs.log_dir), '在文件管理器打开运行日志目录')
        self._menu_add(_v0, 'show_browsers', '显示全部浏览器', lambda: self.ctx.set_browsers_visible(True), '把全部账号浏览器窗口显示出来')
        self._menu_add(_v0, 'hide_browsers', '隐藏全部浏览器', lambda: self.ctx.set_browsers_visible(False), '把全部账号浏览器移出屏幕（保持运行不节流）')

    def _build_help_menu(self, bar) -> None:
        _v0 = bar.addMenu('帮助(&H)')
        self._menu_add(_v0, 'dependency_installer', '🚀 一键安装与更新依赖（二进制 & 模型）…', lambda: self.open_dependency_installer(auto_mode_hint=False), '自动下载、安全校验并更新 yt-dlp / deno / ffmpeg 及核心视觉模型')
        _v0.addSeparator()
        self._menu_add(_v0, 'guide', '使用文档（本页章节）', self._show_guide, '打开 HTML 使用文档并直达当前页对应章节', 'F1')
        self._menu_add(_v0, 'shortcuts', '快捷键一览', self._show_shortcuts, '全部键盘快捷键清单')
        self._menu_add(_v0, 'about', '关于', self._show_about, '版本与平台信息')

    def open_transcribe_window(self, files=None):
        from flow_studio.ui.ui_transcribe import TranscribeWindow
        _v0 = getattr(self, '_transcribe_window', None)
        if _v0 is None:
            _v0 = TranscribeWindow(self.ctx, parent=None, on_install=self.download_panel.install_whisperx_ui)
            self._transcribe_window = _v0
        if files:
            _v0.add_files(files)
        _v0.show()
        _v0.raise_()
        _v0.activateWindow()
        return _v0

    def open_frame_extract_window(self, files=None):
        from flow_studio.common.app_meta import is_preview_stub, show_native_core_required_dialog
        if is_preview_stub(getattr(self.ctx, 'engine', None)):
            show_native_core_required_dialog(self, '视频抽帧（关键帧 / 分镜）')
            return None
        from flow_studio.ui.ui_frame_extract import FrameExtractWindow
        _v0 = getattr(self, '_frame_extract_window', None)
        if _v0 is None:
            _v0 = FrameExtractWindow(self.ctx, parent=None)
            self._frame_extract_window = _v0
            _v0.always_on_top_changed.connect(self._sync_frame_top_ui)
        self._frame_top_action.setChecked(_v0.always_on_top)
        if files:
            _v0.add_files(files)
        _v0.show()
        _v0.raise_()
        _v0.activateWindow()
        return _v0

    def open_local_upscaler_window(self, files=None):
        from flow_studio.common.app_meta import is_preview_stub, show_native_core_required_dialog
        if is_preview_stub(getattr(self.ctx, 'engine', None)):
            show_native_core_required_dialog(self, '本地无损 2K 放大（色彩锁死）')
            return None
        from flow_studio.ui.ui_local_upscaler import LocalUpscalerWindow
        _v0 = getattr(self, '_local_upscaler_window', None)
        if _v0 is None:
            _v0 = LocalUpscalerWindow(self.ctx, parent=None, on_gallery_refresh=self._refresh_gallery_if_open, on_set_reference=self.gallery_set_reference, on_send_color_studio=self.open_color_studio_window)
            self._local_upscaler_window = _v0
            _v0.always_on_top_changed.connect(self._sync_upscaler_top_ui)
        self._upscaler_top_action.setChecked(_v0.always_on_top)
        if files:
            _v0.add_files(files)
        _v0.show()
        _v0.raise_()
        _v0.activateWindow()
        return _v0

    def open_color_studio_window(self, files=None):
        from flow_studio.common.app_meta import is_preview_stub, show_native_core_required_dialog
        if is_preview_stub(getattr(self.ctx, 'engine', None)):
            show_native_core_required_dialog(self, '专业批量调色工作台（AI 校色）')
            return None
        from flow_studio.ui.color_studio_dialog import ColorStudioWindow
        _v0 = getattr(self, '_color_studio_window', None)
        if _v0 is None:
            _v0 = ColorStudioWindow(self.ctx, parent=None, on_gallery_refresh=self._refresh_gallery_if_open, on_open_gallery=self._open_gallery_and_refresh, on_send_upscale=self.open_local_upscaler_window, on_open_qa_window=self.open_image_qa_window, on_upload_drive=self.gallery_upload_to_drive)
            self._color_studio_window = _v0
            _v0.always_on_top_changed.connect(self._sync_color_studio_top_ui)
        self._color_studio_top_action.setChecked(_v0.always_on_top)
        if files:
            _v0.add_files(files)
        _v0.show()
        _v0.raise_()
        _v0.activateWindow()
        return _v0

    def _open_gallery_and_refresh(self):
        from flow_studio.ui.ui_gallery import GalleryWindow
        _v0 = getattr(self, '_gallery_window', None)
        if _v0 is None:
            return self.open_gallery_window()
        if isinstance(_v0, GalleryWindow):
            _v0.show()
            _v0.raise_()
            _v0.activateWindow()
            if not _v0._scanned and (not _v0._scanning):
                _v0.refresh()
        return _v0

    def open_image_qa_window(self, files=None):
        from flow_studio.common.app_meta import is_preview_stub, show_native_core_required_dialog
        if is_preview_stub(getattr(self.ctx, 'engine', None)):
            show_native_core_required_dialog(self, '全维度图像质检打分')
            return None
        from flow_studio.ui.ui_image_qa import ImageQaWindow
        _v0 = getattr(self, '_image_qa_window', None)
        if _v0 is None:
            _v0 = ImageQaWindow(self.ctx, parent=None, on_send_color_studio=self.open_color_studio_window, on_send_upscale=self.open_local_upscaler_window)
            self._image_qa_window = _v0
            _v0.always_on_top_changed.connect(self._sync_image_qa_top_ui)
        self._image_qa_top_action.setChecked(_v0.always_on_top)
        if files:
            _v0.add_files(files)
        _v0.show()
        _v0.raise_()
        _v0.activateWindow()
        return _v0

    def open_face_sorter_window(self, source_dir=None):
        from flow_studio.common.app_meta import is_preview_stub, show_native_core_required_dialog
        if is_preview_stub(getattr(self.ctx, 'engine', None)):
            show_native_core_required_dialog(self, '智能人脸与语义分拣')
            return None
        from flow_studio.ui.ui_face_sorter import FaceSorterWindow
        _v0 = getattr(self, '_face_sorter_window', None)
        if _v0 is None:
            _v0 = FaceSorterWindow(self.ctx, parent=None)
            self._face_sorter_window = _v0
        if source_dir:
            _v0.set_source_dir(source_dir)
        _v0.show()
        _v0.raise_()
        _v0.activateWindow()
        return _v0

    def open_picture_splitter_window(self, files=None):
        from flow_studio.ui.ui_picture_splitter import PictureSplitterWindow
        _v0 = getattr(self, '_picture_splitter_window', None)
        if _v0 is None:
            _v0 = PictureSplitterWindow(self.ctx, parent=None, on_send_upscale=self.open_local_upscaler_window, on_send_color_studio=self.open_color_studio_window)
            self._picture_splitter_window = _v0
        if files:
            _v0.add_files(files)
        _v0.show()
        _v0.raise_()
        _v0.activateWindow()
        return _v0

    def open_prompt_lab_window(self, prompt_text: str | None=None, corpus_prompts: list[str] | None=None):
        from flow_studio.common.app_meta import is_preview_stub, show_native_core_required_dialog
        if is_preview_stub(getattr(self.ctx, 'engine', None)):
            show_native_core_required_dialog(self, 'Prompt 实验室（爆款拆词 / 体检）')
            return None
        from flow_studio.ui.prompt_lab_dialog import PromptLabWindow
        _v2 = getattr(self, '_prompt_lab_window', None)
        if _v2 is None:
            _v2 = PromptLabWindow(self.ctx, parent=None, on_apply_prompt=self.prompt_table.apply_prompt_from_lab)
            self._prompt_lab_window = _v2
            _v2.always_on_top_changed.connect(self._sync_prompt_lab_top_ui)
        self._prompt_lab_top_action.setChecked(_v2.always_on_top)
        if prompt_text is None and (not corpus_prompts):
            _v1 = self.prompt_table.selected_rows()
            if len(_v1) >= 2:
                corpus_prompts = [_v0.prompt for _v0 in _v1 if _v0.prompt.strip()]
                prompt_text = _v1[0].prompt
            elif len(_v1) == 1:
                prompt_text = _v1[0].prompt
            elif self.prompt_table.rows:
                prompt_text = self.prompt_table.rows[0].prompt
        if prompt_text is not None:
            _v2.set_editor_prompt(prompt_text)
        if corpus_prompts:
            _v2.load_prompts_for_commonality(corpus_prompts)
        _v2.show()
        _v2.raise_()
        _v2.activateWindow()
        return _v2

    def open_viral_pipeline_window(self, source_url: str='', local_path: str=''):
        from flow_studio.common.app_meta import is_preview_stub, show_native_core_required_dialog
        if is_preview_stub(getattr(self.ctx, 'engine', None)):
            show_native_core_required_dialog(self, 'FB 爆款全链路闭环流水线')
            return None
        from flow_studio.ui.ui_viral_pipeline import ViralPipelineWindow
        _v0 = getattr(self, '_viral_pipeline_window', None)
        if _v0 is None:
            _v0 = ViralPipelineWindow(self.ctx, parent=None, on_open_color_studio=self.open_color_studio_window, on_upload_drive=self.gallery_upload_to_drive)
            self._viral_pipeline_window = _v0
            _v0.always_on_top_changed.connect(self._sync_viral_pipeline_top_ui)
        self._viral_pipe_top_action.setChecked(_v0.always_on_top)
        _v0.refresh_drive_users()
        if source_url or local_path:
            _v0.set_input_sources(source_url=source_url, local_path=local_path)
        _v0.reload_pipeline_list()
        _v0.show()
        _v0.raise_()
        _v0.activateWindow()
        return _v0

    def _toggle_viral_pipeline_top(self) -> None:
        _v0 = self._viral_pipe_top_action.isChecked()
        self.ctx.config.set('general.viral_pipeline_always_on_top', _v0)
        _v1 = getattr(self, '_viral_pipeline_window', None)
        if _v1 is not None:
            _v1.apply_always_on_top(_v0, persist=False)

    def _sync_viral_pipeline_top_ui(self, on: bool) -> None:
        if self._viral_pipe_top_action.isChecked() != bool(on):
            self._viral_pipe_top_action.blockSignals(True)
            self._viral_pipe_top_action.setChecked(bool(on))
            self._viral_pipe_top_action.blockSignals(False)

    def _refresh_gallery_if_open(self) -> None:
        _v0 = getattr(self, '_gallery_window', None)
        if _v0 is not None and _v0.isVisible():
            _v0.refresh()

    def open_gallery_window(self):
        from flow_studio.ui.ui_gallery import GalleryWindow
        _v1 = getattr(self, '_gallery_window', None)
        _v0 = _v1 is not None
        if _v1 is None:
            _v1 = GalleryWindow(self.ctx, parent=None, on_upload_drive=self.gallery_upload_to_drive, on_set_reference=self.gallery_set_reference, on_stats=self.open_gallery_stats_window, on_local_upscale=self.open_local_upscaler_window, on_color_studio=self.open_color_studio_window, on_image_qa=self.open_image_qa_window)
            self._gallery_window = _v1
        _v1.show()
        _v1.raise_()
        _v1.activateWindow()
        if _v0 and (not _v1._scanning) and (not _v1._render_timer.isActive()):
            _v1.refresh()
        return _v1

    def open_gallery_stats_window(self):
        from flow_studio.ui.ui_gallery_stats import GalleryStatsWindow
        _v1 = getattr(self, '_gallery_stats_window', None)
        _v0 = _v1 is not None
        if _v1 is None:
            _v1 = GalleryStatsWindow(self.ctx, parent=None, on_jump=lambda rel: self.open_gallery_window().jump_to_folder(rel))
            self._gallery_stats_window = _v1
        _v1.show()
        _v1.raise_()
        _v1.activateWindow()
        if _v0:
            _v1.refresh()
        return _v1

    def open_log_viewer_window(self):
        from flow_studio.ui.ui_log_viewer import LogViewerWindow
        _v1 = getattr(self, '_log_viewer_window', None)
        _v0 = _v1 is not None
        if _v1 is None:
            _v1 = LogViewerWindow(self.ctx, parent=None)
            self._log_viewer_window = _v1
        _v1.show()
        _v1.raise_()
        _v1.activateWindow()
        if _v0:
            _v1.refresh()
        return _v1

    def gallery_upload_to_drive(self, paths) -> str:
        _v0 = len(list(paths))
        self.tabs.setCurrentWidget(self.drive_panel)
        if getattr(self.drive_panel, 'upload_user_combo', None) is not None and self.drive_panel.upload_user_combo.currentData():
            _v1 = self.drive_panel._start_upload(list(paths))
            if _v1:
                return f'已加入 Drive 上传队列 {_v0} 张并开始上传'
            return f'已加入 Drive 上传队列 {_v0} 张，当前批次完成后自动上传'
        return f'已选中 {_v0} 张待上传，请在 Drive 页授权用户后回图库重新点上传'

    def gallery_set_reference(self, paths) -> None:
        self.prompt_table.drop_ref_images(list(paths))
        self.tabs.setCurrentIndex(0)

    def _close_auxiliary_windows_for_quit(self) -> None:
        self._stop_window_timers()
        _v7 = getattr(self, 'tray', None)
        if _v7 is not None:
            try:
                _v7.hide()
            except RuntimeError:
                pass
        _v4 = getattr(self.ctx, 'mini_window', None)
        if _v4 is not None and qt_object_alive(_v4):
            try:
                _v4.hide()
                _v4.close()
            except RuntimeError:
                pass
        _v1 = getattr(self, '_color_studio_window', None)
        if qt_object_alive(_v1):
            _v5 = getattr(_v1, 'stop_batch_export', None)
            if callable(_v5):
                _v5()
            _v2 = getattr(_v1, '_export_worker', None)
            if qt_object_alive(_v2) and _v2.isRunning():
                _v2.wait(800)
        _v9 = getattr(self, '_local_upscaler_window', None)
        if qt_object_alive(_v9):
            _v6 = getattr(_v9, 'stop_batch', None)
            if callable(_v6):
                _v6()
            _v8 = getattr(_v9, '_worker', None)
            if qt_object_alive(_v8) and _v8.isRunning():
                _v8.wait(800)
        _v3 = getattr(self, '_frame_extract_window', None)
        if qt_object_alive(_v3):
            _v3._force_close = True
        for _v0 in ('_color_studio_window', '_local_upscaler_window', '_frame_extract_window', '_transcribe_window', '_image_qa_window', '_face_sorter_window', '_picture_splitter_window', '_prompt_lab_window', '_viral_pipeline_window', '_gallery_window', '_gallery_stats_window', '_log_viewer_window'):
            _v10 = getattr(self, _v0, None)
            if qt_object_alive(_v10):
                try:
                    _v10.close()
                except RuntimeError:
                    pass

    def _quit_app(self, force: bool=False) -> None:
        from PySide6.QtWidgets import QApplication
        _v3 = self._running_task_count()
        if _v3 and (not force):
            from flow_studio.ui.ui_interaction import confirm_danger
            if not confirm_danger(self, '退出程序', f'还有 {_v3} 个任务在运行/排队，退出将中断它们（已扣点任务重启后只查/下载原结果，不重放）。', confirm_text='确认退出', count=_v3):
                return
        self.ctx.config.set('ui.clean_exit', True)
        self._close_auxiliary_windows_for_quit()
        _v2 = getattr(self, '_help_window', None)
        if _v2 is not None:
            _v1 = getattr(_v2, 'dispose', None)
            if callable(_v1):
                _v1()
            _v2.deleteLater()
        from PySide6.QtCore import QEvent
        _v0 = QApplication.instance()
        if _v0 is not None:
            _v0.processEvents()
            _v0.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QApplication.quit()

    def _save_draft_now(self) -> None:
        self._save_draft()
        self.statusBar().showMessage('草稿已保存', 2500)

    def _focus_search(self) -> None:
        _v0 = self.tabs.currentIndex()
        _v1 = None
        if _v0 == 0:
            _v1 = self.prompt_table.keyword_edit
        elif _v0 == 1 and hasattr(self.monitor, 'search_edit'):
            _v1 = self.monitor.search_edit
        if _v1 is not None:
            _v1.setFocus()
            _v1.selectAll()
        else:
            self.statusBar().showMessage('当前页没有搜索框', 2500)

    def _load_sample(self) -> None:
        from flow_studio.ui.ui_interaction import sample_rows
        self.prompt_table.add_rows(sample_rows())
        self.tabs.setCurrentIndex(0)
        self.statusBar().showMessage('已载入 3 行示例（文件菜单可一键清除）', 4000)

    def _clear_sample(self) -> None:
        _v0 = self.prompt_table.clear_sample_rows()
        self.statusBar().showMessage(f'已清除 {_v0} 行示例（Ctrl+Z 可撤销）' if _v0 else '没有示例行', 3000)

    def _show_preflight(self) -> None:
        from flow_studio.ui.ui_interaction import preflight_accounts
        _v0 = preflight_accounts(self.ctx.pool.list(), low_points=float(self.ctx.config.get('ui.low_points_warn', 10) or 10))
        QMessageBox.information(self, '提交前预检', _v0.summary())

    def _show_shortcuts(self) -> None:
        from flow_studio.ui.ui_interaction import ShortcutHelpDialog
        ShortcutHelpDialog(self).exec()

    def _export_config(self) -> None:
        from PySide6.QtWidgets import QFileDialog
        _v1, _ = QFileDialog.getSaveFileName(self, '导出配置', 'flow_studio_config.toml', 'TOML (*.toml)')
        if _v1:
            try:
                Path(_v1).write_text(self.ctx.config.path.read_text(encoding='utf-8'), encoding='utf-8')
            except OSError as _v0:
                QMessageBox.warning(self, '导出配置', f'导出失败：{_v0}')
                return
            self.statusBar().showMessage(f'配置已导出：{_v1}', 4000)

    def _import_config(self, path: str | None=None) -> bool:
        from flow_studio.ui.ui_interaction import confirm_danger, show_error
        if not path:
            from PySide6.QtWidgets import QFileDialog
            path, _ = QFileDialog.getOpenFileName(self, '导入配置', '', 'TOML (*.toml)')
            if not path:
                return False
        if not confirm_danger(self, '导入配置', '将用导入文件覆盖当前全部配置，重启后完全生效。', confirm_text='确认覆盖'):
            return False
        try:
            import tomlkit
            _v2 = Path(path).read_text(encoding='utf-8')
            tomlkit.parse(_v2)
        except Exception as _v0:
            show_error(self, '导入配置失败', f'配置文件不合法：{_v0}', '检查文件是否为本程序导出的 config.toml')
            return False
        try:
            self.ctx.config.path.write_text(_v2, encoding='utf-8')
            _v1 = getattr(self.ctx.config, 'reload', None)
            if callable(_v1):
                _v1()
            else:
                with self.ctx.config._lock:
                    self.ctx.config._doc = tomlkit.parse(_v2)
            self._sync_ui_after_config_import()
        except OSError as _v0:
            show_error(self, '导入配置失败', f'写入配置失败：{_v0}', '检查配置目录是否可写/文件是否被占用')
            return False
        self.statusBar().showMessage('配置已导入并同步生效', 5000)
        return True

    def _sync_ui_after_config_import(self) -> None:
        if self.__dict__.get('_settings_built'):
            self._refill_settings_widgets()
            return
        _v1 = self.ctx.config
        self.apply_theme(str(_v1.get('general.theme', self.theme_id) or 'pastel'))
        self.font_family = str(_v1.get('ui.font_family', '') or '')
        self.apply_font(family=self.font_family, points=int(_v1.get('ui.font_size', 10) or 10))
        if hasattr(self, 'edge_hide'):
            _v3 = bool(_v1.get('general.main_edge_hide', True))
            self.edge_hide.set_enabled(_v3)
            self.edge_hide.set_reduce_motion(bool(_v1.get('ui.reduce_motion', False)))
            if getattr(self, '_edge_action', None) is not None:
                self._edge_action.setChecked(_v3)
        _v4 = bool(_v1.get('general.main_always_on_top', False))
        set_always_on_top(self, _v4)
        if getattr(self, '_top_action', None) is not None:
            self._top_action.setChecked(_v4)
        _v2 = getattr(self, 'download_panel', None)
        if _v2 is not None and hasattr(_v2, 'sync_from_config'):
            _v2.sync_from_config()
        _v0 = getattr(self.ctx, 'extension_bridge', None)
        if _v0 is not None:
            _v0.enabled = bool(_v1.get('extension.enabled', False))

    def _refresh_recent_menu(self) -> None:
        if not hasattr(self, 'recent_menu'):
            return
        self.recent_menu.clear()
        _v2 = self.recent_dirs.list() if hasattr(self, 'recent_dirs') else []
        if not _v2:
            _v0 = self.recent_menu.addAction('（暂无）')
            _v0.setEnabled(False)
            return
        for _v1 in _v2:
            self.recent_menu.addAction(_v1, lambda _=False, p=_v1: self._open_dir(p))

    def _clear_drafts(self) -> None:
        _v1 = [_v2 for _v2 in self.prompt_table.rows if not _v2.readonly and _v2.state == '草稿']
        if not _v1:
            self.statusBar().showMessage('没有草稿行可清空', 3000)
            return
        from flow_studio.ui.ui_interaction import confirm_danger
        if not confirm_danger(self, '清空草稿', '将删除全部未提交草稿行。', confirm_text='确认清空', count=len(_v1), undoable=True):
            return
        _v0 = self.prompt_table.clear_drafts()
        self.statusBar().showMessage(f'已清空 {_v0} 行草稿（Ctrl+Z 可撤销）', 3000)

    def _sync_setting_switch(self, key: str, checked: bool) -> None:
        _v0 = self.__dict__.get('_setting_widgets', {}).get(key)
        if _v0 is not None and _v0.isChecked() != bool(checked):
            _v0.blockSignals(True)
            _v0.setChecked(bool(checked))
            _v0.blockSignals(False)

    def _toggle_edge_hide(self, checked: bool) -> None:
        self.edge_hide.set_enabled(checked)
        self.ctx.config.set('general.main_edge_hide', bool(checked))
        self._sync_setting_switch('general.main_edge_hide', checked)

    def _toggle_top(self, checked: bool) -> None:
        self.ctx.config.set('general.main_always_on_top', bool(checked))
        set_always_on_top(self, checked)
        self._sync_setting_switch('general.main_always_on_top', checked)

    def _sync_frame_top_ui(self, on: bool) -> None:
        _v0 = getattr(self, '_frame_top_action', None)
        if _v0 is not None and _v0.isChecked() != bool(on):
            _v0.setChecked(bool(on))
        self._sync_setting_switch('general.frame_always_on_top', bool(on))

    def _toggle_frame_top(self, checked: bool) -> None:
        self.ctx.config.set('general.frame_always_on_top', bool(checked))
        self._sync_frame_top_ui(bool(checked))
        _v0 = getattr(self, '_frame_extract_window', None)
        if _v0 is not None:
            _v0.apply_always_on_top(bool(checked))

    def _sync_upscaler_top_ui(self, on: bool) -> None:
        _v0 = getattr(self, '_upscaler_top_action', None)
        if _v0 is not None and _v0.isChecked() != bool(on):
            _v0.setChecked(bool(on))

    def _toggle_upscaler_top(self, checked: bool) -> None:
        self.ctx.config.set('general.upscaler_always_on_top', bool(checked))
        self._sync_upscaler_top_ui(bool(checked))
        _v0 = getattr(self, '_local_upscaler_window', None)
        if _v0 is not None:
            _v0.apply_always_on_top(bool(checked))

    def _sync_color_studio_top_ui(self, on: bool) -> None:
        _v0 = getattr(self, '_color_studio_top_action', None)
        if _v0 is not None and _v0.isChecked() != bool(on):
            _v0.setChecked(bool(on))

    def _toggle_color_studio_top(self, checked: bool) -> None:
        self.ctx.config.set('general.color_studio_always_on_top', bool(checked))
        self._sync_color_studio_top_ui(bool(checked))
        _v0 = getattr(self, '_color_studio_window', None)
        if _v0 is not None:
            _v0.apply_always_on_top(bool(checked))

    def _sync_image_qa_top_ui(self, on: bool) -> None:
        _v0 = getattr(self, '_image_qa_top_action', None)
        if _v0 is not None and _v0.isChecked() != bool(on):
            _v0.setChecked(bool(on))

    def _toggle_image_qa_top(self, checked: bool) -> None:
        self.ctx.config.set('general.image_qa_always_on_top', bool(checked))
        self._sync_image_qa_top_ui(bool(checked))
        _v0 = getattr(self, '_image_qa_window', None)
        if _v0 is not None:
            _v0.apply_always_on_top(bool(checked))

    def _sync_prompt_lab_top_ui(self, on: bool) -> None:
        _v0 = getattr(self, '_prompt_lab_top_action', None)
        if _v0 is not None and _v0.isChecked() != bool(on):
            _v0.setChecked(bool(on))

    def _toggle_prompt_lab_top(self, checked: bool) -> None:
        self.ctx.config.set('general.prompt_lab_always_on_top', bool(checked))
        self._sync_prompt_lab_top_ui(bool(checked))
        _v0 = getattr(self, '_prompt_lab_window', None)
        if _v0 is not None:
            _v0.apply_always_on_top(bool(checked))

    def _show_mini(self) -> None:
        _v0 = getattr(self.ctx, 'mini_window', None)
        if _v0 is not None:
            self._bind_mini_open_main(_v0)
            self._mini_auto_shown = False
            _v0.show()
            _v0.raise_()

    def _bind_mini_open_main(self, mini) -> None:
        if getattr(mini, '_bound_present_main', False):
            return
        _v1 = getattr(mini, 'on_open_main', None)
        if _v1 is None or getattr(_v1, '__name__', '') == '_open_main':
            mini.on_open_main = self.present_main_window
            _v0 = getattr(mini, 'main_btn', None)
            if _v0 is not None:
                try:
                    _v0.clicked.disconnect()
                except (RuntimeError, TypeError):
                    pass
                _v0.clicked.connect(self.present_main_window)
            mini._bound_present_main = True

    def changeEvent(self, event) -> None:
        from PySide6.QtCore import QEvent
        super().changeEvent(event)
        if event.type() != QEvent.Type.WindowStateChange:
            return
        _v0 = getattr(self.ctx, 'mini_window', None)
        if _v0 is None:
            return
        if self.isMinimized():
            if bool(self.ctx.config.get('ui.mini_on_minimize', True)) and (not _v0.isVisible()):
                self._mini_auto_shown = True
                _v0.show()
                _v0.raise_()
        elif getattr(self, '_mini_auto_shown', False) and bool(self.ctx.config.get('ui.mini_hide_on_restore', True)):
            self._mini_auto_shown = False
            _v0.hide()

    def _open_dir(self, path) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from flow_studio.common.output_naming import ensure_dir
        try:
            ensure_dir(path)
        except Exception as _v0:
            QMessageBox.warning(self, '目录不可用', str(_v0))
            return
        if hasattr(self, 'recent_dirs'):
            self.recent_dirs.add(str(path))
            self._refresh_recent_menu()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _show_text_file(self, filename: str, title: str) -> None:
        from flow_studio.common.app_meta import resource_path
        _v1 = resource_path(filename)
        _v2 = _v1.read_text(encoding='utf-8') if _v1.exists() else f'未找到 {filename}'
        _v0 = QMessageBox(self)
        _v0.setWindowTitle(title)
        _v0.setText(_v2[:6000])
        _v0.exec()
    TAB_HELP_CHAPTERS = ['batch', 'monitor', 'download', 'pool', 'drive', 'naming', 'theme_window']

    def _show_guide(self) -> None:
        from flow_studio.ui.ui_help import HelpWindow
        if getattr(self, '_help_window', None) is None or getattr(self._help_window, '_disposed', False):
            self._help_window = HelpWindow(self.ctx, self.theme_id)
        else:
            self._help_window.set_theme(self.theme_id)
        self._help_window.show()
        self._help_window.raise_()
        _v0 = self.tabs.currentIndex()
        if 0 <= _v0 < len(self.TAB_HELP_CHAPTERS):
            self._help_window.goto_chapter(self.TAB_HELP_CHAPTERS[_v0])

    def _show_about(self) -> None:
        from flow_studio.ui.ui_help import AboutDialog
        AboutDialog(self.ctx, self).exec()

    def _flash_copied(self, text: str) -> None:
        self.statusBar().showMessage(f'已复制：{text[:60]}', 2500)

    def _open_brain_quota_dialog(self) -> None:
        _v1 = getattr(self.ctx.engine, 'brain_quota', None)
        if not callable(_v1):
            return
        from flow_studio.ui.ui_brain_quota import BrainQuotaDialog
        _v0 = BrainQuotaDialog(_v1(), parent=self)
        _v0.exec()
        self._refresh_brain_quota_status()

    def _refresh_brain_quota_status(self) -> None:
        _v2 = getattr(self, 'status_brain_quota_btn', None)
        if _v2 is None:
            return
        _v12 = str(self.ctx.config.get('mcp.mode', 'collab') or 'collab').lower()
        _v6 = getattr(self.ctx.engine, 'brain_quota', None)
        if _v12 == 'human' or not callable(_v6):
            _v2.hide()
            return
        _v16 = _v6()
        _v14 = _v16.snapshot()
        from flow_studio.ui.ui_brain_quota import auto_sync_allowed
        if auto_sync_allowed() and _v14.get('detected_agy_executable') and _v16.should_auto_refresh():
            self._trigger_brain_quota_cli_sync(_v16)
        _v11 = list(_v14.get('models') or [])
        _v3 = []
        for _v10 in _v11[:2]:
            _v4 = int(round(float(_v10['daily_remaining_pct'])))
            _v17 = int(round(float(_v10['weekly_remaining_pct'])))
            _v3.append(f"{_v10['label']} 日{_v4}%/周{_v17}%")
        _v2.setText('🧠 ' + (' · '.join(_v3) if _v3 else '大脑额度'))
        _v8 = int(_v14.get('auto_refresh_minutes', 5))
        _v9 = f'每 {_v8} 分钟自动同步' if _v8 > 0 else '仅手动刷新'
        _v15 = [f"Antigravity 大脑多模型额度（{_v14.get('day_key')} / {_v14.get('week_key')} · {_v9}）"]
        for _v10 in _v11:
            _v5 = f"（重置 {_v10['daily_reset_hint']}）" if _v10.get('daily_reset_hint') else ''
            _v18 = f"（重置 {_v10['weekly_reset_hint']}）" if _v10.get('weekly_reset_hint') else ''
            _v15.append(f"• {_v10['label']}: 5h/日剩 {_v10['daily_remaining_pct']:.1f}%{_v5} | 周剩 {_v10['weekly_remaining_pct']:.1f}%{_v18}")
        _v15.append('点击打开详情弹窗（支持立即同步与切换 5/10 分钟刷新频率）')
        _v2.setToolTip('\n'.join(_v15))
        _v13 = _v14.get('overall_severity', 'ok')
        if _v13 == 'critical':
            _v1, _v7, _v0 = ('#b71c1c', '#d32f2f', '#7f0000')
        elif _v13 == 'warning':
            _v1, _v7, _v0 = ('#c75b00', '#e65100', '#8d3c00')
        else:
            _v1, _v7, _v0 = ('#1b5e20', '#2e7d32', '#0f3d14')
        _v2.setStyleSheet(f'QPushButton{{background-color:{_v1};color:#ffffff;border:1px solid {_v0};border-radius:10px;padding:2px 10px;font-weight:600;font-size:12px;}}QPushButton:hover{{background-color:{_v7};color:#ffffff;}}')
        _v2.show()

    def _trigger_brain_quota_cli_sync(self, tracker) -> None:
        from flow_studio.ui.ui_brain_quota import BrainQuotaRefreshWorker, worker_running
        if worker_running(getattr(self, '_brain_quota_worker', None)):
            return
        _v0 = BrainQuotaRefreshWorker(tracker, parent=self)
        _v0.refreshed.connect(self._on_brain_quota_synced)
        self._brain_quota_worker = _v0
        _v0.start()

    def _on_brain_quota_synced(self, _snap: dict) -> None:
        self._brain_quota_worker = None
        self._refresh_brain_quota_status()

    def _copy_text(self, text: str) -> None:
        from flow_studio.ui.ui_widgets import copy_text
        copy_text(text, self._flash_copied)

    def _build_status_bar(self) -> None:
        from flow_studio.ui.ui_widgets import CopyLabel, add_table_copy_menu
        _v0 = self.statusBar()
        _v0.showMessage('就绪')
        add_table_copy_menu(self.drive_panel.user_table, self._flash_copied)
        add_table_copy_menu(self.drive_panel.recent_table, self._flash_copied)
        from PySide6.QtWidgets import QPushButton as _QPushButton
        self.status_captcha_label = CopyLabel('', on_copied=self._flash_copied)
        self.status_captcha_label.setToolTip('验证码暂停调度的平台：人工完成验证码后点恢复')
        self.status_captcha_label.hide()
        _v0.addPermanentWidget(self.status_captcha_label)
        self.status_captcha_resume_btn = _QPushButton('恢复调度')
        self.status_captcha_resume_btn.setToolTip('恢复全部验证码暂停平台的任务调度（请先人工完成验证码）')
        self.status_captcha_resume_btn.clicked.connect(self._resume_captcha_platforms)
        self.status_captcha_resume_btn.hide()
        _v0.addPermanentWidget(self.status_captcha_resume_btn)
        self.status_queue_label = CopyLabel('队列：—', on_copied=self._flash_copied)
        self.status_queue_label.setToolTip('任务队列：待处理 / 运行中 / 已完成 / 失败（与大屏同源）')
        _v0.addPermanentWidget(self.status_queue_label)
        self.status_accounts_label = CopyLabel('可用账号：—', on_copied=self._flash_copied)
        self.status_accounts_label.setToolTip('当前可立即分配任务的账号数（过冷却、积分足、已登录）')
        _v0.addPermanentWidget(self.status_accounts_label)
        self.status_api_label = CopyLabel('API ●', on_copied=self._flash_copied)
        self.status_api_label.setToolTip('本地 HTTP API 服务状态')
        _v0.addPermanentWidget(self.status_api_label)
        self.status_mcp_label = CopyLabel('MCP ○', on_copied=self._flash_copied)
        self.status_mcp_label.setToolTip('MCP 接口状态（在「输出与接口」页开关）')
        _v0.addPermanentWidget(self.status_mcp_label)
        self.status_brain_quota_btn = _QPushButton('🧠 大脑额度')
        self.status_brain_quota_btn.setFlat(True)
        self.status_brain_quota_btn.setToolTip('Antigravity 大脑多模型日/周实时额度（点击查看详情、拉取 agy CLI 或校准）')
        self.status_brain_quota_btn.clicked.connect(self._open_brain_quota_dialog)
        self.status_brain_quota_btn.hide()
        _v0.addPermanentWidget(self.status_brain_quota_btn)
        self.status_theme_label = CopyLabel('', on_copied=self._flash_copied)
        self.status_theme_label.setToolTip('当前主题与大屏缩放')
        _v0.addPermanentWidget(self.status_theme_label)
        self._last_terminal_count = 0
        self._terminal_baseline: tuple[int, int] | None = None

    def _resume_captcha_platforms(self) -> None:
        from flow_studio.ui.ui_monitor import captcha_paused_platforms
        _v0 = getattr(self.ctx, 'engine', None)
        _v3 = getattr(_v0, 'resume_platform_scheduling', None)
        if not callable(_v3):
            return
        _v4 = [_v2 for _v2 in captcha_paused_platforms(_v0) if _v3(_v2)]
        if _v4:
            self.statusBar().showMessage(f"已恢复 {', '.join(_v4)} 平台调度", 4000)
        _v1 = getattr(self, 'monitor', None)
        if _v1 is not None and hasattr(_v1, '_refresh_captcha_strip'):
            _v1._captcha_shown = ()
            _v1._refresh_captcha_strip()
        self._refresh_status_bar()

    def _refresh_status_bar(self) -> None:
        from flow_studio.core.status_snapshot import global_metrics
        _v16 = self.ctx.ledger.all()
        _v1 = self.ctx.pool.list()
        _v9 = global_metrics(_v16, _v1)
        from flow_studio.ui.ui_monitor import captcha_paused_platforms
        _v4 = captcha_paused_platforms(getattr(self.ctx, 'engine', None))
        if _v4:
            self.status_captcha_label.setText(f"⚠ 验证码暂停 {','.join(_v4)}")
            self.status_captcha_label.show()
            self.status_captcha_resume_btn.show()
        else:
            self.status_captcha_label.hide()
            self.status_captcha_resume_btn.hide()
        _v2 = getattr(self, '_captcha_alerted', set())
        _v11 = [_v12 for _v12 in _v4 if _v12 not in _v2]
        self._captcha_alerted = set(_v4)
        if _v11 and hasattr(self, 'notifier'):
            self.notifier.notify('验证码暂停', f"{','.join(_v11)} 平台触发验证码，同平台队列已暂停；请打开浏览器过码后恢复调度", kind='error')
            if bool(self.ctx.config.get('ui.flash_on_alert', True)):
                from PySide6.QtWidgets import QApplication
                QApplication.alert(self, 3000)
        self.status_queue_label.setText(f"队列 待{_v9['pending']} 运行{_v9['running']} 完成{_v9['done']} 失败{_v9['failed']}")
        self.status_accounts_label.setText(f"可用账号 {_v9['available_accounts']}/{len(_v1)}")
        _v3 = self.ctx.api is not None
        self.status_api_label.setText('API ●' if _v3 else 'API ○')
        _v10 = getattr(self.ctx, 'mcp_service', None)
        _v0 = {'human': '人工', 'brain': '大脑', 'collab': '协同'}.get(str(self.ctx.config.get('mcp.mode', 'collab')), '协同')
        self.status_mcp_label.setText(f'MCP ●·{_v0}' if _v10 is not None and _v10.running else f'MCP ○·{_v0}')
        self._refresh_brain_quota_status()
        _v18 = dict(themes.theme_options()).get(self.theme_id, self.theme_id)
        self.status_theme_label.setText(f'{_v18} · 缩放 {self.monitor.zoom:.0%}')
        _v7, _v8 = (int(_v9['done']), int(_v9['failed']))
        _v17 = _v7 + _v8
        if getattr(self, '_terminal_baseline', None) is None:
            self._terminal_baseline = (_v7, _v8)
        else:
            _v14, _v15 = self._terminal_baseline
            _v5 = _v7 - _v14
            _v6 = _v8 - _v15
            if _v5 > 0 or _v6 > 0:
                self.statusBar().showMessage(f'任务更新：完成 {_v7}，失败 {_v8}', 4000)
                if hasattr(self, 'notifier'):
                    self.notifier.notify('任务更新', f"完成 {_v7}，失败 {_v8}，运行中 {_v9['running']}", kind='error' if _v6 > 0 else 'info')
            self._terminal_baseline = (_v7, _v8)
        self._last_terminal_count = _v17
        self._check_account_alerts(_v1)
        self._update_tray_state(_v9['running'], _v9['failed'], captcha=_v4)
        _v13 = self.ctx.engine.paused
        if 'pause' in self.menu_actions:
            self.menu_actions['pause'].setEnabled(not _v13)
            self.menu_actions['resume'].setEnabled(_v13)

    def _check_account_alerts(self, accounts) -> None:
        if not hasattr(self, 'notifier'):
            return
        _v5 = float(self.ctx.config.get('ui.low_points_warn', 10) or 10)
        _v2: set[str] = set()
        for _v0 in accounts:
            _v3 = f'{_v0.platform}/{_v0.id}'
            if not _v0.logged_in and _v0.status not in ('unusable',):
                _v2.add(f'{_v3}:login')
            if 0 < _v0.points <= _v5:
                _v2.add(f'{_v3}:points')
        _v6 = _v2 - self._alerted_accounts
        self._alerted_accounts = _v2
        for _v1 in sorted(_v6):
            _v3, _v4 = _v1.rsplit(':', 1)
            if _v4 == 'login':
                self.notifier.notify('登录过期', f'{_v3} 未登录，账号池可一键重登', kind='error')
            else:
                self.notifier.notify('积分将耗尽', f'{_v3} 积分低于 {_v5:.0f} 点预警线')
            if bool(self.ctx.config.get('ui.flash_on_alert', True)):
                from PySide6.QtWidgets import QApplication
                QApplication.alert(self, 3000)

    def apply_theme(self, theme_id: str) -> None:
        self.theme_id = theme_id
        self.ctx.config.set('general.theme', theme_id)
        _v4 = themes.apply_global_theme(theme_id, getattr(self, 'font_family', ''), getattr(self, 'font_size', 10))
        self.monitor.set_theme(_v4)
        self.prompt_table.set_theme(_v4)
        _v1 = getattr(self, 'download_panel', None)
        if _v1 is not None:
            _v1.set_theme(_v4)
        self._apply_tab_colors()
        _v3 = getattr(self.ctx, 'mini_window', None)
        if _v3 is not None:
            _v3.apply_theme(_v4)
        _v2 = getattr(self, '_help_window', None)
        if _v2 is not None:
            _v2.set_theme(_v4)
        for _v0 in (getattr(self, 'theme_combo', None), self.__dict__.get('_settings_theme_combo')):
            if _v0 is not None and _v0.currentData() != theme_id:
                _v0.blockSignals(True)
                _v0.setCurrentIndex(max(0, _v0.findData(theme_id)))
                _v0.blockSignals(False)
        self._refresh_dynamic()

    def _on_cdp_scan_done(self, found, error) -> None:
        _v0, _v2, _v3 = getattr(self, '_cdp_scan_ctx', (None, None, None))
        self._cdp_scan_ctx = None
        if not qt_object_alive(_v0):
            return
        if qt_object_alive(_v3):
            _v3.setEnabled(True)
            _v3.setText('自动探测端口')
        if error is not None:
            QMessageBox.warning(_v0, '自动探测端口', f'探测失败：{error}')
            return
        if not found:
            QMessageBox.information(_v0, '自动探测端口', '常用端口未发现 CDP 浏览器。注意：已打开的普通 Chrome 再加 --remote-debugging-port 不会生效（Chrome 136+ 默认 profile 还会忽略该参数）。\n请点「一键启动带调试端口的 Chrome」（独立 profile，登录一次长期复用）；多开/指纹浏览器则在其启动参数里带调试端口并彻底重启后再探测。')
            return
        if qt_object_alive(_v2):
            _v2.setValue(found[0]['port'])
        _v1 = '、'.join((f"{f['port']}（{f['browser']}）" for f in found))
        QMessageBox.information(_v0, '自动探测端口', f"发现 CDP 浏览器：{_v1}\n已填入端口 {found[0]['port']}")

    def _on_cdp_launch_done(self, result, error) -> None:
        _v0, _v1 = getattr(self, '_cdp_launch_ctx', (None, None))
        self._cdp_launch_ctx = None
        if not qt_object_alive(_v0):
            return
        if qt_object_alive(_v1):
            _v1.setEnabled(True)
            _v1.setText('一键启动带调试端口的 Chrome')
        if error is not None:
            QMessageBox.warning(_v0, '一键启动 Chrome', f'启动失败：{error}')
            return
        QMessageBox.information(_v0, '一键启动 Chrome', result['message'])

    def _build_batch_tab(self) -> QWidget:
        _v3 = QWidget()
        from flow_studio.ui.ui_widgets import page_layout
        _v0 = page_layout(_v3)
        _v0.addWidget(QLabel('批量刷图：一行一个任务，长 Prompt 整段保存不拆行；提交后状态实时回写。'))
        self.summary_bar = MonitorSummaryBar(self.ctx)
        self.summary_bar.open_monitor.connect(lambda: self.tabs.setCurrentWidget(self.monitor))
        _v0.addWidget(self.summary_bar)
        self.prompt_table = PromptTableWidget(self.ctx)
        self.prompt_table.rows_changed.connect(self._save_draft)
        self.batch_log = QLabel('')
        self.batch_log.setWordWrap(True)
        from flow_studio.ui.ui_widgets import PersistentSplitter
        self.prompt_table.setMinimumHeight(200)
        self.batch_log.setMinimumHeight(24)
        _v2 = PersistentSplitter(self.ctx.config, 'ui.batch_splitter_sizes', [600, 40])
        _v2.addWidget(self.prompt_table)
        _v2.addWidget(self.batch_log)
        _v2.setStretchFactor(0, 1)
        _v2.finish()
        self.batch_splitter = _v2
        _v0.addWidget(_v2, stretch=1)
        from flow_studio.ui.ui_widgets import LabeledComboBox
        self.platform_combo = LabeledComboBox([(f'{_v1.name} ({_v1.id})', _v1.id) for _v1 in registered_platforms() if _v1.capabilities.requires_account], tooltip='添加账号时选平台（Codex 无账号池）', category='添加平台')
        return _v3

    def _draft_path(self) -> Path:
        return self.ctx.dirs.data_dir / 'draft.json'

    def _save_draft(self) -> None:
        _v0 = self._draft_path()
        _v1 = _v0.with_suffix('.json.tmp')
        try:
            _v1.write_text(self.prompt_table.draft_json(), encoding='utf-8')
            os.replace(_v1, _v0)
        except OSError:
            _log.warning('草稿保存失败', exc_info=True)
            try:
                _v1.unlink(missing_ok=True)
            except OSError:
                _log.debug('草稿 tmp 清理失败', exc_info=True)

    def _load_draft(self) -> None:
        _v0 = self._draft_path()
        if _v0.exists():
            try:
                self.prompt_table.load_draft_json(_v0.read_text(encoding='utf-8'))
            except OSError:
                _log.debug('可预期异常已忽略（_load_draft）', exc_info=True)

    def _build_download_tab(self) -> QWidget:
        from flow_studio.ui.ui_download import DownloadPanel
        self.download_panel = DownloadPanel(self.ctx)
        self.url_edit = self.download_panel.url_edit
        self.dl_log = self.download_panel.dl_log
        self.dl_progress = self.download_panel.dl_progress
        self.cancel_btn = self.download_panel.cancel_btn
        return self.download_panel

    def add_urls(self, text: str) -> int:
        return self.download_panel.add_urls(text)

    def _start_download(self) -> None:
        self.download_panel._start_download()

    def _paste_urls(self) -> int:
        from PySide6.QtWidgets import QApplication
        return self.download_panel.add_urls(QApplication.clipboard().text())

    def _cancel_download(self) -> None:
        self.download_panel._cancel_download()

    def _update_engine(self) -> None:
        self.download_panel._update_engine()

    def _refresh_dynamic(self, force: bool=False, _from_timer: bool=False) -> None:
        _v7 = getattr(self, '_refresh_tick', 0) + 1
        self._refresh_tick = _v7
        if not _from_timer:
            force = True
        _v8 = self.isVisible() and (not self.isMinimized())
        if not _v8 and (not force):
            if _v7 % 5 == 0 and hasattr(self, 'status_queue_label'):
                self._refresh_status_bar()
            return
        _v0 = self.tabs.currentIndex() if hasattr(self, 'tabs') else 0
        if _v0 == 1 or force:
            self.monitor.refresh()
        if _v0 == 0 or force:
            self.summary_bar.refresh()
            self.prompt_table.sync_from_ledger()
            _v4 = self.ctx.log.recent(1) if hasattr(self.ctx.log, 'recent') else []
            _v3 = _v4[-1] if _v4 else ''
            _v1 = getattr(self.ctx.engine, 'live_cooldown_wait_line', None)
            _v6 = _v1(_v3) if callable(_v1) else _v3
            if _v6 and _v6 != self.batch_log.text():
                self.batch_log.setText(_v6)
        if hasattr(self, 'status_queue_label'):
            self._refresh_status_bar()
        if _v0 != 3 and (not force):
            return
        _v2 = self.pool_platform_filter.currentData() if hasattr(self, 'pool_platform_filter') else ''
        _v5 = self.pool_group_filter.currentData() if hasattr(self, 'pool_group_filter') else ''
        _v9 = self.__dict__.get('pool_workspace')
        if _v9 is not None:
            if hasattr(self, '_sync_pool_group_combo_options'):
                self._sync_pool_group_combo_options()
            _v9.refresh_all(platform_filter=str(_v2 or ''), role_group_filter=str(_v5 or ''), theme_id=getattr(self, 'theme_id', 'pastel'))
            if self.ctx.pool.list() and hasattr(self, 'pool_splitter') and (self.pool_splitter.sizes()[0] == 0):
                self.pool_splitter.reset_sizes()
