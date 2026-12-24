#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
from flow_studio.common.app_meta import APP_NAME
EXPECTED_KEYS = frozenset({'prompt_input', 'generate_button'})
CONDITIONAL_REASONS = {'upload_button': '上传入口可能要进入项目/点添加后才出现', 'file_input': '文件框常在点上传后才挂载', 'result_image': '生成完成后才有结果图', 'result_video': '生成完成后才有结果视频', 'download_button': '有结果后才出现下载', 'upscale_button': '有结果后才出现 Upscale', 'loading_indicator': '生成中才出现', 'progress_indicator': '排队/生成中才出现', 'login_indicator': '已登录时本就不应出现', 'points_text': '积分读数位置随页面状态变化，读不到不等于失效', 'offpeak_text': '错峰提示只在错峰时段/账号出现', 'favorite_button': '有结果后才出现收藏星标', 'end_image_button': '尾帧入口可能要先选首尾帧模式才出现', 'end_image_input': '尾帧文件框常在点尾帧入口后才挂载', 'avatar_button': '头像入口位置随页面状态变化，读不到回退台账估算', 'points_menu_text': '点数菜单要点头像后才出现'}

def conditional_reason(key: str) -> str | None:
    if key in CONDITIONAL_REASONS:
        return CONDITIONAL_REASONS[key]
    if key.startswith('anomaly_'):
        return '异常态元素，只在对应异常发生时出现'
    if key.endswith('_option'):
        return '选项元素，展开对应菜单后才出现'
    return None

def classify_missing(missing) -> tuple[list[str], list[str]]:
    _v1, _v0 = ([], [])
    for _v2 in missing or []:
        if _v2 in EXPECTED_KEYS or conditional_reason(_v2) is None:
            _v1.append(_v2)
        else:
            _v0.append(_v2)
    return (_v1, _v0)

def _counts(result: dict) -> tuple[int, int, list[str], list[str]]:
    _v4 = result.get('locator_report') or {}
    _v3 = sum((1 for h in _v4.values() if h.get('found') and h.get('index') == 0))
    _v2 = list(result.get('locator_fallback') or [])
    _v1, _v0 = classify_missing(result.get('locator_missing'))
    return (_v3, len(_v2), _v1, _v0)

def probe_summary(result: dict) -> str:
    _v5, _v1, _v0, _ = _counts(result)
    _v2 = '已登录' if result.get('logged_in') else '未登录/登录态不明'
    _v3 = result.get('points')
    _v4 = f'，积分 {_v3}' if _v3 not in (None, '') else ''
    _v6 = f'应有元素缺失 {len(_v0)} 个需校准' if _v0 else '首页应有元素齐全'
    return f'探针：{_v2}{_v4}；首选命中 {_v5}，靠兜底 {_v1}；{_v6}'

def format_probe_report(result: dict) -> str:
    _v7, _v3, _v1, _v0 = _counts(result)
    _v2 = list(result.get('locator_fallback') or [])
    _v6 = [f'{APP_NAME} 诊断探针报告', f"账号：{result.get('account', '')}", f"页面：{result.get('url', '')}", f"登录态：{('已登录' if result.get('logged_in') else '未登录/不明')}；积分：{result.get('points', '未读到')}", f'首选命中 {_v7}；靠兜底 {_v3}；应有缺失 {len(_v1)}；条件未出现 {len(_v0)}（正常）', '']
    if _v1:
        _v6.append('【应有但缺失，需按此调 config selectors】')
        _v6 += [f'- {_v4}' for _v4 in _v1]
        _v6.append('')
    else:
        _v6 += ['【结论】首页应有元素齐全，可进入最低档真实生成一条。', '']
    if _v2:
        _v6.append('【靠兜底命中，页面可能已改版，建议把生效策略提前】')
        _v6 += [f'- {_v4}' for _v4 in _v2]
        _v6.append('')
    if _v0:
        _v6.append('【条件元素未出现，当前状态正常，不用校准】')
        _v6 += [f'- {_v4}（{conditional_reason(_v4)}）' for _v4 in _v0]
        _v6.append('')
    _v8 = result.get('locator_summary') or []
    if _v8:
        _v6.append('【全部元素命中明细】')
        _v6 += [f'- {_v5}' for _v5 in _v8]
    return '\n'.join(_v6).rstrip() + '\n'
