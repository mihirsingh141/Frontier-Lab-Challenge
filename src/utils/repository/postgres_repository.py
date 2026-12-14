"""The Postgres backend: hands out the Postgres implementation of each repository."""

from src.config import AppConfig, Settings
from src.utils.repository.base import (
    CacheRepository,
    DatabaseBackend,
    IngestRepository,
    ReadOnlySqlRepository,
    SolicitationRepository,
    register_backend,
)
from src.utils.repository.postgres_cache import PostgresCacheRepository
from src.utils.repository.postgres_database import PostgresDatabase
from src.utils.repository.postgres_ingest import PostgresIngestRepository
from src.utils.repository.postgres_read_only_sql import PostgresReadOnlySqlRepository
from src.utils.repository.postgres_solicitations import PostgresSolicitationRepository


@register_backend("postgres")
class PostgresBackend(DatabaseBackend):
    def __init__(self, settings: Settings, config: AppConfig) -> None:
        super().__init__(settings, config)
        self._database = PostgresDatabase(settings, config)

    def initialize(self) -> None:
        self._database.initialize()

    def ingest(self) -> IngestRepository:
        return PostgresIngestRepository(self._database)

    def cache(self) -> CacheRepository:
        return PostgresCacheRepository(self._database)

    def read_only_sql(self) -> ReadOnlySqlRepository:
        return PostgresReadOnlySqlRepository(self._database)

    def solicitations(self) -> SolicitationRepository:
        return PostgresSolicitationRepository(self._database)
