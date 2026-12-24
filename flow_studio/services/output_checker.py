#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import csv
import io
import shutil
from dataclasses import dataclass, field
from pathlib import Path
IN_PLACE = 'in_place'
PENDING = 'pending'
MISSING = 'missing'
ABNORMAL = 'abnormal'
STATUS_LABELS = {IN_PLACE: '已归位', PENDING: '待归位', MISSING: '缺失', ABNORMAL: '大小异常'}

@dataclass
class CheckItem:
    task_id: str
    batch_name: str
    platform: str
    expected_path: str
    status: str = MISSING
    found_path: str = ''
    size: int = -1
    note: str = ''

    @property
    def status_label(self) -> str:
        return STATUS_LABELS.get(self.status, self.status)

    def to_dict(self) -> dict:
        return {'task_id': self.task_id, 'batch_name': self.batch_name, 'platform': self.platform, 'expected_path': self.expected_path, 'status': self.status, 'status_label': self.status_label, 'found_path': self.found_path, 'size': self.size, 'note': self.note}

@dataclass
class CheckReport:
    items: list[CheckItem] = field(default_factory=list)
    tasks_total: int = 0
    tasks_without_output: int = 0

    def counts(self) -> dict[str, int]:
        _v1 = {IN_PLACE: 0, PENDING: 0, MISSING: 0, ABNORMAL: 0}
        for _v0 in self.items:
            _v1[_v0.status] = _v1.get(_v0.status, 0) + 1
        return _v1

    @property
    def completion(self) -> float:
        if not self.items:
            return 1.0
        return self.counts()[IN_PLACE] / len(self.items)

    def by_batch(self) -> dict[str, dict]:
        _v2: dict[str, dict] = {}
        for _v1 in self.items:
            _v0 = _v2.setdefault(_v1.batch_name, {'total': 0, IN_PLACE: 0, PENDING: 0, MISSING: 0, ABNORMAL: 0})
            _v0['total'] += 1
            _v0[_v1.status] = _v0.get(_v1.status, 0) + 1
        for _v0 in _v2.values():
            _v0['completion'] = _v0[IN_PLACE] / _v0['total'] if _v0['total'] else 1.0
        return _v2

    def summary_text(self) -> str:
        _v0 = self.counts()
        return f'预期产物 {len(self.items)} 个：已归位 {_v0[IN_PLACE]}、待归位 {_v0[PENDING]}、缺失 {_v0[MISSING]}、大小异常 {_v0[ABNORMAL]}；完成度 {self.completion * 100:.0f}%' + (f'；{self.tasks_without_output} 个任务尚无预期产物' if self.tasks_without_output else '')

    def to_dict(self) -> dict:
        return {'summary': self.summary_text(), 'completion': self.completion, 'counts': self.counts(), 'by_batch': self.by_batch(), 'tasks_total': self.tasks_total, 'tasks_without_output': self.tasks_without_output, 'items': [_v0.to_dict() for _v0 in self.items]}

    def to_csv_text(self) -> str:
        _v0 = io.StringIO()
        _v2 = csv.writer(_v0)
        _v2.writerow(['批次', '任务', '平台', '状态', '预期路径', '暂存找到', '大小字节', '备注'])
        for _v1 in self.items:
            _v2.writerow([_v1.batch_name, _v1.task_id, _v1.platform, _v1.status_label, _v1.expected_path, _v1.found_path, '' if _v1.size < 0 else _v1.size, _v1.note])
        return _v0.getvalue()

    def format_text(self) -> str:
        _v3 = [f'产物完整性核查报告：{self.summary_text()}', '']
        for _v0, _v1 in self.by_batch().items():
            _v3.append(f"批次 {_v0}：{_v1[IN_PLACE]}/{_v1['total']} 已归位（{_v1['completion'] * 100:.0f}%），待归位 {_v1[PENDING]}、缺失 {_v1[MISSING]}、大小异常 {_v1[ABNORMAL]}")
        _v3.append('')
        for _v2 in self.items:
            if _v2.status == IN_PLACE:
                continue
            _v3.append(f'[{_v2.status_label}] {_v2.batch_name}/{_v2.task_id} {_v2.expected_path}' + (f' ← 暂存 {_v2.found_path}' if _v2.found_path else '') + (f'（{_v2.note}）' if _v2.note else ''))
        return '\n'.join(_v3).rstrip() + '\n'

def _under(path: Path, roots: list[Path]) -> bool:
    try:
        _v0 = path.resolve()
    except OSError:
        return False
    for _v1 in roots:
        try:
            _v0.relative_to(_v1.resolve())
            return True
        except (ValueError, OSError):
            continue
    return False

def expected_paths_of(task) -> list[str]:
    _v2: list[str] = []
    _v0 = list(task.all_raw_paths()) if hasattr(task, 'all_raw_paths') else [getattr(task, 'raw_path', '') or '']
    _v0 += list(getattr(task, 'approved_paths', []) or [])
    _v0 += list(getattr(task, 'split_paths', []) or [])
    for _v1 in _v0:
        if _v1 and _v1 not in _v2:
            _v2.append(str(_v1))
    return _v2

