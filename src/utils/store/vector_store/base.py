from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable

from src.config import AppConfig, Settings
from src.errors import ConfigError
from src.utils.store.models import StoreHit, VectorDocument

_REGISTRY: dict[str, type["BaseVectorStore"]] = {}


class BaseVectorStore(ABC):
    """Nearest-neighbour search over embeddings. Settings come from the vector_store block of
    config.yaml; the vector size comes from the embeddings block."""

    def __init__(self, settings: Settings, config: AppConfig, index: str | None = None) -> None:
        self.settings = settings
        self.index_name = index or config.vector_store.index  # one backend can serve several indices
        self.options = config.vector_store
        self.dimensions = config.embeddings.dimensions

    @abstractmethod
    def replace_all(self, documents: Iterable[VectorDocument]) -> None:
        """Rebuild from scratch. Searches keep working until the new copy is complete."""

    @abstractmethod
    def search(self, vector: list[float], limit: int, filters: dict[str, str | int] | None = None) -> list[StoreHit]:
        """Closest documents, optionally limited to those whose metadata equals `filters`."""

    @abstractmethod
    def count(self) -> int: ...


def register_vector_store(name: str) -> Callable[[type[BaseVectorStore]], type[BaseVectorStore]]:
    def decorator(cls: type[BaseVectorStore]) -> type[BaseVectorStore]:
        if name in _REGISTRY:
            raise ValueError(f"Vector store '{name}' is registered twice.")
        _REGISTRY[name] = cls
        return cls

    return decorator


def registered_vector_stores() -> list[str]:
    return sorted(_REGISTRY)


def create_vector_store(settings: Settings, config: AppConfig, index: str | None = None) -> BaseVectorStore:
    name = config.vector_store.backend
    if name not in _REGISTRY:
        raise ConfigError(
            f"Unknown vector_store.backend '{name}'. Choose from: {', '.join(registered_vector_stores())}."
        )
    return _REGISTRY[name](settings, config, index)
