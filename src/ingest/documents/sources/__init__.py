"""Where solicitation files come from; each *_source.py registers one."""

from importlib import import_module
from pkgutil import iter_modules

from src.ingest.documents.sources.base import (
    DocumentSource, create_document_source, register_document_source, registered_document_sources,
)

for module in iter_modules(__path__):
    if module.name.endswith("_source"):
        import_module(f"{__name__}.{module.name}")

__all__ = ["DocumentSource", "create_document_source", "register_document_source", "registered_document_sources"]
