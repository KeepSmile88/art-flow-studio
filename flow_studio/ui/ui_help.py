#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import json
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QSplitter, QTextBrowser, QVBoxLayout, QWidget
from flow_studio.common.app_meta import ABOUT_WINDOW_TITLE, APP_NAME, APP_VERSION, HELP_WINDOW_TITLE
from flow_studio.ui import help_docs, themes
from flow_studio.ui.edge_hide import EdgeHide, set_always_on_top

class HelpWindow(QWidget):

    def __init__(self, ctx, theme_id: str='pastel'):
        super().__init__()
        self.ctx = ctx
        self._init_ui(ctx, theme_id)

    def _init_ui(self, ctx, theme_id: str='pastel'):
        self.setWindowTitle(HELP_WINDOW_TITLE)
        self.resize(980, 720)
        self.setMinimumSize(640, 480)
        _v1 = QVBoxLayout(self)
        _v0 = QHBoxLayout()
        self.find_edit = QLineEdit()
        self.find_edit.setPlaceholderText('查找（Ctrl+F）')
        self.find_edit.setToolTip('在文档中查找文字，回车跳到下一处')
        self.find_edit.returnPressed.connect(self._find_next)
        _v0.addWidget(self.find_edit, stretch=1)
        _v2 = QPushButton('置顶')
        _v2.setCheckable(True)
        _v2.setToolTip('帮助窗口始终显示在前面')
        _v2.toggled.connect(lambda on: set_always_on_top(self, on))
        _v0.addWidget(_v2)
        _v1.addLayout(_v0)
        self.html = help_docs.build_help_html(theme_id)
        self.web_view = None
        self.text_browser = None
        if help_docs.webengine_available():
            try:
                from PySide6.QtWebEngineWidgets import QWebEngineView
                self.web_view = QWebEngineView()
                self.web_view.setHtml(self.html)
                _v1.addWidget(self.web_view, stretch=1)
            except Exception:
                self.web_view = None
        if self.web_view is None:
            self.text_browser = QTextBrowser()
            self.text_browser.setOpenExternalLinks(False)
            self.text_browser.setHtml(self.html)
            _v1.addWidget(self.text_browser, stretch=1)
        self.renderer = 'webengine' if self.web_view else 'textbrowser'
        self.edge_hide = EdgeHide(self, enabled=True)
        from flow_studio.ui.ui_widgets import WindowStateSaver, restore_window_geometry
        restore_window_geometry(self, ctx.config, 'help')
        self._window_saver = WindowStateSaver(self, ctx.config, 'help')

    def dispose(self) -> None:
        self._disposed = True
        _v1 = getattr(self, 'web_view', None)
        self.web_view = None
        self.renderer = 'textbrowser'
        if _v1 is not None:
            try:
                _v1.stop()
            except Exception:
                pass
            try:
                _v1.hide()
            except Exception:
                pass
            try:
                _v0 = _v1.page()
            except Exception:
                _v0 = None
            try:
                _v1.setParent(None)
            except Exception:
                pass
            if _v0 is not None:
                try:
                    _v0.deleteLater()
                except Exception:
                    pass
            try:
                _v1.deleteLater()
            except Exception:
                pass
        self.hide()

    def set_theme(self, theme_id: str) -> None:
        if getattr(self, 'web_view', None) is None and getattr(self, 'text_browser', None) is None:
            self.html = help_docs.build_help_html(theme_id)
            return
        self.html = help_docs.build_help_html(theme_id)
        if self.web_view is not None:
            self.web_view.setHtml(self.html)
        elif self.text_browser is not None:
            self.text_browser.setHtml(self.html)

    def goto_chapter(self, chapter_id: str) -> None:
        if self.web_view is not None:
            self.web_view.page().runJavaScript(f'document.getElementById({json.dumps(chapter_id)})?.scrollIntoView()')
        elif self.text_browser is not None:
            self.text_browser.scrollToAnchor(chapter_id)

    def _find_next(self) -> None:
        _v1 = self.find_edit.text().strip()
        if not _v1:
            return
        if self.web_view is not None:
            self.web_view.findText(_v1)
        elif self.text_browser is not None:
            if not self.text_browser.find(_v1):
                _v0 = self.text_browser.textCursor()
                _v0.movePosition(_v0.MoveOperation.Start)
                self.text_browser.setTextCursor(_v0)
                self.text_browser.find(_v1)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_F and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.find_edit.setFocus()
            self.find_edit.selectAll()
            return
        super().keyPressEvent(event)

