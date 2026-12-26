#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import json
import os
import re
import sys
import time
import wave
from collections import OrderedDict
from contextlib import contextmanager, suppress
from pathlib import Path

def _dbg(msg: str) -> None:
    with suppress(OSError):
        print(f'[worker] {msg}', file=sys.stderr, flush=True)

def _proto_stream():
    _v0 = os.fdopen(os.dup(1), 'w', encoding='utf-8', errors='replace', buffering=1)
    os.dup2(2, 1)
    return _v0

def read_wav_16k(path: str | Path):
    import numpy as np
    try:
        with wave.open(str(path), 'rb') as _v2:
            if _v2.getframerate() != 16000 or _v2.getnchannels() != 1 or _v2.getsampwidth() != 2:
                return (None, 0.0)
            _v3 = _v2.getnframes()
            _v4 = _v2.readframes(_v3)
    except (OSError, wave.Error) as _v1:
        _dbg(f'wav 直读失败，回退 load_audio {path}：{_v1}')
        return (None, 0.0)
    _v0 = np.frombuffer(_v4, dtype=np.int16).astype(np.float32)
    _v0 /= 32768.0
    return (_v0, _v3 / 16000.0)

def _srt_time(sec: float) -> str:
    sec = max(0.0, float(sec or 0.0))
    _v2 = int(round(sec * 1000))
    _v0, _v2 = divmod(_v2, 3600000)
    _v1, _v2 = divmod(_v2, 60000)
    _v3, _v2 = divmod(_v2, 1000)
    return f'{_v0:02d}:{_v1:02d}:{_v3:02d},{_v2:03d}'

def write_outputs(result: dict, out_stem: Path) -> dict:
    _v12 = result.get('segments') or []
    _v5 = str(result.get('language') or '')
    _v17 = []
    _v14 = []
    _v4 = []
    for _v3, _v11 in enumerate(_v12, 1):
        _v16 = str(_v11.get('text') or '').strip()
        _v15 = float(_v11.get('start') or 0.0)
        _v0 = float(_v11.get('end') or _v15)
        _v13 = _v11.get('speaker') or ''
        _v9 = f'[{_v13}] ' if _v13 else ''
        if _v16:
            _v17.append(_v9 + _v16)
            _v14.append(f'{len(_v14) + 1}\n{_srt_time(_v15)} --> {_srt_time(_v0)}\n{_v9}{_v16}\n')
        _v1 = {'id': _v3, 'start': round(_v15, 3), 'end': round(_v0, 3), 'text': _v16}
        if _v13:
            _v1['speaker'] = _v13
        _v19 = _v11.get('words') or []
        if _v19:
            _v1['words'] = [{'word': str(_v18.get('word') or ''), 'start': round(float(_v18.get('start') or 0.0), 3), 'end': round(float(_v18.get('end') or 0.0), 3), **({'score': round(float(_v18['score']), 4)} if _v18.get('score') is not None else {})} for _v18 in _v19]
        _v4.append(_v1)
    _v7 = {_v2: out_stem.parent / f'{out_stem.name}.{_v2}' for _v2 in ('txt', 'srt', 'json')}
    _v7['txt'].write_text('\n'.join(_v17) + '\n', encoding='utf-8')
    _v7['srt'].write_text('\n'.join(_v14), encoding='utf-8')
    _v8 = {'language': _v5, 'segments': _v4}
    _v10 = result.get('language_probability')
    if _v10 is not None:
        _v8['language_probability'] = _v10
    _v7['json'].write_text(json.dumps(_v8, ensure_ascii=False, indent=2), encoding='utf-8')
    return {_v2: str(_v6) for _v2, _v6 in _v7.items()}

class _RegexSentenceSplitter:
    _SENT_RE = re.compile('[^.!?。！？\\n]+[.!?。！？]*', re.UNICODE)

    def span_tokenize(self, text: str) -> list[tuple[int, int]]:
        if not text:
            return []
        _v3: list[tuple[int, int]] = []
        for _v1 in self._SENT_RE.finditer(text):
            _v2, _v0 = _v1.span()
            while _v2 < _v0 and text[_v2].isspace():
                _v2 += 1
            while _v0 > _v2 and text[_v0 - 1].isspace():
                _v0 -= 1
            if _v2 < _v0:
                _v3.append((_v2, _v0))
        return _v3 or [(0, len(text))]

