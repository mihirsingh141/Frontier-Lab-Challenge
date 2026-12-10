from abc import ABC, abstractmethod
from collections.abc import Callable

from src.config import AppConfig, Settings
from src.errors import ConfigError

_REGISTRY: dict[str, type["BaseChunker"]] = {}


class BaseChunker(ABC):
    """Splits long text into pieces small enough to search precisely.
    Settings come from the chunking block of config.yaml."""

    def __init__(self, settings: Settings, config: AppConfig) -> None:
        self.settings = settings
        self.options = config.chunking

    @abstractmethod
    def split(self, text: str) -> list[str]:
        """Pieces in reading order. Short text comes back as one piece; empty text as none."""


def register_chunker(name: str) -> Callable[[type[BaseChunker]], type[BaseChunker]]:
    def decorator(cls: type[BaseChunker]) -> type[BaseChunker]:
        if name in _REGISTRY:
            raise ValueError(f"Chunker '{name}' is registered twice.")
        _REGISTRY[name] = cls
        return cls

    return decorator


def registered_chunkers() -> list[str]:
    return sorted(_REGISTRY)


def create_chunker(settings: Settings, config: AppConfig) -> BaseChunker:
    name = config.chunking.strategy
    if name not in _REGISTRY:
        raise ConfigError(f"Unknown chunking.strategy '{name}'. Choose from: {', '.join(registered_chunkers())}.")
    return _REGISTRY[name](settings, config)
