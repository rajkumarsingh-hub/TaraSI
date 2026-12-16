"""Resolve shared service dependencies lazily for the extracted service mixins.

The desktop and legacy entry points share these dependencies and their patch
points. Delaying resolution allows either mixin to be imported independently.
"""

from importlib import import_module


def __getattr__(name: str):
    if name.startswith("__"):
        raise AttributeError(name)
    return getattr(import_module("tara.service"), name)
