#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import logging
_log = logging.getLogger('flow_studio.themes')
PALETTES: dict[str, dict] = {'pastel': dict(name='粉彩粉', dark=False, bg='#fff5f8', surface='#ffffff', text='#5a3d4a', muted='#75505f', border='#f3c6d3', accent='#c2185b', accent_hover='#ad1457', accent_text='#ffffff', tab_bg='#ffe3ec', alt_row='#fff0f5', selected_bg='#f8bbd0', selected_text='#6d213c', header_bg='#ffe3ec', disabled_bg='#f0e0e6', disabled_text='#8a5f6f', ok='#2e7d32', warn='#bf360c', bad='#c62828', alert_bg='#fdecea', highlight_bg='#fff59d', highlight_text='#4e342e'), 'lavender': dict(name='淡紫', dark=False, bg='#f4f1fa', surface='#ffffff', text='#463d5a', muted='#655a80', border='#d1c4e9', accent='#6a3fb5', accent_hover='#5e35a8', accent_text='#ffffff', tab_bg='#e8e0f5', alt_row='#f1ebfa', selected_bg='#d1c4e9', selected_text='#3d2b5c', header_bg='#e8e0f5', disabled_bg='#e6e1f0', disabled_text='#6f6390', ok='#2e7d32', warn='#bf360c', bad='#c62828', alert_bg='#fdecea', highlight_bg='#fff59d', highlight_text='#4e342e'), 'mint': dict(name='清新薄荷', dark=False, bg='#effaf6', surface='#ffffff', text='#23423a', muted='#49665e', border='#b2dfdb', accent='#00796b', accent_hover='#00695c', accent_text='#ffffff', tab_bg='#d7f0e9', alt_row='#e8f6f1', selected_bg='#b2dfdb', selected_text='#173f37', header_bg='#d7f0e9', disabled_bg='#dcebe6', disabled_text='#5f7a72', ok='#2e7d32', warn='#bf360c', bad='#c62828', alert_bg='#fdecea', highlight_bg='#fff59d', highlight_text='#4e342e'), 'sunset': dict(name='暖阳橙', dark=False, bg='#fff7ed', surface='#ffffff', text='#54381e', muted='#7d5f3d', border='#f5cfa8', accent='#bf4d00', accent_hover='#a84300', accent_text='#ffffff', tab_bg='#ffe8cf', alt_row='#fdf0e0', selected_bg='#ffcc80', selected_text='#5d3410', header_bg='#ffe8cf', disabled_bg='#f0e2d2', disabled_text='#85684c', ok='#2e7d32', warn='#bf360c', bad='#c62828', alert_bg='#fdecea', highlight_bg='#fff59d', highlight_text='#4e342e'), 'sakura': dict(name='樱花粉', dark=False, bg='#fff0f4', surface='#ffffff', text='#66263d', muted='#85505f', border='#f4a9c0', accent='#c2185b', accent_hover='#ad1457', accent_text='#ffffff', tab_bg='#ffd9e5', alt_row='#ffe9f0', selected_bg='#f8a5c2', selected_text='#5c1030', header_bg='#ffd9e5', disabled_bg='#f3dde4', disabled_text='#8f5a6b', ok='#2e7d32', warn='#bf360c', bad='#b71c1c', alert_bg='#fdecea', highlight_bg='#fff59d', highlight_text='#4e342e'), 'matcha': dict(name='抹茶绿', dark=False, bg='#f4f8ee', surface='#ffffff', text='#37451f', muted='#57683f', border='#c5d9a4', accent='#4e7a28', accent_hover='#426823', accent_text='#ffffff', tab_bg='#e3efcd', alt_row='#eef5e0', selected_bg='#c5d9a4', selected_text='#2f4213', header_bg='#e3efcd', disabled_bg='#e0e8d2', disabled_text='#65754e', ok='#2e7d32', warn='#bf360c', bad='#c62828', alert_bg='#fdecea', highlight_bg='#fff59d', highlight_text='#4e342e'), 'graphite': dict(name='极简灰白', dark=False, bg='#f5f5f5', surface='#ffffff', text='#2b2b2b', muted='#5f5f5f', border='#d6d6d6', accent='#455a64', accent_hover='#37474f', accent_text='#ffffff', tab_bg='#e8e8e8', alt_row='#f2f2f2', selected_bg='#cfd8dc', selected_text='#263238', header_bg='#e8e8e8', disabled_bg='#e6e6e6', disabled_text='#6e6e6e', ok='#2e7d32', warn='#bf360c', bad='#c62828', alert_bg='#fdecea', highlight_bg='#fff59d', highlight_text='#4e342e'), 'deepsea': dict(name='深海蓝', dark=True, bg='#0d1b2a', surface='#16283c', text='#dbe9f5', muted='#8fb0c9', border='#2c4a66', accent='#64b5f6', accent_hover='#90caf9', accent_text='#0d1b2a', tab_bg='#1b324a', alt_row='#132539', selected_bg='#1e4d7a', selected_text='#eaf5ff', header_bg='#1b324a', disabled_bg='#1c2f42', disabled_text='#8fb0c9', ok='#81c784', warn='#ffb74d', bad='#ff8a80', alert_bg='#3d1f24', highlight_bg='#5d4037', highlight_text='#ffe082'), 'starry': dict(name='星空黑', dark=True, bg='#121218', surface='#1d1d27', text='#e6e6f0', muted='#9a9ab0', border='#34344a', accent='#b3a6f5', accent_hover='#c5baf7', accent_text='#1a1430', tab_bg='#232333', alt_row='#191924', selected_bg='#3a3466', selected_text='#f2f0ff', header_bg='#232333', disabled_bg='#22222e', disabled_text='#9a9ab0', ok='#81c784', warn='#ffb74d', bad='#ff8a80', alert_bg='#3a2027', highlight_bg='#5d4037', highlight_text='#ffe082'), 'eyecare': dict(name='护眼暖米', dark=False, bg='#edccc7', surface='#f7e3de', text='#4a3428', muted='#6b4a3a', border='#d8afa3', accent='#7f3f24', accent_hover='#6e351e', accent_text='#ffffff', tab_bg='#e3b8ae', alt_row='#f3d9d3', selected_bg='#d99f92', selected_text='#3d2718', header_bg='#e3b8ae', disabled_bg='#e8d5d0', disabled_text='#7a5c4e', ok='#33691e', warn='#bf360c', bad='#b71c1c', alert_bg='#f6d5cf', highlight_bg='#fff59d', highlight_text='#4e342e'), 'trueblack': dict(name='纯正暗黑', dark=True, bg='#0a0a0a', surface='#161616', text='#f5f5f5', muted='#b0b0b0', border='#333333', accent='#90caf9', accent_hover='#bbdefb', accent_text='#0a0a0a', tab_bg='#1f1f1f', alt_row='#111111', selected_bg='#263238', selected_text='#ffffff', header_bg='#1f1f1f', disabled_bg='#1c1c1c', disabled_text='#8a8a8a', ok='#81c784', warn='#ffb74d', bad='#ff8a80', alert_bg='#33181c', highlight_bg='#5d4037', highlight_text='#ffe082')}
STATUS_COLORS = {False: {'idle': '#9e9e9e', 'busy': '#2e9e5b', 'cooldown': '#3d7bd9', 'rate_limited': '#e67e22', 'error': '#c62828', 'logged_out': '#7e57c2', 'unusable': '#616161'}, True: {'idle': '#9e9e9e', 'busy': '#4cc38a', 'cooldown': '#6ab0f5', 'rate_limited': '#ffa726', 'error': '#ef5350', 'logged_out': '#b39ddb', 'unusable': '#8a8a8a'}}
BREATH_COLORS = {False: ('#2e9e5b', '#a5d6b8'), True: ('#4cc38a', '#1e4d33')}
_QSS_TEMPLATE = '\nQWidget {{ background: {bg}; color: {text};\n  font-family: "{font_family}", "Microsoft YaHei", sans-serif;\n  font-size: {font_size}pt; }}\nQTabWidget::pane {{ border: 1px solid {border}; border-radius: 8px;\n  background: {surface}; }}\nQTabBar::tab {{ background: {tab_bg}; padding: 7px 16px;\n  border-radius: 8px 8px 0 0; margin-right: 3px; }}\nQTabBar::tab:selected {{ background: {surface}; color: {accent};\n  font-weight: bold; }}\nQPushButton {{ background: {accent}; border: none; border-radius: 8px;\n  padding: 6px 14px; color: {accent_text}; }}\nQPushButton:hover {{ background: {accent_hover}; }}\nQPushButton:disabled {{ background: {disabled_bg}; color: {disabled_text}; }}\nQPushButton[variant="primary"] {{ font-weight: bold;\n  padding: 8px 26px; }}\nQPushButton[variant="secondary"] {{ background: {surface};\n  border: 1px solid {border}; color: {text}; }}\nQPushButton[variant="secondary"]:hover {{ background: {tab_bg};\n  border-color: {accent}; color: {accent}; }}\nQPushButton[variant="secondary"]:disabled {{\n  background: {disabled_bg}; color: {disabled_text};\n  border-color: {border}; }}\nQFrame#sectionDivider {{ background: {border}; border: none;\n  max-height: 1px; }}\nQToolButton {{ background: transparent; border-radius: 6px; padding: 3px; }}\nQToolButton:hover {{ background: {tab_bg}; }}\nQLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{\n  background: {surface}; border: 1px solid {border};\n  border-radius: 6px; padding: 4px 8px; }}\nQComboBox QAbstractItemView {{ background: {surface}; color: {text};\n  selection-background-color: {selected_bg};\n  selection-color: {selected_text}; }}\nQTableWidget {{ background: {surface}; alternate-background-color: {alt_row};\n  gridline-color: {border}; border: 1px solid {border};\n  border-radius: 8px; }}\nQTableWidget::item:selected {{ background: {selected_bg};\n  color: {selected_text}; }}\nQFrame#workerCard {{ background: {surface}; border: 1px solid {border};\n  border-radius: 10px; }}\nQFrame#workerCard:hover {{ border: 1px solid {accent}; }}\nQFrame#alertStrip {{ background: {alert_bg}; border: 1px solid {bad};\n  border-radius: 8px; }}\nQFrame#captchaStrip {{ background: {alert_bg};\n  border: 1px solid {bad}; border-radius: 8px; }}\nQFrame#captchaStrip QLabel {{ color: {bad}; }}\nQFrame#summaryBar {{ background: {surface}; border: 1px solid {border};\n  border-radius: 8px; }}\nQHeaderView::section {{ background: {header_bg}; border: none;\n  padding: 5px; font-weight: bold; color: {text}; }}\nQProgressBar {{ border: 1px solid {border}; border-radius: 6px;\n  text-align: center; background: {surface}; }}\nQProgressBar::chunk {{ background: {accent}; border-radius: 5px; }}\nQGroupBox {{ border: 1px solid {border}; border-radius: 8px;\n  margin-top: 10px; padding-top: 8px; font-weight: bold; }}\nQGroupBox::title {{ subcontrol-origin: margin; left: 10px;\n  color: {accent}; }}\nQScrollArea {{ border: none; background: transparent; }}\nQScrollBar:vertical {{ background: transparent; width: 12px; margin: 0px;\n  border: none; }}\nQScrollBar::handle:vertical {{ background: {muted}; border-radius: 5px;\n  min-height: 30px; margin: 1px; }}\nQScrollBar::handle:vertical:hover, QScrollBar::handle:vertical:pressed {{\n  background: {accent}; }}\nQScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{\n  height: 0px; width: 0px; border: none; background: none; }}\nQScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{\n  background: none; }}\nQScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0px;\n  border: none; }}\nQScrollBar::handle:horizontal {{ background: {muted};\n  border-radius: 5px; min-width: 30px; margin: 1px; }}\nQScrollBar::handle:horizontal:hover, QScrollBar::handle:horizontal:pressed {{\n  background: {accent}; }}\nQScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{\n  width: 0px; height: 0px; border: none; background: none; }}\nQScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{\n  background: none; }}\nQLabel#statusOk {{ color: {ok}; }}\nQLabel#statusWarn {{ color: {warn}; }}\nQLabel#statusBad {{ color: {bad}; }}\nQLabel#muted {{ color: {muted}; }}\nQLabel#hint {{ color: {muted}; }}\nQDialog {{ background: {bg}; }}\nQMenu {{ background: {surface}; color: {text};\n  border: 1px solid {border}; }}\nQMenu::item:selected {{ background: {selected_bg};\n  color: {selected_text}; }}\nQRadioButton, QCheckBox {{ spacing: 7px; }}\nQRadioButton::indicator {{ width: 16px; height: 16px;\n  border: 2px solid {muted}; border-radius: 10px;\n  background: {surface}; }}\nQRadioButton::indicator:checked {{ background: {accent};\n  border: 2px solid {accent}; }}\nQRadioButton::indicator:hover, QCheckBox::indicator:hover {{\n  border-color: {accent}; }}\nQRadioButton:checked, QCheckBox:checked {{ color: {accent};\n  font-weight: bold; }}\nQCheckBox::indicator {{ width: 16px; height: 16px;\n  border: 2px solid {muted}; border-radius: 4px;\n  background: {surface}; }}\nQCheckBox::indicator:checked {{ background: {accent};\n  border: 2px solid {accent}; }}\nQCheckBox::indicator:indeterminate {{ background: {accent_hover};\n  border: 2px solid {accent_hover}; }}\nQMenu::indicator:checked {{ background: {accent};\n  border-radius: 3px; }}\n'

