#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import os
UTF8_TEXT_KWARGS = {'text': True, 'encoding': 'utf-8', 'errors': 'replace'}

def utf8_env(extra: dict | None=None) -> dict:
    _v0 = dict(os.environ)
    _v0['PYTHONUTF8'] = '1'
    _v0['PYTHONIOENCODING'] = 'utf-8'
    if extra:
        _v0.update(extra)
    return _v0
