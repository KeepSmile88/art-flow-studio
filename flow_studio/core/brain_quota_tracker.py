# -*- coding: utf-8 -*-
_MOD_PATH = 'flow_studio/core/brain_quota_tracker.py'


def __getattr__(name: str):
    raise ImportError(
        f'Native extension not built for {_MOD_PATH} (attribute: {name}).'
    )
