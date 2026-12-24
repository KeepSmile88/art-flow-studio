#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import csv
import io
import uuid
from dataclasses import asdict, dataclass, field
ROW_STATES = ('草稿', '排队', '运行', '待收藏下载', '切图/QC', '待复核', '完成', '失败')
_LEDGER_STATE_MAP = {'PENDING': '排队', 'RUNNING': '运行', 'GENERATED': '待收藏下载', 'DOWNLOADED': '切图/QC', 'SPLIT': '切图/QC', 'QC_PENDING': '切图/QC', 'MANUAL_REVIEW': '待复核', 'APPROVED': '完成', 'FAILED': '失败'}

def ledger_state_to_row(state: str) -> str:
    return _LEDGER_STATE_MAP.get(state, '草稿')

@dataclass
class PromptRow:
    row_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    batch_name: str = 'batch'
    platform: str = 'flow'
    mode: str = ''
    model: str = ''
    aspect: str = '9:16'
    duration: str = ''
    resolution: str = ''
    count: str = ''
    audio: str = ''
    download_resolution: str = ''
    naming_scheme: str = ''
    ref_images: list = field(default_factory=list)
    end_image: str = ''
    prompt: str = ''
    qc_rules: str = ''
    state: str = '草稿'
    task_id: str = ''
    account_id: str = ''
    error: str = ''
    source: str = '手动'
    readonly: bool = False
    favorite: bool = False
    assigned_account_id: str = ''
    account_group: str = ''

    def to_submit_dict(self) -> dict:
        _v1 = {}
        for _v0 in ('mode', 'model', 'aspect', 'duration', 'resolution', 'count', 'audio', 'download_resolution', 'naming_scheme'):
            _v2 = getattr(self, _v0)
            if _v2:
                _v1[_v0] = _v2
        if self.favorite:
            _v1['favorite'] = True
        if self.account_group:
            _v1['account_group'] = self.account_group
        return {'platform': self.platform, 'batch_name': self.batch_name, 'prompt': self.prompt, 'ref_images': list(self.ref_images), 'end_image': self.end_image, 'settings': _v1, 'qc_rules': self.qc_rules, 'assigned_account_id': self.assigned_account_id, 'account_group': self.account_group, 'favorite': self.favorite}

    def to_draft(self) -> dict:
        _v0 = asdict(self)
        _v0.pop('readonly', None)
        return _v0

    @classmethod
    def from_draft(cls, d: dict) -> 'PromptRow':
        return cls(**{_v0: _v1 for _v0, _v1 in d.items() if _v0 in cls.__dataclass_fields__})

def prompt_summary(prompt: str, max_len: int=16) -> str:
    _v4 = prompt or ''
    if not _v4.strip():
        return '（空 Prompt，双击编辑）'
    _v2 = [_v3 for _v3 in _v4.splitlines() if _v3.strip()]
    _v1 = _v2[0].strip() if _v2 else ''
    if len(_v1) > max_len:
        _v1 = _v1[:max_len] + '…'
    _v0 = f'{len(_v4)}字'
    if len(_v2) > 1:
        _v0 = f'{len(_v2)}段·{_v0}'
    return f'{_v1}  〔{_v0}〕'