def palette(theme_id: str) -> dict:
    return PALETTES[resolve_theme(theme_id)]

def theme_qss(theme_id: str, font_family: str='', font_size: int=10) -> str:
    _v0 = dict(palette(theme_id))
    _v0['font_family'] = font_family or 'Microsoft YaHei'
    _v0['font_size'] = max(8, min(20, int(font_size or 10)))
    return _QSS_TEMPLATE.format(**_v0)

def status_color(theme_id: str, status: str) -> str:
    return STATUS_COLORS[palette(theme_id)['dark']].get(status, '#9e9e9e')

def breath_colors(theme_id: str) -> tuple[str, str]:
    return BREATH_COLORS[palette(theme_id)['dark']]

def theme_options() -> list[tuple[str, str]]:
    return [(_v1, _v0['name']) for _v1, _v0 in PALETTES.items()] + [('system', '跟随系统深色')]

def _luminance(hex_color: str) -> float:
    _v1 = [int(hex_color[_v2:_v2 + 2], 16) / 255 for _v2 in (1, 3, 5)]
    _v3 = [_v0 / 12.92 if _v0 <= 0.03928 else ((_v0 + 0.055) / 1.055) ** 2.4 for _v0 in _v1]
    return 0.2126 * _v3[0] + 0.7152 * _v3[1] + 0.0722 * _v3[2]

