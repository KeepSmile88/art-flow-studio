#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import re
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout
_PROFILE_PLATFORM_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (('vidu', re.compile('(?:^|[^a-z0-9])vidu(?:[^a-z0-9]|$)', re.IGNORECASE)), ('gpt', re.compile('(?:^|[^a-z0-9])(?:chatgpt|gpt)(?:[^a-z0-9]|$)', re.IGNORECASE)), ('arena', re.compile('(?:^|[^a-z0-9])(?:lmarena|arena)(?:[^a-z0-9]|$)', re.IGNORECASE)), ('claude', re.compile('(?:^|[^a-z0-9])claude(?:[^a-z0-9]|$)', re.IGNORECASE)), ('muse', re.compile('(?:^|[^a-z0-9])muse(?:[^a-z0-9]|$)', re.IGNORECASE)), ('aistudio', re.compile('(?:^|[^a-z0-9])(?:aistudio|ai\\s*studio)(?:[^a-z0-9]|$)', re.IGNORECASE)), ('gemini', re.compile('(?:^|[^a-z0-9])gemini(?:[^a-z0-9]|$)', re.IGNORECASE)), ('flow', re.compile('(?:^|[^a-z0-9])flow(?:[^a-z0-9]|$)', re.IGNORECASE)))

def infer_platform_from_profile_name(profile_name: str, valid_platforms=None) -> str:
    _v5 = str(profile_name or '').strip()
    if not _v5:
        return ''
    _v0 = {str(_v2).strip().lower() for _v2 in valid_platforms or () if _v2}
    _v1: list[str] = []
    for _v4, _v3 in _PROFILE_PLATFORM_RULES:
        if _v0 and _v4 not in _v0:
            continue
        if _v3.search(_v5) and _v4 not in _v1:
            _v1.append(_v4)
    return _v1[0] if len(_v1) == 1 else ''

def profile_display_text(profile: dict) -> str:
    _v1 = 'Default · 默认' if profile.get('is_default') else profile.get('dir', '')
    _v0 = f" · {profile['email']}" if profile.get('email') else ''
    return f"{profile.get('name', '')}\n{_v1}{_v0}"

class ChromeProfilePicker(QDialog):

    def __init__(self, profiles, parent=None):
        super().__init__(parent)
        self._init_ui(profiles, parent)

    def _init_ui(self, profiles, parent=None):
        self.setWindowTitle('选择 Chrome 配置档（可多选）')
        self.resize(460, 520)
        self._profiles = list(profiles)
        _v2 = QVBoxLayout(self)
        _v2.addWidget(QLabel('勾选要复用的配置档：登录态直接复用，每个配置档建一个复用账号。'))
        self.search = QLineEdit()
        self.search.setPlaceholderText('搜索配置档（名称或编号）…')
        self.search.setClearButtonEnabled(True)
        self.search.setToolTip('按名称/目录/邮箱过滤')
        self.search.textChanged.connect(self._filter)
        _v2.addWidget(self.search)
        self.list = QListWidget()
        self.list.setToolTip('勾选要修改/复用的配置档（支持多选）')
        for _v3 in self._profiles:
            _v1 = QListWidgetItem(profile_display_text(_v3))
            _v1.setData(Qt.ItemDataRole.UserRole, _v3)
            _v1.setFlags(_v1.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            _v1.setCheckState(Qt.CheckState.Unchecked)
            self.list.addItem(_v1)
        _v2.addWidget(self.list, stretch=1)
        self.count_label = QLabel('已选 0 个')
        _v2.addWidget(self.count_label)
        self.list.itemChanged.connect(lambda *_: self._update_count())
        _v0 = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        _v0.accepted.connect(self.accept)
        _v0.rejected.connect(self.reject)
        _v2.addWidget(_v0)

    def _filter(self, text: str) -> None:
        _v3 = text.strip().lower()
        for _v1 in range(self.list.count()):
            _v2 = self.list.item(_v1)
            profile = _v2.data(Qt.ItemDataRole.UserRole)
            _v0 = ' '.join((str(profile.get(k, '')) for k in ('name', 'dir', 'email'))).lower()
            _v2.setHidden(bool(_v3) and _v3 not in _v0)

    def _update_count(self) -> None:
        self.count_label.setText(f'已选 {len(self.selected_profiles())} 个')

    def selected_profiles(self) -> list[dict]:
        _v2 = []
        for _v0 in range(self.list.count()):
            _v1 = self.list.item(_v0)
            if _v1.checkState() == Qt.CheckState.Checked:
                _v2.append(_v1.data(Qt.ItemDataRole.UserRole))
        return _v2

    def set_checked(self, dirs) -> None:
        _v3 = set(dirs)
        for _v0 in range(self.list.count()):
            _v1 = self.list.item(_v0)
            _v2 = _v1.data(Qt.ItemDataRole.UserRole)
            _v1.setCheckState(Qt.CheckState.Checked if _v2.get('dir') in _v3 else Qt.CheckState.Unchecked)
        self._update_count()