_HEADER_ALIASES = {'prompt': 'prompt', '提示词': 'prompt', '提示': 'prompt', 'platform': 'platform', '平台': 'platform', 'model': 'model', '模型': 'model', 'aspect': 'aspect', '宽高比': 'aspect', '尺寸': 'aspect', '比例': 'aspect', 'duration': 'duration', '时长': 'duration', 'mode': 'mode', '模式': 'mode', '生成模式': 'mode', 'resolution': 'resolution', '分辨率': 'resolution', 'count': 'count', '条数': 'count', '生成条数': 'count', 'audio': 'audio', '音频': 'audio', 'download_resolution': 'download_resolution', '下载分辨率': 'download_resolution', 'naming_scheme': 'naming_scheme', '命名方案': 'naming_scheme', 'ref': 'ref_images', 'ref_image': 'ref_images', '参考图': 'ref_images', '参考图片': 'ref_images', '首帧': 'ref_images', '首帧图': 'ref_images', 'end_image': 'end_image', 'end_frame': 'end_image', '尾帧': 'end_image', '尾帧图': 'end_image', '结束帧': 'end_image', 'qc': 'qc_rules', 'qc_rules': 'qc_rules', '质检': 'qc_rules', '质检规则': 'qc_rules', 'qc规则': 'qc_rules', 'batch': 'batch_name', 'batch_name': 'batch_name', '批次': 'batch_name', '批次名': 'batch_name', 'group': 'account_group', 'account_group': 'account_group', '分组': 'account_group', '账号分组': 'account_group', '浏览器分组': 'account_group', 'favorite': 'favorite', '收藏': 'favorite', '星标': 'favorite'}
_POSITIONAL = ['prompt', 'platform', 'model', 'aspect', 'ref_images', 'qc_rules', 'batch_name', 'end_image']

def _is_header(row: list[str]) -> dict[int, str] | None:
    _v3 = {}
    for _v1, _v0 in enumerate(row):
        _v2 = _HEADER_ALIASES.get(_v0.strip().lower())
        if _v2:
            _v3[_v1] = _v2
    if 'prompt' in _v3.values() and len(_v3) >= 2:
        return _v3
    return None

def rows_from_matrix(matrix: list[list[str]], defaults: dict | None=None, source: str='剪贴板') -> list[PromptRow]:
    defaults = defaults or {}
    matrix = [_v7 for _v7 in matrix if any((c.strip() for c in _v7))]
    if not matrix:
        return []
    _v3 = _is_header(matrix[0])
    if _v3 is not None:
        matrix = matrix[1:]
    _v4: list[PromptRow] = []
    for _v0 in matrix:
        _v10: dict[str, str] = {}
        if _v3 is not None:
            for _v1, _v2 in _v3.items():
                if _v1 < len(_v0):
                    _v10[_v2] = _v0[_v1]
        else:
            for _v1, _v2 in enumerate(_POSITIONAL):
                if _v1 < len(_v0):
                    _v10[_v2] = _v0[_v1]
        _v6 = _v10.get('prompt', '')
        if not _v6.strip():
            continue
        _v8 = _v10.get('ref_images', '')
        _v9 = [_v5.strip() for _v5 in _v8.replace(';', '\n').splitlines() if _v5.strip()] if _v8.strip() else []
        _v4.append(PromptRow(batch_name=(_v10.get('batch_name') or '').strip() or defaults.get('batch_name', 'batch'), platform=(_v10.get('platform') or '').strip().lower() or defaults.get('platform', 'flow'), account_group=(_v10.get('account_group') or '').strip() or defaults.get('account_group', ''), model=(_v10.get('model') or '').strip() or defaults.get('model', ''), aspect=(_v10.get('aspect') or '').strip() or defaults.get('aspect', '9:16'), duration=(_v10.get('duration') or '').strip() or defaults.get('duration', ''), mode=(_v10.get('mode') or '').strip() or defaults.get('mode', ''), resolution=(_v10.get('resolution') or '').strip() or defaults.get('resolution', ''), count=(_v10.get('count') or '').strip() or defaults.get('count', ''), audio=(_v10.get('audio') or '').strip() or defaults.get('audio', ''), download_resolution=(_v10.get('download_resolution') or '').strip().lower() or defaults.get('download_resolution', ''), naming_scheme=(_v10.get('naming_scheme') or '').strip() or defaults.get('naming_scheme', ''), ref_images=_v9 or list(defaults.get('ref_images') or []), end_image=(_v10.get('end_image') or '').strip() or defaults.get('end_image', ''), favorite=str(_v10.get('favorite') or '').strip().lower() in ('1', 'true', 'yes', '是', '★', '收藏'), prompt=_v6, qc_rules=(_v10.get('qc_rules') or '').strip() or defaults.get('qc_rules', ''), source=source))
    return _v4