class OutputChecker:

    def __init__(self, output_roots=None, staging_dirs=None, min_size: int=1, log=None):
        self.output_roots = [Path(_v0).expanduser() for _v0 in output_roots or [] if str(_v0).strip()]
        self.staging_dirs = [Path(_v0).expanduser() for _v0 in staging_dirs or [] if str(_v0).strip()]
        self.min_size = max(0, int(min_size))
        self.log = log

    def _staging_index(self) -> dict[str, list[Path]]:
        _v0: dict[str, list[Path]] = {}
        for _v2 in self.staging_dirs:
            if not _v2.is_dir():
                continue
            for _v1 in _v2.rglob('*'):
                try:
                    if _v1.is_symlink() or not _v1.is_file():
                        continue
                except OSError:
                    continue
                if not _under(_v1, [_v2]):
                    continue
                _v0.setdefault(_v1.name, []).append(_v1)
        return _v0

    def check_tasks(self, tasks) -> CheckReport:
        tasks = list(tasks or [])
        _v3 = CheckReport(tasks_total=len(tasks))
        _v1 = self._staging_index()
        for _v4 in tasks:
            _v0 = expected_paths_of(_v4)
            if not _v0:
                _v3.tasks_without_output += 1
                continue
            for _v2 in _v0:
                _v3.items.append(self._check_one(_v4, _v2, _v1))
        return _v3

    def _check_one(self, task, raw: str, index: dict[str, list[Path]]) -> CheckItem:
        _v3 = CheckItem(task_id=getattr(task, 'id', ''), batch_name=getattr(task, 'batch_name', ''), platform=getattr(task, 'platform', ''), expected_path=raw)
        _v2 = Path(raw).expanduser()
        if self.output_roots and (not _under(_v2, self.output_roots)):
            _v3.status = MISSING
            _v3.note = '预期路径不在配置的输出目录内，未核查'
            return _v3
        if _v2.is_file():
            _v3.size = _v2.stat().st_size
            if _v3.size < self.min_size:
                _v3.status = ABNORMAL
                _v3.note = f'文件大小 {_v3.size} 字节，疑似下载不完整'
            else:
                _v3.status = IN_PLACE
            return _v3
        _v1 = index.get(_v2.name, [])
        _v5 = []
        for _v0 in _v1:
            try:
                _v5.append((_v0.stat().st_mtime, _v0.stat().st_size, _v0))
            except OSError:
                continue
        _v5.sort(key=lambda x: x[0], reverse=True)
        _v6 = [_v4 for _v4 in _v5 if _v4[1] >= self.min_size]
        if _v6:
            _v3.status = PENDING
            _v3.found_path = str(_v6[0][2])
            _v3.size = _v6[0][1]
            if len(_v6) > 1:
                _v3.note = f'暂存目录有 {len(_v6)} 个同名文件，归位取最新一个'
        elif _v5:
            _v3.status = ABNORMAL
            _v3.found_path = str(_v5[0][2])
            _v3.size = _v5[0][1]
            _v3.note = '暂存目录同名文件大小异常（0 字节）'
        else:
            _v3.status = MISSING
            _v3.note = '预期路径与暂存目录都没有'
        return _v3

    def relocate(self, report: CheckReport) -> dict:
        _v3, _v5 = ([], [])
        for _v2 in report.items:
            if _v2.status != PENDING:
                continue
            _v6 = Path(_v2.found_path)
            _v0 = Path(_v2.expected_path).expanduser()
            _v4 = ''
            if self.staging_dirs and (not _under(_v6, self.staging_dirs)):
                _v4 = '源文件不在配置的暂存目录内，拒绝移动'
            elif not _v6.is_file():
                _v4 = '源文件已不存在'
            elif _v0.exists():
                _v4 = '目标已存在，不覆盖'
            elif self.output_roots and (not _under(_v0, self.output_roots)):
                _v4 = '目标不在配置的输出目录内，拒绝移动'
            if _v4:
                _v5.append({'task_id': _v2.task_id, 'expected_path': _v2.expected_path, 'reason': _v4})
                if self.log:
                    self.log.warn('产物归位跳过', _v4, task=_v2.task_id)
                continue
            try:
                _v0.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(_v6), str(_v0))
            except OSError as _v1:
                _v5.append({'task_id': _v2.task_id, 'expected_path': _v2.expected_path, 'reason': f'移动失败：{_v1}'})
                if self.log:
                    self.log.error('产物归位失败', str(_v1), task=_v2.task_id)
                continue
            _v2.status = IN_PLACE
            _v2.note = '已一键归位'
            _v3.append({'task_id': _v2.task_id, 'from': str(_v6), 'to': str(_v0)})
            if self.log:
                self.log.info('产物已归位', f'{_v6} -> {_v0}', task=_v2.task_id)
        return {'moved': _v3, 'skipped': _v5}
