"""Text extraction per file type; each *_extractor.py registers the extensions it reads."""

from importlib import import_module
from pkgutil import iter_modules

from src.ingest.documents.extractors.base import (
    TextExtractor, extractor_for, register_extractor, supported_extensions,
)

for module in iter_modules(__path__):
    if module.name.endswith("_extractor"):
        import_module(f"{__name__}.{module.name}")

__all__ = ["TextExtractor", "extractor_for", "register_extractor", "supported_extensions"]