def parse_tsv(text: str, defaults: dict | None=None) -> list[PromptRow]:
    if not text or not text.strip():
        return []
    _v0 = list(csv.reader(io.StringIO(text), delimiter='\t'))
    return rows_from_matrix(_v0, defaults, source='剪贴板')

def filter_rows(rows: list[PromptRow], state: str='', keyword: str='', favorites_only: bool=False, account_group: str='') -> list[PromptRow]:
    _v1 = keyword.strip().lower()
    _v0 = str(account_group or '').strip()
    _v2 = []
    for _v3 in rows:
        if favorites_only and (not _v3.favorite):
            continue
        if state and _v3.state != state:
            continue
        if _v0:
            _v4 = str(getattr(_v3, 'account_group', '') or '').strip()
            if _v0 == '__ungrouped__':
                if _v4:
                    continue
            elif _v4 != _v0:
                continue
        if _v1 and _v1 not in (_v3.prompt + _v3.batch_name + _v3.platform + getattr(_v3, 'account_group', '') + _v3.model + _v3.error).lower():
            continue
        _v2.append(_v3)
    return _v2
import json as _json
import re as _re
_BANNER_HEAD_RE = _re.compile('^\\s*(?:={2,}\\s*(?:GENERATED[\\s_]+IMAGE[\\s_]+PROMPTS|IMAGE[\\s_]+PROMPTS|PROMPTS)(?:\\s*\\(\\d+\\))?\\s*={2,}|\\[(?:GENERATED[\\s_]+IMAGE[\\s_]+PROMPTS|IMAGE_PROMPTS|PROMPTS)(?:\\s*\\(\\d+\\))?\\])\\s*', _re.IGNORECASE)
_POST_COPY_SECTION_RE = _re.compile('(?:^|\\n)\\s*={2,}\\s*([A-Z0-9_\\-\\s\\(\\)]+?)\\s*={2,}\\s*(?:\\n|$)', _re.IGNORECASE)
_PURE_BANNER_LINE_RE = _re.compile('^\\s*(?:={2,}\\s*[^=\\n]{1,80}\\s*={2,}|\\[[A-Z0-9_\\-\\s\\(\\)]{2,48}\\])\\s*$', _re.IGNORECASE)
_PASTE_CODE_BLOCK_RE = _re.compile('```([a-zA-Z0-9_+\\- ]{0,24})\\r?\\n([\\s\\S]*?)```')
_PASTE_CODE_CHROME_RE = _re.compile('^\\s*(?:Plain\\s*text|plaintext|Copy\\s*code|复制代码|复制完整生成词|复制提示词|Copy\\s+(?:full\\s+|complete\\s+)?prompt|Enable\\s*word\\s*wrap|\\[\\[AFS_PROMPT_BODY_START\\]\\])\\s*$', _re.IGNORECASE)
_PASTE_GROUP_ITEM_HEAD_RE = _re.compile('^\\s*(?:(?:#{1,4}\\s*)?第\\s*\\d{1,3}\\s*[组套张镜幕篇幅]\\s*(?:[|｜:：·\\-—]\\s*\\S.*)?|(?:#{1,4}\\s*)?0?\\d{1,2}\\s*[|｜]\\s*\\S.*|#{1,4}\\s*0?\\d{1,2}\\s*[·:：\\-—]\\s*\\S.*|(?:#{1,4}\\s*)?(?:Group|Set|Shot|Prompt)\\s*#?\\d{1,3}\\s*[|｜:：·\\-—]\\s*\\S.*)\\s*$', _re.IGNORECASE)
_PASTE_TOP_CHAPTER_RE = _re.compile('^\\s*(?:(?:#{1,3}\\s*)?[一二三四五六七八九十]{1,3}、\\s*(.+)|#\\s+(?!#)(.+))\\s*$')
_PASTE_MAIN_KW_RE = _re.compile('生成词|提示词|生图词|生图\\s*prompt|完整\\s*prompt|image\\s*prompts?', _re.IGNORECASE)
_PASTE_META_LINE_RE = _re.compile('^\\s*(?:\\*{1,2})?(?:核心记忆点|记忆点|人物亮点|视觉亮点|设计亮点|设计思路|翻版要点|适合主题|人物设定|核心设定|配色方案|推荐理由|风格定位)\\s*(?:\\*{1,2})?\\s*[:：]')
_PASTE_GROUP_DIVIDER_RE = _re.compile('^\\s*(?:={3,}|-{3,}|(?:#{1,6}\\s*)?第\\s*\\d{1,3}\\s*[组套张镜幕篇幅]\\s*(?:[|｜:：\\-—·].*)?|#{1,6}\\s*(?:Group|Set|Shot)\\s*#?\\d{1,3}\\s*(?:[|｜:：\\-—·].*)?|(?:Group|Set|Shot)\\s*#?\\d{1,3}\\s*[|｜:：\\-—·]\\s*\\S.*)\\s*$', _re.IGNORECASE)
_PASTE_MODULE_HEAD_RE = _re.compile('^\\s*(?:#{1,4}\\s*)?(?:(\\d{1,2})\\s*[\\.、\\)]\\s*)?【([^】\\n]{2,48})】')

