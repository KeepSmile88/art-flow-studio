#!/usr/bin/env python3
# -*- coding: utf-8 -*-
_MOD_PATH = 'flow_studio/services/mcp_account_handlers.py'


class _ExtStub(str):
    def __new__(cls, *args, **kwargs):
        return super().__new__(cls, '')
    def __init__(self, *args, **kwargs):
        pass
    def __call__(self, *args, **kwargs):
        return _ExtStub()
    def __getattr__(self, name: str):
        if name.startswith('__') and name.endswith('__'):
            raise AttributeError(name)
        return _ExtStub()
    def __setattr__(self, name: str, value) -> None:
        pass
    def __iter__(self):
        return iter(())
    def __len__(self) -> int:
        return 0
    def __bool__(self) -> bool:
        return False
    def __format__(self, spec: str) -> str:
        if not spec:
            return ''
        try:
            return format(0.0 if any(c in spec for c in 'fFeEgG%') else 0, spec)
        except Exception:
            return ''
    def __int__(self) -> int:
        return 0
    def __index__(self) -> int:
        return 0
    def __float__(self) -> float:
        return 0.0
    def __lt__(self, _other) -> bool:
        return False
    def __le__(self, _other) -> bool:
        return True
    def __gt__(self, _other) -> bool:
        return False
    def __ge__(self, _other) -> bool:
        return False
    def __add__(self, other):
        return other
    def __radd__(self, other):
        return other
    def __truediv__(self, _other):
        return _ExtStub()
    def __rtruediv__(self, _other):
        return _ExtStub()
    def __sub__(self, _other):
        return 0
    def __mul__(self, _other):
        return 0
    def __or__(self, other):
        return other
    def __ror__(self, other):
        return other
    def __contains__(self, _item) -> bool:
        return False
    def __getitem__(self, _key):
        return _ExtStub()
    def __setitem__(self, _key, _val) -> None:
        pass
    def __enter__(self):
        return self
    def __exit__(self, *args) -> bool:
        return False
    def __mro_entries__(self, _bases):
        return (_ExtStub,)
    def get(self, _key, default=None):
        return default
    def items(self):
        return ()
    def keys(self):
        return ()
    def values(self):
        return ()


_STUB = _ExtStub()


def __getattr__(name: str):
    if name.startswith('__') and name.endswith('__'):
        raise AttributeError(name)
    return _STUB
