#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
from . import aistudio, arena, claude, codex, flow, gemini, gpt, muse, vidu
from .base import Capabilities, PlatformAdapter, PlatformMeta, create_adapter, get_meta, register, registered_platforms
__all__ = ['Capabilities', 'PlatformAdapter', 'PlatformMeta', 'create_adapter', 'get_meta', 'register', 'registered_platforms']