def _extract_fenced_paste_blocks(text: str) -> list[str]:
    _v0: list[str] = []
    for _v5 in _PASTE_CODE_BLOCK_RE.finditer(text):
        _v2 = (_v5.group(1) or '').strip().lower()
        if _v2 in ('json', 'yaml', 'yml', 'toml', 'bash', 'sh', 'python', 'js'):
            continue
        _v3 = [_v4 for _v4 in (_v5.group(2) or '').splitlines() if not _PASTE_CODE_CHROME_RE.match(_v4.strip())]
        _v1 = _clean_single_pasted_prompt('\n'.join(_v3).strip())
        if _v1:
            _v0.append(_v1)
    return _v0

def _extract_grouped_paste_prompts(text: str) -> list[str]:
    _v11 = text.splitlines()
    _v22: list[tuple[int, str]] = []
    for _v8, _v12 in enumerate(_v11):
        _v19 = _v12.strip()
        if not _v19 or _PASTE_GROUP_ITEM_HEAD_RE.match(_v19):
            continue
        _v14 = _PASTE_TOP_CHAPTER_RE.match(_v19)
        if _v14 is not None:
            _v22.append((_v8, (_v14.group(1) or _v14.group(2) or '').strip()))
    _v18 = _v11
    for _v3, (_v13, _v23) in enumerate(_v22):
        if _PASTE_MAIN_KW_RE.search(_v23):
            _v5 = _v22[_v3 + 1][0] if _v3 + 1 < len(_v22) else len(_v11)
            _v18 = _v11[_v13 + 1:_v5]
            break
    _v20: list[int] = []
    _v21 = len(_v18)
    _v9 = False
    for _v8, _v12 in enumerate(_v18):
        _v19 = _v12.strip()
        if _v19.startswith('```'):
            _v9 = not _v9
            continue
        if _v9 or not _v19:
            continue
        if _PASTE_GROUP_ITEM_HEAD_RE.match(_v19):
            _v20.append(_v8)
            continue
        if _v20 and _PASTE_TOP_CHAPTER_RE.match(_v19):
            _v21 = _v8
            break
    if not _v20:
        return []
    _v15: list[str] = []
    for _v7, _v17 in enumerate(_v20):
        if _v17 >= _v21:
            break
        _v4 = min(_v20[_v7 + 1], _v21) if _v7 + 1 < len(_v20) else _v21
        _v0 = '\n'.join(_v18[_v17 + 1:_v4]).strip()
        if '```' in _v0:
            _v6 = _extract_fenced_paste_blocks(_v0)
            if _v6:
                _v15.extend(_v6)
                continue
        if '[[AFS_PROMPT_BODY_START]]' in _v0:
            _v0 = _v0.split('[[AFS_PROMPT_BODY_START]]')[-1].strip()
        _v10: list[str] = []
        _v2 = 0
        for _v16 in _v0.splitlines():
            st_l = _v16.strip()
            if not st_l:
                if _v10 and _v10[-1] != '':
                    _v10.append('')
                continue
            if _re.fullmatch('-{3,}|={3,}', st_l):
                if _v2 >= 80:
                    break
                continue
            if _PASTE_CODE_CHROME_RE.match(st_l) or _PASTE_META_LINE_RE.match(st_l):
                continue
            if _v2 == 0 and len(st_l) <= 8 and (not any((p in st_l for p in '，。,.：:'))):
                continue
            _v10.append(st_l)
            _v2 += len(st_l)
        _v1 = _clean_single_pasted_prompt(_re.sub('\\n{3,}', '\n\n', '\n'.join(_v10).strip()))
        if len(_v1) >= 80:
            _v15.append(_v1)
    return _v15

