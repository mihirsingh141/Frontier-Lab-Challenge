"""Text splitting behind one interface, chosen by chunking.strategy in config."""

from importlib import import_module
from pkgutil import iter_modules

from src.utils.chunker.base import BaseChunker, create_chunker, register_chunker, registered_chunkers

for module in iter_modules(__path__):
    if module.name.endswith("_chunker"):
        import_module(f"{__name__}.{module.name}")

__all__ = ["BaseChunker", "create_chunker", "register_chunker", "registered_chunkers"]
