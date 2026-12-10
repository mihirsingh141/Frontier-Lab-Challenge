"""Database access behind base classes; the backend is chosen by database_backend in config."""

from importlib import import_module
from pkgutil import iter_modules

from src.utils.repository.base import (
    CacheEntry,
    CacheRepository,
    DatabaseBackend,
    IngestRepository,
    ReadOnlySqlRepository,
    RunInProgress,
    SolicitationRepository,
    SqlRejected,
    SqlResult,
    create_backend,
    register_backend,
)

# Import every *_repository.py so its @register_backend runs (same pattern as llm_provider)
for module in iter_modules(__path__):
    if module.name.endswith("_repository"):
        import_module(f"{__name__}.{module.name}")

__all__ = [
    "CacheEntry", "CacheRepository", "DatabaseBackend", "IngestRepository",
    "ReadOnlySqlRepository", "RunInProgress", "SolicitationRepository", "SqlRejected", "SqlResult",
    "create_backend", "register_backend",
]