def _extract_structured_paste_prompts(text: str) -> list[str]:
    _v1 = _extract_grouped_paste_prompts(text)
    if _v1:
        return _v1
    if '```' in text:
        _v0 = _extract_fenced_paste_blocks(text)
        if _v0:
            return _v0
    _v6 = text.splitlines()
    _v5 = [_v3 for _v3 in _v6 if _PASTE_MODULE_HEAD_RE.match(_v3)]
    _v2 = '【生图执行协议' in text
    if len(_v5) < 3 and (not _v2):
        return []
    collected: list[str] = []
    cur: list[str] = []
    cur_mods = 0

    def _flush() -> None:
        nonlocal cur, cur_mods
        _v0 = _clean_single_pasted_prompt('\n'.join(cur).strip())
        if _v0 and (cur_mods >= 2 or _v0.startswith('【生图执行协议')):
            collected.append(_v0)
        cur = []
        cur_mods = 0
    for _v3 in _v6:
        _v7 = _v3.strip()
        if not _v7:
            if cur:
                cur.append('')
            continue
        if _v7.startswith('```') or _PASTE_CODE_CHROME_RE.match(_v7):
            continue
        if _PASTE_GROUP_DIVIDER_RE.match(_v7):
            _flush()
            continue
        if _v7.startswith('【生图执行协议'):
            if cur_mods >= 2 or (cur and any((x.strip() for x in cur))):
                _flush()
            cur.append(_v7)
            continue
        _v4 = _PASTE_MODULE_HEAD_RE.match(_v7)
        if _v4 is not None:
            if _v4.group(1) == '1' and cur_mods >= 3:
                _flush()
            cur.append(_v7)
            cur_mods += 1
            continue
        cur.append(_v7)
    _flush()
    return collected

def _clean_single_pasted_prompt(text: str) -> str:
    _v0 = (text or '').strip('\n')
    if not _v0.strip() or _PURE_BANNER_LINE_RE.match(_v0.strip()):
        return ''
    _v0 = _BANNER_HEAD_RE.sub('', _v0).strip('\n')
    if not _v0.strip() or _PURE_BANNER_LINE_RE.match(_v0.strip()):
        return ''
    return _v0

def _extract_prompts_from_post_copy(text: str) -> list[str] | None:
    _v7 = list(_POST_COPY_SECTION_RE.finditer(text))
    if not _v7:
        return None
    _v10 = ''
    for _v5, _v6 in enumerate(_v7):
        _v11 = _re.sub('\\s+', ' ', _v6.group(1).strip().upper())
        if 'IMAGE PROMPT' in _v11 or _v11.startswith('PROMPTS'):
            _v12 = _v6.end()
            _v4 = _v7[_v5 + 1].start() if _v5 + 1 < len(_v7) else len(text)
            _v10 = text[_v12:_v4].strip()
            break
    if not _v10:
        return []
    _v8 = _re.split('(?:^|\\n)\\s*\\d+[\\.\\)、]\\s+', '\n' + _v10)
    _v2 = [_v0.strip() for _v0 in _v8 if _v0.strip()]
    if not _v2:
        _v2 = [_v10]
    _v9: list[str] = []
    for _v1 in _v2:
        _v3 = _clean_single_pasted_prompt(_v1)
        if _v3:
            _v9.append(_v3)
    return _v9

