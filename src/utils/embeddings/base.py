from abc import ABC, abstractmethod
from collections.abc import Callable

from src.config import AppConfig, Settings
from src.errors import ConfigError

# provider name -> class. Filled by @register_embedder, never edited by hand.
_REGISTRY: dict[str, type["BaseEmbedder"]] = {}


class BaseEmbedder(ABC):
    """Turns text into vectors. One subclass per provider; settings come from config.yaml."""

    def __init__(self, settings: Settings, config: AppConfig) -> None:
        self.settings = settings
        self.options = config.embeddings

    @abstractmethod
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    @abstractmethod
    def embed_query(self, text: str) -> list[float]: ...


def register_embedder(name: str) -> Callable[[type[BaseEmbedder]], type[BaseEmbedder]]:
    """Class decorator. `name` is what embeddings.provider in config.yaml uses."""

    def decorator(cls: type[BaseEmbedder]) -> type[BaseEmbedder]:
        if name in _REGISTRY:
            raise ValueError(f"Embedder '{name}' is registered twice.")
        _REGISTRY[name] = cls
        return cls

    return decorator


def registered_embedders() -> list[str]:
    return sorted(_REGISTRY)


def create_embedder(settings: Settings, config: AppConfig) -> BaseEmbedder:
    name = config.embeddings.provider
    if name not in _REGISTRY:
        raise ConfigError(f"Unknown embeddings.provider '{name}'. Choose from: {', '.join(registered_embedders())}.")
    return _REGISTRY[name](settings, config)
