"""Document type labelling; each *_classifier.py registers one."""

from importlib import import_module
from pkgutil import iter_modules

from src.ingest.documents.classifiers.base import (
    DOC_TYPES, Classification, DocumentClassifier, FileSample, create_classifier, register_classifier, registered_classifiers,
)
from src.ingest.documents.classifiers.cache import CachedClassifier

for module in iter_modules(__path__):
    if module.name.endswith("_classifier"):
        import_module(f"{__name__}.{module.name}")

__all__ = [
    "DOC_TYPES", "CachedClassifier", "Classification", "DocumentClassifier", "FileSample",
    "create_classifier", "register_classifier", "registered_classifiers",
]