def contrast_ratio(fg: str, bg: str) -> float:
    _v1, _v2 = (_luminance(fg), _luminance(bg))
    _v0, _v3 = (max(_v1, _v2), min(_v1, _v2))
    return (_v0 + 0.05) / (_v3 + 0.05)
CONTRAST_PAIRS = [('text', 'bg', 4.5), ('text', 'surface', 4.5), ('muted', 'bg', 4.5), ('muted', 'surface', 4.5), ('accent_text', 'accent', 4.5), ('accent_text', 'accent_hover', 4.5), ('selected_text', 'selected_bg', 4.5), ('highlight_text', 'highlight_bg', 4.5), ('text', 'tab_bg', 4.5), ('accent', 'surface', 4.5), ('accent', 'bg', 4.5), ('ok', 'surface', 4.5), ('warn', 'surface', 4.5), ('bad', 'surface', 4.5), ('text', 'alt_row', 4.5), ('text', 'header_bg', 4.5), ('disabled_text', 'disabled_bg', 3.0)]

def contrast_audit(theme_id: str) -> list[tuple[str, str, float, float]]:
    _v3 = palette(theme_id)
    return [(_v1, _v0, contrast_ratio(_v3[_v1], _v3[_v0]), _v2) for _v1, _v0, _v2 in CONTRAST_PAIRS if contrast_ratio(_v3[_v1], _v3[_v0]) < _v2]

