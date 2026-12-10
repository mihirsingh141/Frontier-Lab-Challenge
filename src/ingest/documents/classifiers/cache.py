"""Remembers model labels between runs, so re-indexing does not pay to classify the same file twice."""

import hashlib
import json
from pathlib import Path

from src.ingest.documents.classifiers.base import Classification, DocumentClassifier


class CachedClassifier:
    """Wraps any classifier. Keyed by the file's content, so a changed file is classified again.
    Only model answers are kept: a fallback is retried next time, when the model may be back."""

    def __init__(self, inner: DocumentClassifier, path: Path) -> None:
        self._inner, self._path = inner, path
        self._saved: dict[str, dict] = json.loads(path.read_text()) if path.exists() else {}

    def classify(self, file_name: str, text: str, data: bytes) -> Classification:
        key = hashlib.sha256(data).hexdigest()
        if key in self._saved:
            return Classification(**self._saved[key])
        result = self._inner.classify(file_name, text)
        if result.method != "rules":
            self._saved[key] = result.__dict__
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._saved, indent=1))
        return result
