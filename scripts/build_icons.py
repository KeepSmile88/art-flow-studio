#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import sys
from pathlib import Path
from PIL import Image
ICO_SIZES: tuple[tuple[int, int], ...] = ((16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256))
ICNS_SIZES: tuple[tuple[int, int], ...] = ((16, 16), (32, 32), (64, 64), (128, 128), (256, 256), (512, 512))
PNG_SIZES: tuple[int, ...] = (16, 24, 32, 48, 64, 128, 256, 512)

def _prepare_square_rgba(src: Image.Image) -> Image.Image:
    img = src.convert('RGBA')
    w, h = img.size
    if w == h:
        return img
    side = max(w, h)
    canvas = Image.new('RGBA', (side, side), (0, 0, 0, 0))
    canvas.paste(img, ((side - w) // 2, (side - h) // 2), img)
    return canvas

def build_all_platform_icons(source_png: Path, assets_dir: Path) -> dict[str, Path]:
    if not source_png.is_file():
        raise FileNotFoundError(f'未找到源图标文件：{source_png}')
    assets_dir.mkdir(parents=True, exist_ok=True)
    icons_dir = assets_dir / 'icons'
    icons_dir.mkdir(parents=True, exist_ok=True)
    with Image.open(source_png) as raw:
        master = _prepare_square_rgba(raw)
        if master.width < 512:
            master = master.resize((512, 512), Image.Resampling.LANCZOS)
        ico_path = assets_dir / 'icon.ico'
        master.save(ico_path, format='ICO', sizes=list(ICO_SIZES))
        icns_path = assets_dir / 'icon.icns'
        master.save(icns_path, format='ICNS', sizes=list(ICNS_SIZES))
        for sz in PNG_SIZES:
            resized = master.resize((sz, sz), Image.Resampling.LANCZOS)
            resized.save(icons_dir / f'icon-{sz}.png', format='PNG')
    return {'ico': ico_path, 'icns': icns_path, 'png': source_png, 'icons_dir': icons_dir}

def main(argv: list[str] | None=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    args = argv if argv is not None else sys.argv[1:]
    project_root = Path(__file__).resolve().parents[1]
    assets_dir = project_root / 'assets'
    source = Path(args[0]).resolve() if args else assets_dir / 'icon.png'
    outputs = build_all_platform_icons(source, assets_dir)
    print('已生成全平台图标资产：')
    print(f"  - Windows ICO : {outputs['ico']} ({outputs['ico'].stat().st_size} bytes)")
    print(f"  - macOS ICNS  : {outputs['icns']} ({outputs['icns'].stat().st_size} bytes)")
    print(f"  - Linux PNGs  : {outputs['icons_dir']} ({len(PNG_SIZES)} 个尺寸)")
    return 0
if __name__ == '__main__':
    raise SystemExit(main())