@contextmanager
def _offline_punkt_guard():
    _v0 = None
    orig_nltk_load = None
    _v3 = None
    _v2 = None
    try:
        import whisperx.alignment as _align_mod
        _v0 = _align_mod
        orig_nltk_load = getattr(_v0, 'nltk_load', None)
        _v2 = getattr(_v0, 'nltk', None)
        if callable(orig_nltk_load):

            def _safe_load(resource_url: str, *args, **kwargs):
                try:
                    return orig_nltk_load(resource_url, *args, **kwargs)
                except (LookupError, OSError) as _v0:
                    if 'punkt' in str(resource_url):
                        _dbg(f'NLTK {resource_url} 不可读（{_v0}），启用本地正则分句兜底')
                        return _RegexSentenceSplitter()
                    raise
            _v0.nltk_load = _safe_load
        if _v2 is not None and hasattr(_v2, 'download'):
            _v3 = _v2.download
            _v2.download = lambda *_a, **_kw: False
    except Exception as _v1:
        _dbg(f'离线 punkt 守卫初始化跳过：{_v1}')
    try:
        yield
    finally:
        if _v0 is not None and orig_nltk_load is not None:
            _v0.nltk_load = orig_nltk_load
        if _v2 is not None and _v3 is not None:
            _v2.download = _v3

def _ensure_transformers_pipeline_ready() -> None:
    import importlib
    import importlib.util
    import types
    import transformers
    _v10 = sys.modules.get('transformers', transformers)
    try:
        cls = getattr(_v10, 'Pipeline')
        if cls is not None:
            _v10.__dict__['Pipeline'] = cls
            return
    except Exception as _v3:
        _dbg(f'顶层 transformers.Pipeline 未就绪（{_v3}），尝试子模块直连挂载')
    try:
        _v0 = importlib.import_module('transformers.pipelines.base')
        importlib.import_module('transformers.pipelines.pt_utils')
        _v10 = sys.modules.get('transformers', _v10)
        setattr(_v10, 'Pipeline', _v0.Pipeline)
        _v10.__dict__['Pipeline'] = _v0.Pipeline
        return
    except Exception as _v6:
        _dbg(f'直连 transformers.pipelines.base 受阻（{_v6}），启用 FrozenImporter 兼容包壳')
    try:
        _v8 = importlib.util.find_spec('transformers.pipelines')
        _v5 = list(_v8.submodule_search_locations or []) if _v8 is not None else []
        if not _v5:
            _v9 = getattr(_v10, '__file__', '') or ''
            if _v9:
                _v1 = Path(_v9).resolve().parent / 'pipelines'
                if _v1.is_dir():
                    _v5 = [str(_v1)]
        if not _v5:
            return
        sys.modules.pop('transformers.pipelines', None)
        _v7 = types.ModuleType('transformers.pipelines')
        _v7.__path__ = _v5
        _v7.__package__ = 'transformers.pipelines'
        if _v8 is not None:
            _v7.__spec__ = _v8
        sys.modules['transformers.pipelines'] = _v7
        _v0 = importlib.import_module('transformers.pipelines.base')
        _v4 = importlib.import_module('transformers.pipelines.pt_utils')
        _v7.Pipeline = _v0.Pipeline
        _v7.pt_utils = _v4
        _v10 = sys.modules.get('transformers', _v10)
        setattr(_v10, 'Pipeline', _v0.Pipeline)
        _v10.__dict__['Pipeline'] = _v0.Pipeline
        setattr(_v10, 'pipelines', _v7)
    except Exception as _v2:
        _dbg(f'轻量挂载 transformers.Pipeline 自愈失败：{_v2}')

def _import_whisperx():
    _ensure_transformers_pipeline_ready()
    import whisperx
    return whisperx

def _instantiate_diarization_pipeline(cls, *, token: str | None, device: str):
    _v0 = ({'token': token, 'device': device}, {'use_auth_token': token, 'device': device}, {'device': device})
    _v3: TypeError | None = None
    for _v2 in _v0:
        try:
            return cls(**_v2)
        except TypeError as _v1:
            _v3 = _v1
            _dbg(f'DiarizationPipeline 构造参数 {list(_v2)} 不兼容，尝试下一候选：{_v1}')
    if _v3 is not None:
        raise _v3
    return cls(device=device)

