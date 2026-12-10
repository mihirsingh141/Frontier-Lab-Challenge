"""What the rest of the code may ask of a database. Each backend implements these."""

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel

from src.config import AppConfig, Settings
from src.errors import ConfigError
from src.ingest.awards.models import AwardResult, AwardSolicitation, IngestRun, IngestScope


class RunInProgress(Exception):
    pass


class SqlRejected(Exception):
    """A query was refused or failed. The message is safe to show to the model."""


@dataclass
class SqlResult:
    columns: list[str]
    rows: list[tuple]
    truncated: bool  # more rows existed than were returned


class CacheEntry(BaseModel):
    payload: dict | list
    fetched_at: datetime


class IngestRepository(ABC):
    @abstractmethod
    def create_run(self, scope: IngestScope) -> int: ...

    @abstractmethod
    def restart_run(self, run_id: int) -> None:
        """Mark a failed run as running again."""

    @abstractmethod
    def get_run(self, run_id: int) -> IngestRun | None: ...

    @abstractmethod
    def register_awards(self, run_id: int, award_ids: list[str]) -> None:
        """Record every award the search found as pending. Already-known ones are kept."""

    @abstractmethod
    def unfinished_award_ids(self, run_id: int) -> list[str]:
        """Awards that are pending or failed."""

    @abstractmethod
    def save_award(self, run_id: int, result: AwardResult) -> None: ...

    @abstractmethod
    def record_failure(self, run_id: int, result: AwardResult) -> None: ...

    @abstractmethod
    def publish(self, run_id: int) -> None:
        """Transform the run's raw data and mark it succeeded, all or nothing."""

    @abstractmethod
    def fail(self, run_id: int, error: str) -> None: ...


class CacheRepository(ABC):
    """Saved API responses, so repeated lookups don't repeat requests."""

    @abstractmethod
    def get(self, key: str) -> CacheEntry | None: ...

    @abstractmethod
    def put(self, key: str, payload: dict | list) -> None: ...


class ReadOnlySqlRepository(ABC):
    """Runs agent-written queries. Safety rests on the database account, not on parsing."""

    @abstractmethod
    def run(self, query: str, max_rows: int, timeout_seconds: float) -> SqlResult:
        """Raises SqlRejected for a refused or failed query."""


class SolicitationRepository(ABC):
    """Which solicitations the loaded awards came from."""

    @abstractmethod
    def solicitations(self, limit: int, only: list[str] | None = None) -> list[AwardSolicitation]:
        """Up to `limit` awards with different solicitation numbers, from the newest successful run,
        limited to `only` when given. Same order every time, so repeated runs pick the same awards."""


class DatabaseBackend(ABC):
    """Creates the repositories for one kind of database."""

    def __init__(self, settings: Settings, config: AppConfig) -> None:
        self.settings = settings
        self.config = config

    @abstractmethod
    def initialize(self) -> None:
        """Create schemas, tables, views and the read-only account. Safe to repeat."""

    @abstractmethod
    def ingest(self) -> IngestRepository: ...

    @abstractmethod
    def cache(self) -> CacheRepository: ...

    @abstractmethod
    def solicitations(self) -> SolicitationRepository: ...

    @abstractmethod
    def read_only_sql(self) -> ReadOnlySqlRepository: ...


_REGISTRY: dict[str, type[DatabaseBackend]] = {}


def register_backend(name: str) -> Callable:
    """Class decorator. `name` is what database_backend in config.yaml uses."""

    def decorator(cls: type[DatabaseBackend]) -> type[DatabaseBackend]:
        if name in _REGISTRY:
            raise ValueError(f"Database backend '{name}' is registered twice.")
        _REGISTRY[name] = cls
        return cls

    return decorator


def create_backend(settings: Settings, config: AppConfig) -> DatabaseBackend:
    name = config.database_backend
    if name not in _REGISTRY:
        raise ConfigError(f"Unknown database_backend '{name}'. Choose from: {', '.join(_REGISTRY)}.")
    return _REGISTRY[name](settings, config)
