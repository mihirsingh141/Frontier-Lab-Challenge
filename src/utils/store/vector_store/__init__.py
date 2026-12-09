"""Semantic search behind one interface, chosen by vector_store.backend in config."""

from importlib import import_module
from pkgutil import iter_modules

from src.utils.store.vector_store.base import (
    BaseVectorStore, create_vector_store, register_vector_store, registered_vector_stores,
)

for module in iter_modules(__path__):
    if module.name.endswith("_vector_store"):
        import_module(f"{__name__}.{module.name}")

__all__ = ["BaseVectorStore", "create_vector_store", "register_vector_store", "registered_vector_stores"]