class Worker:

    def __init__(self, emit):
        self._emit = emit
        self._asr = {}
        self._align: OrderedDict = OrderedDict()
        self._diarize_pipelines = {}

    def probe(self) -> dict:
        _v1 = {'ok': True, 'python': sys.executable, 'cuda_available': False, 'device_name': '', 'vram_gb': 0.0, 'torch_version': '', 'torch_cuda': '', 'whisperx_version': ''}
        try:
            from importlib import metadata
            _v1['whisperx_version'] = metadata.version('whisperx')
        except Exception as _v0:
            _dbg(f'whisperx metadata 查询失败：{_v0}')
            _v1['ok'] = False
            _v1['error'] = 'whisperx 未安装'
            return _v1
        try:
            import torch
            _v1['torch_version'] = str(torch.__version__)
            _v1['torch_cuda'] = str(torch.version.cuda or '')
            if torch.cuda.is_available():
                _v2 = torch.cuda.get_device_properties(0)
                _v1['cuda_available'] = True
                _v1['device_name'] = str(_v2.name)
                _v1['vram_gb'] = round(_v2.total_memory / 1024 ** 3, 1)
        except Exception as _v0:
            _dbg(f'torch/CUDA 探测失败：{_v0}')
            _v1['torch_error'] = str(_v0)
        return _v1

    def _load_asr(self, req: dict, timings: dict):
        _v1 = (req['model'], req['device'], req['compute_type'], req.get('vad_method') or 'silero')
        if _v1 in self._asr:
            timings['load_asr'] = 0.0
            return (self._asr[_v1], True)
        self._asr.clear()
        self._free_cuda()
        _v4 = _import_whisperx()
        _v3 = time.perf_counter()
        try:
            _v2 = _v4.load_model(req['model'], req['device'], compute_type=req['compute_type'], vad_method=_v1[3])
        except TypeError as _v0:
            _dbg(f'load_model 不支持 vad_method，回退：{_v0}')
            _v2 = _v4.load_model(req['model'], req['device'], compute_type=req['compute_type'])
        timings['load_asr'] = round(time.perf_counter() - _v3, 2)
        self._asr[_v1] = _v2
        return (_v2, False)
    ALIGN_CACHE_MAX = 2

    def _load_align(self, language: str, device: str, timings: dict):
        _v2 = (language, device)
        if _v2 in self._align:
            self._align.move_to_end(_v2)
            timings['load_align'] = 0.0
            return self._align[_v2]
        _v0 = [_v1 for _v1 in self._align if _v1[1] != device]
        for _v1 in _v0:
            del self._align[_v1]
        _v5 = _import_whisperx()
        _v4 = time.perf_counter()
        _v3 = _v5.load_align_model(language_code=language, device=device)
        timings['load_align'] = round(time.perf_counter() - _v4, 2)
        self._align[_v2] = _v3
        while len(self._align) > self.ALIGN_CACHE_MAX:
            self._align.popitem(last=False)
            _v0.append(_v2)
        if _v0:
            self._free_cuda()
        return _v3

    @staticmethod
    def _free_cuda() -> None:
        try:
            import gc
            import torch
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception as _v0:
            _dbg(f'CUDA 缓存释放失败（忽略）：{_v0}')

    def transcribe(self, req: dict) -> dict:
        _v19 = _import_whisperx()
        _v16: dict = {}
        _v15 = time.perf_counter()
        _v18 = Path(req['wav'])
        _v1, _v5 = read_wav_16k(_v18)
        if _v1 is None:
            _v1 = _v19.load_audio(str(_v18))
            _v5 = len(_v1) / 16000.0
        _v9, _v3 = self._load_asr(req, _v16)
        _v2 = max(1, int(req.get('batch_size') or 8))
        _v7 = req.get('language') or None
        _v13 = None
        while True:
            _v14 = time.perf_counter()
            try:
                _v13 = _v9.transcribe(_v1, batch_size=_v2, language=_v7)
                break
            except RuntimeError as _v6:
                if 'out of memory' not in str(_v6).lower() or _v2 <= 1:
                    raise
                _dbg(f'CUDA OOM，batch {_v2} 减半重试')
                _v2 = max(1, _v2 // 2)
                self._free_cuda()
                self._emit({'type': 'progress', 'stage': 'oom', 'msg': f'显存不足，batch 降至 {_v2} 重试'})
        _v16['asr'] = round(time.perf_counter() - _v14, 2)
        _v4 = str(_v13.get('language') or _v7 or '')
        _v17: dict = {}
        if req.get('align', True) and _v13.get('segments'):
            _v14 = time.perf_counter()
            try:
                _v10, _v8 = self._load_align(_v4, req['device'], _v16)
                with _offline_punkt_guard():
                    _v0 = _v19.align(_v13['segments'], _v10, _v8, _v1, req['device'], return_char_alignments=False)
                _v0['language'] = _v4
                _v13 = _v0
            except Exception as _v6:
                _dbg(f'词级对齐失败，降级无词级时间戳：{_v6}')
                _v17['align_error'] = f'词级对齐失败（{type(_v6).__name__}: {_v6}），已保留识别全文（无词级时间戳）'
                self._emit({'type': 'progress', 'stage': 'align', 'msg': _v17['align_error']})
            _v16['align'] = round(time.perf_counter() - _v14, 2)
        if req.get('diarize'):
            _v14 = time.perf_counter()
            try:
                self._diarize(_v13, _v1, req)
            except Exception as _v6:
                _dbg(f'说话人分离失败，降级无说话人标注：{_v6}')
                _v17['diarize_error'] = f'说话人分离失败（{type(_v6).__name__}: {_v6}），已保留识别全文（无说话人标注）'
                self._emit({'type': 'progress', 'stage': 'diarize', 'msg': _v17['diarize_error']})
            _v16['diarize'] = round(time.perf_counter() - _v14, 2)
        _v11 = _v18.with_suffix('')
        _v12 = write_outputs(_v13, _v11)
        _v16['total'] = round(time.perf_counter() - _v15, 2)
        return {'ok': True, 'outputs': _v12, **_v17, 'language': _v4, 'duration': round(_v5, 1), 'batch_size': _v2, 'model_cached': _v3, 'timings': _v16}

    def _diarize(self, result: dict, audio, req: dict) -> None:
        _v7 = _import_whisperx()
        _v1 = req['device']
        _v6 = req.get('hf_token') or os.environ.get('HF_TOKEN') or os.environ.get('HUGGING_FACE_HUB_TOKEN') or None
        _v0 = (_v1, _v6 or '')
        for _v5 in [_v3 for _v3 in self._diarize_pipelines if _v3 != _v0]:
            del self._diarize_pipelines[_v5]
            self._free_cuda()
        if _v0 not in self._diarize_pipelines:
            cls = getattr(_v7, 'DiarizationPipeline', None)
            if cls is None:
                from whisperx.diarize import DiarizationPipeline as cls
            self._diarize_pipelines[_v0] = _instantiate_diarization_pipeline(cls, token=_v6, device=_v1)
        _v2 = self._diarize_pipelines[_v0](audio)
        _v4 = _v7.assign_word_speakers(_v2, result)
        result['segments'] = _v4.get('segments', result.get('segments'))

def main() -> int:
    proto = _proto_stream()

    def emit(obj: dict) -> None:
        proto.write(json.dumps(obj, ensure_ascii=False) + '\n')
        proto.flush()
    _v6 = Worker(emit)
    emit({'type': 'ready', 'pid': os.getpid()})
    for _v2 in sys.stdin:
        _v2 = _v2.strip()
        if not _v2:
            continue
        try:
            _v3 = json.loads(_v2)
        except ValueError:
            _dbg(f'非 JSON 请求行忽略：{_v2[:200]}')
            continue
        _v0 = _v3.get('cmd')
        _v5 = _v3.get('id')
        if _v0 == 'shutdown':
            emit({'id': _v5, 'type': 'result', 'ok': True})
            return 0
        try:
            if _v0 == 'probe':
                _v4 = _v6.probe()
            elif _v0 == 'transcribe':
                _v4 = _v6.transcribe(_v3)
            else:
                _v4 = {'ok': False, 'error': f'未知命令 {_v0}'}
        except Exception as _v1:
            import traceback
            traceback.print_exc()
            _v4 = {'ok': False, 'error': f'{type(_v1).__name__}: {_v1}'}
        emit({'id': _v5, 'type': 'result', **_v4})
    return 0
if __name__ == '__main__':
    raise SystemExit(main())
