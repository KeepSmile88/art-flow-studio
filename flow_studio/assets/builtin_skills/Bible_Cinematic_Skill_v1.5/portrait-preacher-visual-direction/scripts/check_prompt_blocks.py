#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import argparse
import re
from pathlib import Path
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('file', type=Path)
p.add_argument('--count', type=int, default=1)
p.add_argument('--max-chars', type=int, default=9000)
a = p.parse_args()
s = a.file.read_text(encoding='utf-8')
blocks = re.findall('^ ```text[ \\t]*\\n(.*?)\\n```[ \\t]*$', s, re.M | re.S | re.X)
fences = re.findall('^```[^\\n]*$', s, re.M)
issues = []
if len(blocks) != a.count or len(fences) != 2 * a.count:
    issues.append(f'expected {a.count} complete text blocks, got {len(blocks)} and {len(fences)} fences')
for i, b in enumerate(blocks, 1):
    print(f'block {i}: {len(b)} Unicode characters')
    if not b.startswith('【生图执行协议——严格原样执行】'):
        issues.append(f'block {i}: missing execution prefix')
    if len(b) > a.max_chars:
        issues.append(f'block {i}: exceeds {a.max_chars} characters')
    if re.search('\\\\\\s*$', b, re.M):
        issues.append(f'block {i}: trailing backslash')
    if not b.strip().endswith(('。', '！', '？', '.', '!', '?')):
        issues.append(f'block {i}: possibly incomplete final sentence')
for issue in issues:
    print('FAIL:', issue)
raise SystemExit(1 if issues else 0)
