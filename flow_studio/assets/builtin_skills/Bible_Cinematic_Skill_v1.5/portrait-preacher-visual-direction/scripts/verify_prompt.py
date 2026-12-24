#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import argparse
import hashlib
import json
from pathlib import Path
import sys

def describe(s):
    return {'characters': len(s), 'utf8_bytes': len(s.encode('utf-8')), 'LF': s.count('\n'), 'CR': s.count('\r'), 'sha256': hashlib.sha256(s.encode('utf-8')).hexdigest()}

def main():
    _v5 = argparse.ArgumentParser(description=__doc__)
    _v5.add_argument('expected', type=Path)
    _v5.add_argument('submitted', type=Path)
    _v5.add_argument('--json-key', help='Optional top-level JSON string field in submitted file')
    _v1 = _v5.parse_args()
    try:
        _v0 = _v1.expected.read_bytes().decode('utf-8')
        _v2 = _v1.submitted.read_bytes().decode('utf-8')
        if _v1.json_key is not None:
            _v2 = json.loads(_v2)[_v1.json_key]
            if not isinstance(_v2, str):
                raise TypeError('Selected JSON field is not a string')
        _v6 = {'identical': _v0 == _v2, 'expected': describe(_v0), 'submitted': describe(_v2)}
        if _v0 != _v2:
            _v4 = next((_v4 for _v4, (x, y) in enumerate(zip(_v0, _v2)) if x != y), min(len(_v0), len(_v2)))
            _v6['first_difference'] = {'index_0_based': _v4, 'expected_line_1_based': _v0[:_v4].count('\n') + 1, 'expected_codepoint': f'U+{ord(_v0[_v4]):04X}' if _v4 < len(_v0) else 'EOF', 'submitted_codepoint': f'U+{ord(_v2[_v4]):04X}' if _v4 < len(_v2) else 'EOF'}
        print(json.dumps(_v6, ensure_ascii=False, indent=2))
        return 0 if _v0 == _v2 else 1
    except (OSError, UnicodeError, ValueError, KeyError, TypeError) as _v3:
        print(f'Cannot verify: {_v3}', file=sys.stderr)
        return 2
if __name__ == '__main__':
    sys.exit(main())
