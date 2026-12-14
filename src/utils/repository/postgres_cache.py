"""Postgres cache of API responses."""

from psycopg.types.json import Jsonb

from src.utils.repository.base import CacheEntry, CacheRepository
from src.utils.repository.postgres_database import PostgresDatabase


class PostgresCacheRepository(CacheRepository):
    def __init__(self, database: PostgresDatabase) -> None:
        self._database = database

    def get(self, key: str) -> CacheEntry | None:
        with self._database.connect() as db:
            row = db.execute(
                "SELECT payload, fetched_at FROM cache.api_responses WHERE key = %s", (key,)
            ).fetchone()
        return CacheEntry.model_validate(row) if row else None

    def put(self, key: str, payload: dict | list) -> None:
        # Replace, don't append: a refresh must not leave the old copy behind
        with self._database.connect() as db:
            db.execute(
                "INSERT INTO cache.api_responses (key, payload, fetched_at) VALUES (%s, %s, now()) "
                "ON CONFLICT (key) DO UPDATE SET payload = EXCLUDED.payload, fetched_at = now()",
                (key, Jsonb(payload)),
            )
