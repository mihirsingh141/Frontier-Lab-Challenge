from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import date

from src.config import AppConfig, Settings
from src.errors import ConfigError
from src.ingest.documents.models import FetchedFile, SourceFile

_REGISTRY: dict[str, type["DocumentSource"]] = {}


class DocumentSource(ABC):
    """Where a solicitation's files come from. Chosen by documents.source in config.yaml."""

    def __init__(self, settings: Settings, config: AppConfig) -> None:
        self.settings = settings
        self.options = config.documents

    @abstractmethod
    def files(self, solicitation_number: str, awarded_on: date | None) -> list[SourceFile]:
        """The files of one solicitation's bid package. Empty if there are none."""

    @abstractmethod
    def fetch(self, file: SourceFile) -> FetchedFile:
        """The file's name and bytes."""


def register_document_source(name: str) -> Callable[[type[DocumentSource]], type[DocumentSource]]:
    def decorator(cls: type[DocumentSource]) -> type[DocumentSource]:
        if name in _REGISTRY:
            raise ValueError(f"Document source '{name}' is registered twice.")
        _REGISTRY[name] = cls
        return cls

    return decorator


def registered_document_sources() -> list[str]:
    return sorted(_REGISTRY)


def create_document_source(settings: Settings, config: AppConfig) -> DocumentSource:
    name = config.documents.source
    if name not in _REGISTRY:
        raise ConfigError(f"Unknown documents.source '{name}'. Choose from: {', '.join(registered_document_sources())}.")
    return _REGISTRY[name](settings, config)