class AboutDialog(QDialog):

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self._init_ui(ctx, parent)

    def _init_ui(self, ctx, parent=None):
        import html as _html
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices, QGuiApplication
        from flow_studio.common.app_meta import app_icon, changelog_html, format_version
        self.setWindowTitle(ABOUT_WINDOW_TITLE)
        _v10 = app_icon()
        if not _v10.isNull():
            self.setWindowIcon(_v10)
        self.resize(660, 660)
        _v14 = QVBoxLayout(self)
        theme_name = themes.palette(str(ctx.config.get('general.theme', 'pastel')))['name']
        _v2 = _html.escape(str(APP_NAME))
        _v7 = _html.escape(format_version(APP_VERSION))
        _v4 = _html.escape(str(ctx.dirs.data_dir))
        _v3 = _html.escape(str(ctx.dirs.config_dir))
        _v5 = _html.escape(str(ctx.dirs.log_dir))
        _v6 = _html.escape(str(theme_name))
        _v19 = f'<p>本地多平台视觉生产与音视频采集工作台：多账号浏览器集群与 CLI 协同驱动 <b>Google Flow</b>（生图/生视频）、<b>ChatGPT</b>（生图）、<b>Vidu</b>（文生/图生/参考生视频）与 <b>Codex</b>（CLI 生图）；主推配套 Chrome MV3 插件免调试端口安全复用登录态，支持 1K/2K/4K 下载、切图、AI 质检、产出图库与统计、多站点视频采集、WhisperX 语音转录、视频分镜抽帧、Google Drive 增量续传，以及本地 HTTP API 与标准 MCP 接口。</p><p><b>技术栈</b>：Python + PySide6 + Playwright + Chrome MV3 Extension + FastAPI + Pillow/OpenCV + WhisperX/FFmpeg + google-api-python-client + MCP SDK。</p><p><b>数据目录</b>：{_v4}<br><b>配置目录</b>：{_v3}<br><b>日志目录</b>：{_v5}<br><b>当前主题</b>：{_v6}</p><p><b>开源组件</b>：PySide6 (LGPL)、Playwright (Apache-2.0)、FastAPI/uvicorn (MIT/BSD)、Pillow (HPND)、OpenCV (Apache-2.0)、google-api-python-client/google-auth (Apache-2.0)、MCP Python SDK (MIT)、tomlkit/qtawesome/platformdirs (MIT)、cryptography (Apache-2.0/BSD)。</p>'
        _v13 = QLabel(_v19)
        _v13.setWordWrap(True)
        _v13.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        _v13.setContentsMargins(8, 6, 8, 6)
        _v13.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.about_info_label = _v13
        _v11 = QLabel()
        _v11.setPixmap(_v10.pixmap(64, 64))
        _v11.setToolTip(f'{APP_NAME} 应用图标')
        _v15 = QLabel(f'<h2>{_v2}</h2><p>{_v7}</p>')
        _v15.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        _v8 = QWidget()
        _v9 = QHBoxLayout(_v8)
        _v9.setContentsMargins(4, 2, 4, 2)
        _v9.addWidget(_v11)
        _v9.addWidget(_v15)
        _v9.addStretch()
        _v12 = QScrollArea()
        _v12.setWidgetResizable(True)
        _v12.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        _v12.setWidget(_v13)
        _v20 = QWidget()
        _v21 = QVBoxLayout(_v20)
        _v21.setContentsMargins(0, 0, 0, 0)
        _v21.addWidget(_v8)
        _v21.addWidget(_v12, stretch=1)
        self.changelog_browser = QTextBrowser()
        self.changelog_browser.setOpenExternalLinks(False)
        self.changelog_browser.setHtml('<h3>更新日志</h3>' + changelog_html())
        _v18 = QSplitter(Qt.Orientation.Vertical)
        _v18.addWidget(_v20)
        _v18.addWidget(self.changelog_browser)
        _v18.setSizes([310, 310])
        self.about_splitter = _v18
        _v14.addWidget(_v18, stretch=1)
        _v0 = QHBoxLayout()
        _v16 = QPushButton('打开数据目录')
        _v16.setToolTip('在系统文件管理器中打开当前数据目录')
        _v16.clicked.connect(lambda *_: QDesktopServices.openUrl(QUrl.fromLocalFile(str(ctx.dirs.data_dir))))
        _v17 = QPushButton('打开日志目录')
        _v17.setToolTip('在系统文件管理器中打开运行日志与崩溃日志目录')
        _v17.clicked.connect(lambda *_: QDesktopServices.openUrl(QUrl.fromLocalFile(str(ctx.dirs.log_dir))))
        copy_diag_btn = QPushButton('复制诊断摘要')
        copy_diag_btn.setToolTip('复制软件版本与目录路径摘要到剪贴板')

        def _copy_diag() -> None:
            _v1 = f'{APP_NAME} {format_version(APP_VERSION)}\n数据目录: {ctx.dirs.data_dir}\n配置目录: {ctx.dirs.config_dir}\n日志目录: {ctx.dirs.log_dir}\n当前主题: {theme_name}'
            _v0 = QGuiApplication.clipboard()
            if _v0 is not None:
                _v0.setText(_v1)
            copy_diag_btn.setText('已复制摘要')

            def _restore_btn_text() -> None:
                from flow_studio.ui.ui_widgets import qt_object_alive
                if qt_object_alive(copy_diag_btn):
                    copy_diag_btn.setText('复制诊断摘要')
            QTimer.singleShot(1800, _restore_btn_text)
        copy_diag_btn.clicked.connect(lambda *_: _copy_diag())
        _v1 = QPushButton('关闭')
        _v1.setToolTip('关闭关于对话框')
        _v1.setDefault(True)
        _v1.clicked.connect(lambda *_: self.accept())
        _v0.addWidget(_v16)
        _v0.addWidget(_v17)
        _v0.addWidget(copy_diag_btn)
        _v0.addStretch(1)
        _v0.addWidget(_v1)
        _v14.addLayout(_v0)
