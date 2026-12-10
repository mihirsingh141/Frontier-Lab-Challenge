from abc import ABC, abstractmethod
from collections.abc import Callable

from src.ingest.documents.models import Page

_REGISTRY: dict[str, "TextExtractor"] = {}


class TextExtractor(ABC):
    """Reads the text of one file type. Add a new type by adding a class, not by editing callers."""

    # True for formats that can hold scanned images, where little or no text means "not readable"
    may_be_scanned: bool = False

    @abstractmethod
    def extract(self, data: bytes) -> list[Page]:
        """Text by page. May be empty or nearly so for scanned files."""


def register_extractor(*extensions: str) -> Callable[[type[TextExtractor]], type[TextExtractor]]:
    def decorator(cls: type[TextExtractor]) -> type[TextExtractor]:
        for extension in extensions:
            if extension in _REGISTRY:
                raise ValueError(f"A text extractor for '{extension}' is registered twice.")
            _REGISTRY[extension] = cls()
        return cls

    return decorator


def extractor_for(file_name: str) -> TextExtractor | None:
    """The extractor for a file's extension, or None if the type is not supported."""
    return _REGISTRY.get(file_name.rsplit(".", 1)[-1].lower()) if "." in file_name else None


def supported_extensions() -> list[str]:
    return sorted(_REGISTRY)
