#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import argparse
import os
import shutil
import sys
from pathlib import Path
PROJECT_ROOT = Path(__file__).resolve().parents[1]
CORE_ENGINE_MODULES: tuple[str, ...] = ('flow_studio/platforms/base.py', 'flow_studio/platforms/locator.py', 'flow_studio/platforms/judgment.py', 'flow_studio/platforms/flow.py', 'flow_studio/platforms/gemini.py', 'flow_studio/platforms/aistudio.py', 'flow_studio/platforms/gpt.py', 'flow_studio/platforms/claude.py', 'flow_studio/platforms/arena.py', 'flow_studio/platforms/vidu.py', 'flow_studio/platforms/codex.py', 'flow_studio/platforms/muse.py', 'flow_studio/core/browser_engine.py', 'flow_studio/core/task_claim.py', 'flow_studio/core/task_engine.py', 'flow_studio/core/task_execution.py', 'flow_studio/core/task_scheduler.py', 'flow_studio/core/task_postprocess.py', 'flow_studio/core/account_pool.py', 'flow_studio/core/ledger_manager.py', 'flow_studio/core/login_manager.py', 'flow_studio/core/fingerprint.py', 'flow_studio/core/brain_quota_tracker.py', 'flow_studio/core/viral_prompt_parser.py', 'flow_studio/core/prompt_analyzer.py', 'flow_studio/core/pipeline.py', 'flow_studio/core/brain.py', 'flow_studio/core/skill_pack_applier.py', 'flow_studio/core/collaboration.py', 'flow_studio/core/local_upscaler.py', 'flow_studio/core/color_grader.py', 'flow_studio/core/image_qa_scorer.py', 'flow_studio/core/face_sorter.py', 'flow_studio/core/frame_prefilter.py', 'flow_studio/core/picture_splitter.py', 'flow_studio/core/skin_retouch.py', 'flow_studio/services/extension_bridge.py', 'flow_studio/services/viral_pipeline.py', 'flow_studio/services/qc_reviewer.py', 'flow_studio/services/mcp_media_handlers.py', 'flow_studio/services/mcp_brain_handlers.py', 'flow_studio/services/mcp_task_handlers.py', 'flow_studio/services/mcp_account_handlers.py', 'flow_studio/services/mcp_safety_policy.py', 'flow_studio/services/local_cli_quota.py', 'flow_studio/services/image_processor.py', 'flow_studio/services/frame_extractor.py', 'flow_studio/common/bible_visual_skills.py', 'flow_studio/common/skill_packs.py', 'flow_studio/common/prompt_templates.py', 'flow_studio/common/flow_craft_templates.py', 'flow_studio/common/vault.py')

def compile_core_modules(project_root: Path=PROJECT_ROOT, *, remove_py: bool=False, dry_run: bool=False) -> list[Path]:
    targets: list[Path] = []
    for rel in CORE_ENGINE_MODULES:
        p = project_root / rel
        if not p.is_file():
            raise FileNotFoundError(f'Missing module: {p}')
        targets.append(p)
    if dry_run:
        print(f'Target modules ({len(targets)}):')
        for p in targets:
            print(f'  - {p.relative_to(project_root)}')
        return []
    from Cython.Build import cythonize
    from setuptools import Extension
    from setuptools.dist import Distribution
    extensions: list[Extension] = []
    for p in targets:
        rel_no_ext = p.relative_to(project_root).with_suffix('')
        mod_name = '.'.join(rel_no_ext.parts)
        extensions.append(Extension(name=mod_name, sources=[str(p)]))
    ext_modules = cythonize(extensions, nthreads=max(1, os.cpu_count() or 2), compiler_directives={'language_level': '3', 'always_allow_keywords': True, 'annotation_typing': False}, quiet=False)
    build_tmp = project_root / 'build' / 'cython_tmp'
    dist = Distribution({'name': 'afs_core_ext', 'ext_modules': ext_modules})
    cmd = dist.get_command_obj('build_ext')
    cmd.inplace = True
    cmd.parallel = max(1, os.cpu_count() or 2)
    cmd.build_temp = str(build_tmp)
    cmd.ensure_finalized()
    cmd.run()
    built_bins: list[Path] = []
    for p in targets:
        c_file = p.with_suffix('.c')
        if c_file.is_file():
            c_file.unlink()
        stem = p.stem
        matches = list(p.parent.glob(f'{stem}.*.pyd')) + list(p.parent.glob(f'{stem}.*.so'))
        if not matches:
            raise RuntimeError(f'Missing compiled binary for: {p}')
        built_bins.extend(matches)
        if remove_py:
            p.unlink()
    if build_tmp.is_dir():
        shutil.rmtree(build_tmp, ignore_errors=True)
    return built_bins

def main(argv: list[str] | None=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description='Build native extension modules')
    parser.add_argument('--sync-from', type=Path, default=None, help='Optional staging source directory')
    parser.add_argument('--remove-py', action='store_true', help='Clean intermediate source files after compilation')
    parser.add_argument('--dry-run', action='store_true', help='Validate module list without compiling')
    args = parser.parse_args(argv)
    if args.sync_from is not None:
        src_root = args.sync_from.resolve()
        for rel in CORE_ENGINE_MODULES:
            src = src_root / rel
            dst = PROJECT_ROOT / rel
            if not src.is_file():
                raise FileNotFoundError(f'Missing module: {src}')
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        print(f'Prepared {len(CORE_ENGINE_MODULES)} modules.')
    bins = compile_core_modules(project_root=PROJECT_ROOT, remove_py=args.remove_py, dry_run=args.dry_run)
    if not args.dry_run:
        print(f'Build complete ({len(bins)} binaries):')
        for b in bins:
            print(f'  - {b.relative_to(PROJECT_ROOT)} ({b.stat().st_size // 1024} KB)')
    return 0
if __name__ == '__main__':
    raise SystemExit(main())
