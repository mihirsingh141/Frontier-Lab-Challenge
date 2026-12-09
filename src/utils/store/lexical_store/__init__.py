"""Keyword search behind one interface, chosen by lexical_store.backend in config."""

from importlib import import_module
from pkgutil import iter_modules

from src.utils.store.lexical_store.base import (
    BaseLexicalStore, create_lexical_store, register_lexical_store, registered_lexical_stores,
)

for module in iter_modules(__path__):
    if module.name.endswith("_lexical_store"):
        import_module(f"{__name__}.{module.name}")

__all__ = ["BaseLexicalStore", "create_lexical_store", "register_lexical_store", "registered_lexical_stores"]
