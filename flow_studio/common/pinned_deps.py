#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
from pathlib import Path
TORCH_VERSION = '2.8.0'
TORCHVISION_VERSION = '0.23.0'
TORCHAUDIO_VERSION = '2.8.0'
WHISPERX_VERSION = '3.8.6'
SCENEDETECT_VERSION = '0.6.7.1'
HF_HUB_VERSION = '0.36.2'
ONNXRUNTIME_VERSION = '1.32.0'
SAFETENSORS_VERSION = '0.8.0'
EINOPS_VERSION = '0.8.2'
SPANDREL_VERSION = '0.4.2'
TRANSFORMERS_VERSION = '4.57.6'
TORCH_SPEC = f'torch=={TORCH_VERSION}'
TORCHVISION_SPEC = f'torchvision=={TORCHVISION_VERSION}'
TORCHAUDIO_SPEC = f'torchaudio=={TORCHAUDIO_VERSION}'
WHISPERX_SPEC = f'whisperx=={WHISPERX_VERSION}'
SCENEDETECT_SPEC = f'scenedetect[opencv]=={SCENEDETECT_VERSION}'
HF_HUB_SPEC = f'huggingface-hub=={HF_HUB_VERSION}'
ONNXRUNTIME_SPEC = f'onnxruntime=={ONNXRUNTIME_VERSION}'
SAFETENSORS_SPEC = f'safetensors=={SAFETENSORS_VERSION}'
EINOPS_SPEC = f'einops=={EINOPS_VERSION}'
SPANDREL_SPEC = f'spandrel=={SPANDREL_VERSION}'
TRANSFORMERS_SPEC = f'transformers=={TRANSFORMERS_VERSION}'
TORCH_SPECS = (TORCH_SPEC, TORCHVISION_SPEC, TORCHAUDIO_SPEC)
WHISPERX_INSTALL_SPECS = (*TORCH_SPECS, WHISPERX_SPEC)
PINNED_SPECS = (*WHISPERX_INSTALL_SPECS, SCENEDETECT_SPEC)
VISION_PINNED_SPECS = (HF_HUB_SPEC, ONNXRUNTIME_SPEC, SAFETENSORS_SPEC, EINOPS_SPEC, SPANDREL_SPEC, TRANSFORMERS_SPEC)
CONSTRAINTS_SPECS = (*WHISPERX_INSTALL_SPECS, f'scenedetect=={SCENEDETECT_VERSION}', *VISION_PINNED_SPECS)
EXPECTED_VERSIONS = {'torch': TORCH_VERSION, 'torchvision': TORCHVISION_VERSION, 'torchaudio': TORCHAUDIO_VERSION, 'whisperx': WHISPERX_VERSION, 'scenedetect': SCENEDETECT_VERSION}
VISION_EXPECTED_VERSIONS = {'huggingface-hub': HF_HUB_VERSION, 'onnxruntime': ONNXRUNTIME_VERSION, 'safetensors': SAFETENSORS_VERSION, 'einops': EINOPS_VERSION, 'spandrel': SPANDREL_VERSION, 'transformers': TRANSFORMERS_VERSION}
ALL_EXPECTED_VERSIONS = {**EXPECTED_VERSIONS, **VISION_EXPECTED_VERSIONS}
CUDA_TORCH_CMD = 'pip install --force-reinstall --no-deps ' + ' '.join(TORCH_SPECS) + ' --index-url https://download.pytorch.org/whl/cu128'
REINSTALL_CMD = 'pip install --upgrade -c constraints.txt ' + ' '.join(PINNED_SPECS)

def constraints_path() -> Path:
    from flow_studio.common.app_meta import resource_path
    return resource_path('constraints.txt')

def pip_install_args(specs) -> list[str]:
    _v0 = ['install', '--upgrade']
    _v1 = constraints_path()
    if _v1.is_file():
        _v0 += ['-c', str(_v1)]
    return _v0 + list(specs)

def version_matches(installed: str, expected: str) -> bool:
    _v0 = (installed or '').split('+', 1)[0].strip()
    return bool(_v0) and _v0 == expected
OPENCV_CONFLICT_PACKAGE = 'opencv-python-headless'
OPENCV_CONFLICT_PACKAGES = ('opencv-python-headless', 'opencv-contrib-python')

def _installed_version(package: str) -> str:
    try:
        from importlib import metadata
        return metadata.version(package)
    except ImportError:
        return ''

def dependency_conflicts(packages=None, version_of=None) -> list[str]:
    version_of = version_of or _installed_version
    _v2: list[str] = []
    for _v5, _v3 in ALL_EXPECTED_VERSIONS.items():
        if packages is not None and _v5 not in packages:
            continue
        _v4 = version_of(_v5)
        if _v4 and (not version_matches(_v4, _v3)):
            _v2.append(f'{_v5} {_v4} 与锁定版 {_v3} 不符')
    for _v1 in OPENCV_CONFLICT_PACKAGES:
        _v0 = version_of(_v1)
        if _v0:
            _v2.append(f'{_v1} {_v0} 与 opencv-python 共用 cv2 命名空间不能并存，请先卸载 {_v1}')
    return _v2