def _row_from_prompt(prompt: str, defaults: dict, source: str) -> PromptRow:
    return PromptRow(batch_name=defaults.get('batch_name', 'batch'), platform=defaults.get('platform', 'flow'), account_group=defaults.get('account_group', ''), model=defaults.get('model', ''), aspect=defaults.get('aspect', '9:16'), duration=defaults.get('duration', ''), mode=defaults.get('mode', ''), resolution=defaults.get('resolution', ''), count=defaults.get('count', ''), audio=defaults.get('audio', ''), download_resolution=defaults.get('download_resolution', ''), naming_scheme=defaults.get('naming_scheme', ''), ref_images=list(defaults.get('ref_images') or []), end_image=defaults.get('end_image', ''), qc_rules=defaults.get('qc_rules', ''), prompt=prompt, source=source)

def _parse_json_paste(text: str, defaults: dict):
    _v6 = text.strip()
    if not (_v6.startswith('[') or _v6.startswith('{')):
        return None
    try:
        _v0 = _json.loads(_v6)
    except ValueError:
        return None
    if isinstance(_v0, dict):
        _v0 = _v0.get('prompts') or _v0.get('rows') or [_v0]
    if not isinstance(_v0, list) or not _v0:
        return None
    _v5 = []
    for _v1 in _v0:
        if isinstance(_v1, str):
            if _v1.strip():
                _v5.append(_row_from_prompt(_v1, defaults, '剪贴板'))
        elif isinstance(_v1, dict):
            _v4 = str(_v1.get('prompt') or _v1.get('提示词') or '')
            if not _v4.strip():
                continue
            _v3 = dict(defaults)
            for _v2 in ('batch_name', 'platform', 'account_group', 'model', 'aspect', 'duration', 'mode', 'resolution', 'count', 'audio', 'download_resolution', 'naming_scheme', 'end_image', 'qc_rules'):
                if _v1.get(_v2):
                    _v3[_v2] = str(_v1[_v2])
            if _v1.get('ref_images'):
                _v3['ref_images'] = list(_v1['ref_images'])
            _v5.append(_row_from_prompt(_v4, _v3, '剪贴板'))
    return _v5 or None

def parse_paste(text: str, defaults: dict | None=None):
    defaults = defaults or {}
    if not text or not text.strip():
        return ([], 'empty')
    _v6 = _parse_json_paste(text, defaults)
    if _v6:
        return (_v6, 'json')
    if '\t' in text:
        _v6 = parse_tsv(text, defaults)
        if _v6:
            return (_v6, 'tsv')
    _v5 = _extract_prompts_from_post_copy(text)
    if _v5 is not None:
        if not _v5:
            return ([], 'empty')
        _v3 = 'groups' if len(_v5) > 1 else 'single'
        return ([_row_from_prompt(_v4, defaults, '剪贴板') for _v4 in _v5], _v3)
    if '```' in text or '【生图执行协议' in text or _re.search('(?:^|\\n)\\s*(?:#{1,6}\\s*)?(?:第\\s*\\d{1,3}\\s*[组套张镜幕篇幅]|0?\\d{1,2}\\s*[|｜]\\s*\\S|\\d{1,2}\\s*[\\.、\\)]\\s*【)', text):
        _v7 = _extract_structured_paste_prompts(text)
        if _v7:
            _v3 = 'groups' if len(_v7) > 1 else 'single'
            return ([_row_from_prompt(_v4, defaults, '剪贴板') for _v4 in _v7], _v3)
    _v2 = [_v0 for _v1 in _re.split('\\n[ \\t]*\\n+', text) if _v1.strip() and (_v0 := _clean_single_pasted_prompt(_v1))]
    if not _v2:
        return ([], 'empty')
    if len(_v2) > 1:
        return ([_row_from_prompt(_v1, defaults, '剪贴板') for _v1 in _v2], 'groups')
    return ([_row_from_prompt(_v2[0], defaults, '剪贴板')], 'single')
