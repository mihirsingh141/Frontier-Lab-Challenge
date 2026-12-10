from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable

from src.config import AppConfig, Settings
from src.errors import ConfigError
from src.utils.store.models import Document, StoreHit

_REGISTRY: dict[str, type["BaseLexicalStore"]] = {}


class BaseLexicalStore(ABC):
    """Keyword search (BM25 or similar). Settings come from the lexical_store block of config.yaml."""

    def __init__(self, settings: Settings, config: AppConfig, index: str | None = None) -> None:
        self.settings = settings
        self.index_name = index or config.lexical_store.index  # one backend can serve several indices
        self.options = config.lexical_store

    @abstractmethod
    def replace_all(self, documents: Iterable[Document]) -> None:
        """Rebuild from scratch. Searches keep working until the new copy is complete."""

    @abstractmethod
    def search(self, query: str, limit: int, filters: dict[str, str | int] | None = None) -> list[StoreHit]:
        """Best matches by keywords, optionally limited to documents whose metadata equals `filters`."""

    @abstractmethod
    def count(self) -> int: ...

    @abstractmethod
    def values(self, field: str, filters: dict[str, str | int] | None = None) -> list[str]:
        """Distinct values of one metadata field, for example every rulebook."""

    @abstractmethod
    def fetch(self, filters: dict[str, str | int], limit: int, sort: str | None = None) -> list[StoreHit]:
        """Documents whose metadata equals `filters`, with no query. `sort` names a metadata
        field to order by; a leading "-" means descending (e.g. "-page")."""


def register_lexical_store(name: str) -> Callable[[type[BaseLexicalStore]], type[BaseLexicalStore]]:
    def decorator(cls: type[BaseLexicalStore]) -> type[BaseLexicalStore]:
        if name in _REGISTRY:
            raise ValueError(f"Lexical store '{name}' is registered twice.")
        _REGISTRY[name] = cls
        return cls

    return decorator


def registered_lexical_stores() -> list[str]:
    return sorted(_REGISTRY)


def create_lexical_store(settings: Settings, config: AppConfig, index: str | None = None) -> BaseLexicalStore:
    name = config.lexical_store.backend
    if name not in _REGISTRY:
        raise ConfigError(
            f"Unknown lexical_store.backend '{name}'. Choose from: {', '.join(registered_lexical_stores())}."
        )
    return _REGISTRY[name](settings, config, index)
