#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
from pathlib import Path
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QLabel, QWidget
IMAGE_EXTS = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp', '.avif'}
TEXT_FILE_EXTS = {'.txt', '.csv', '.tsv', '.json', '.md', '.log'}
_KIND_LABEL = {'dir': '文件夹', 'file': '文件', 'image': '图片', 'text': '文本', 'url': '链接'}

def mime_payload(mime) -> tuple[list[str], str]:
    _v1: list[str] = []
    _v0: list[str] = []
    if mime.hasUrls():
        for _v3 in mime.urls():
            if _v3.isLocalFile():
                _v1.append(_v3.toLocalFile())
            elif _v3.scheme() in ('http', 'https'):
                _v0.append(_v3.toString())
    _v2 = mime.text() if mime.hasText() else ''
    if _v0:
        _v2 = '\n'.join([_v2, *_v0]).strip()
    return (_v1, _v2)

def classify_paths(paths: list[str], kinds: set[str], extensions: set[str] | None=None) -> tuple[list[str], list[tuple[str, str]]]:
    _v0: list[str] = []
    _v4: list[tuple[str, str]] = []
    for _v3 in paths:
        _v2 = Path(_v3)
        if not _v2.exists():
            _v4.append((_v3, '路径不存在'))
            continue
        if _v2.is_dir():
            if 'dir' in kinds:
                _v0.append(_v3)
            else:
                _v4.append((_v3, '这里不接受文件夹'))
            continue
        _v1 = _v2.suffix.lower()
        if extensions is not None and _v1 not in extensions:
            _v4.append((_v3, f"只接受 {'/'.join(sorted(extensions))} 文件"))
            continue
        if 'image' in kinds and _v1 in IMAGE_EXTS:
            _v0.append(_v3)
        elif 'file' in kinds:
            _v0.append(_v3)
        elif 'image' in kinds:
            _v4.append((_v3, '不是图片文件'))
        else:
            _v4.append((_v3, '这里不接受文件'))
    return (_v0, _v4)

def text_accepted(text: str, kinds: set[str]) -> bool:
    if not text.strip():
        return False
    if 'text' in kinds:
        return True
    if 'url' in kinds:
        return any((ln.strip().startswith(('http://', 'https://')) for ln in text.splitlines()))
    return False

def expand_dropped(paths: list[str], recursive: bool=True) -> list[str]:
    _v2: list[str] = []
    _v7: set[str] = set()
    for _v6 in paths:
        _v3 = Path(_v6)
        if _v3.is_file():
            _v0 = [_v3]
        elif _v3.is_dir():
            _v4 = '**/*' if recursive else '*'
            _v0 = sorted((_v5 for _v5 in _v3.glob(_v4) if _v5.is_file()))
        else:
            _v0 = []
        for _v5 in _v0:
            _v1 = str(_v5)
            if _v1 not in _v7:
                _v7.add(_v1)
                _v2.append(_v1)
    return _v2

class DropFilter(QObject):

    def __init__(self, widget: QWidget, kinds: set[str], on_drop, extensions: set[str] | None=None, hint: str='松开添加', on_reject=None):
        super().__init__(widget)
        self.widget = widget
        self.kinds = set(kinds)
        self.on_drop = on_drop
        self.extensions = {_v0.lower() if _v0.startswith('.') else f'.{_v0.lower()}' for _v0 in extensions} if extensions else None
        self.hint = hint
        self.on_reject = on_reject
        self.active = False
        self._overlay: QLabel | None = None
        self._saved_stylesheet = widget.styleSheet()
        widget.setAcceptDrops(True)

    def _set_active(self, active: bool) -> None:
        if active == self.active:
            return
        self.active = active
        if active:
            self._saved_stylesheet = self.widget.styleSheet()
            self.widget.setStyleSheet(self._saved_stylesheet + '\n* { border: 2px dashed #e08bb8; }')
            if self._overlay is None:
                _v0 = QLabel(self.hint, self.widget)
                _v0.setAlignment(Qt.AlignmentFlag.AlignCenter)
                _v0.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                _v0.setStyleSheet('background: rgba(224,139,184,0.18);color: #a04a7a; font-size: 15px; font-weight: bold;border: none;')
                self._overlay = _v0
            self._overlay.setGeometry(self.widget.rect())
            self._overlay.show()
            self._overlay.raise_()
        else:
            self.widget.setStyleSheet(self._saved_stylesheet)
            if self._overlay is not None:
                self._overlay.hide()

    def _evaluate(self, mime) -> tuple[list[str], str, list[tuple[str, str]]]:
        _v2, _v4 = mime_payload(mime)
        _v0, _v3 = classify_paths(_v2, self.kinds, self.extensions)
        _v1 = _v4 if text_accepted(_v4, self.kinds) else ''
        if _v4.strip() and (not _v1) and (not _v2):
            _v5 = '、'.join((_KIND_LABEL.get(k, k) for k in sorted(self.kinds)))
            _v3.append((_v4.strip()[:40], f'这里只接受{_v5}'))
        return (_v0, _v1, _v3)

    def eventFilter(self, obj, event) -> bool:
        _v1 = event.type()
        if _v1 in (QEvent.Type.DragEnter, QEvent.Type.DragMove):
            _v0, _v3, _ = self._evaluate(event.mimeData())
            if _v0 or _v3:
                event.acceptProposedAction()
                self._set_active(True)
            else:
                event.ignore()
                self._set_active(False)
            return True
        if _v1 == QEvent.Type.DragLeave:
            self._set_active(False)
            return True
        if _v1 == QEvent.Type.Drop:
            _v0, _v3, _v5 = self._evaluate(event.mimeData())
            self._set_active(False)
            if _v0 or _v3:
                event.acceptProposedAction()
                self.on_drop(_v0, _v3, event)
            else:
                event.ignore()
            if _v5 and self.on_reject is not None:
                _v2 = [f'{Path(_v4).name or _v4}：{_v6}' for _v4, _v6 in _v5]
                self.on_reject('以下拖入内容未接受：\n' + '\n'.join(_v2))
            return True
        return super().eventFilter(obj, event)

def enable_drop(widget: QWidget, kinds: set[str], on_drop, extensions: set[str] | None=None, hint: str='松开添加', on_reject=None, viewport: bool=False) -> DropFilter:
    _v0 = DropFilter(widget, kinds, on_drop, extensions=extensions, hint=hint, on_reject=on_reject)
    _v2 = widget.viewport() if viewport and hasattr(widget, 'viewport') else widget
    _v2.installEventFilter(_v0)
    if _v2 is not widget:
        widget.setAcceptDrops(True)
        _v2.setAcceptDrops(True)
    _v1 = getattr(widget, '_drop_filters', None)
    if _v1 is None:
        _v1 = []
        widget._drop_filters = _v1
    _v1.append(_v0)
    return _v0