def system_prefers_dark() -> bool:
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QGuiApplication
        _v0 = QGuiApplication.instance()
        if _v0 is None:
            return False
        _v2 = _v0.styleHints().colorScheme()
        if _v2 == Qt.ColorScheme.Dark:
            return True
        if _v2 == Qt.ColorScheme.Light:
            return False
        _v1 = _v0.palette().window().color()
        return _v1.lightness() < 128
    except Exception:
        _log.debug('可预期异常回退默认值（system_prefers_dark）', exc_info=True)
        return False

def resolve_theme(theme_id: str) -> str:
    if theme_id == 'system':
        return 'trueblack' if system_prefers_dark() else 'pastel'
    return theme_id if theme_id in PALETTES else 'pastel'

def apply_global_theme(theme_id: str, font_family: str='', font_size: int=10) -> str:
    _v3 = resolve_theme(theme_id)
    try:
        from PySide6.QtGui import QFont
        from PySide6.QtWidgets import QApplication
        _v0 = QApplication.instance()
        if _v0 is None:
            return _v3
        _v2 = theme_qss(_v3, font_family, font_size)
        if _v0.styleSheet() == _v2 and _v0.property('fs_theme_id') == _v3:
            return _v3
        _v1 = QFont(font_family or _v0.font().family())
        _v1.setPointSize(max(8, min(20, int(font_size or 10))))
        _v0.setFont(_v1)
        _v0.setStyleSheet(_v2)
        _v0.setProperty('fs_theme_id', _v3)
    except Exception:
        _log.debug('全局主题应用失败（无 GUI 环境）', exc_info=True)
    return _v3

def current_global_theme() -> str:
    try:
        from PySide6.QtWidgets import QApplication
        _v0 = QApplication.instance()
        if _v0 is not None:
            return str(_v0.property('fs_theme_id') or '')
    except Exception:
        _log.debug('读取全局主题失败', exc_info=True)
    return ''
THEMES = {tid: theme_qss(tid) for tid in PALETTES}
