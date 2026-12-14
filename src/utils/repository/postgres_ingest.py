"""Postgres storage for ingestion runs and the awards they load."""

import psycopg
from psycopg.types.json import Jsonb

from src.ingest.awards.models import AwardResult, IngestRun, IngestScope
from src.utils.repository.base import IngestRepository, RunInProgress
from src.utils.repository.postgres_database import SQL_DIR, PostgresDatabase

# A "running" run with no progress for this long is assumed to have died
STALE_AFTER = "10 minutes"
FAILURES_SHOWN = 20


class PostgresIngestRepository(IngestRepository):
    def __init__(self, database: PostgresDatabase) -> None:
        self._database = database

    def create_run(self, scope: IngestScope) -> int:
        self._database.initialize()
        try:
            with self._database.connect() as db:
                self._expire_stale(db)
                row = db.execute(
                    "INSERT INTO meta.ingest_runs (dataset, status, scope) "
                    "VALUES (%s, 'running', %s) RETURNING run_id",
                    (scope.dataset, Jsonb(scope.model_dump(mode="json"))),
                ).fetchone()
        except psycopg.errors.UniqueViolation as error:
            raise RunInProgress("Another ingestion is already running.") from error
        return row["run_id"]

    def restart_run(self, run_id: int) -> None:
        try:
            with self._database.connect() as db:
                self._expire_stale(db)
                db.execute(
                    "UPDATE meta.ingest_runs SET status = 'running', error = NULL, "
                    "finished_at = NULL, updated_at = now() "
                    "WHERE run_id = %s AND status = 'failed'",
                    (run_id,),
                )
        except psycopg.errors.UniqueViolation as error:
            raise RunInProgress("Another ingestion is already running.") from error

    @staticmethod
    def _expire_stale(db: psycopg.Connection) -> None:
        db.execute(
            "UPDATE meta.ingest_runs SET status = 'failed', error = 'interrupted', "
            "finished_at = now() "
            f"WHERE status = 'running' AND updated_at < now() - interval '{STALE_AFTER}'"
        )

    def get_run(self, run_id: int) -> IngestRun | None:
        self._database.initialize()
        with self._database.connect() as db:
            run = db.execute(
                "SELECT run_id, dataset, status, scope, error, "
                "  (SELECT count(*) FROM meta.ingest_awards WHERE run_id = r.run_id) AS awards_found, "
                "  (SELECT count(*) FROM meta.ingest_awards WHERE run_id = r.run_id "
                "     AND status = 'done') AS awards_loaded, "
                "  (SELECT count(*) FROM meta.ingest_awards WHERE run_id = r.run_id "
                "     AND status = 'failed') AS awards_failed "
                "FROM meta.ingest_runs r WHERE run_id = %s",
                (run_id,),
            ).fetchone()
            if run is None:
                return None
            failures = db.execute(
                "SELECT award_id, stage, error, attempts FROM meta.ingest_awards "
                "WHERE run_id = %s AND status = 'failed' ORDER BY award_id LIMIT %s",
                (run_id, FAILURES_SHOWN),
            ).fetchall()
        return IngestRun.model_validate({**run, "failures": failures})

    def register_awards(self, run_id: int, award_ids: list[str]) -> None:
        with self._database.connect() as db, db.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO meta.ingest_awards (run_id, award_id) VALUES (%s, %s) "
                "ON CONFLICT (run_id, award_id) DO NOTHING",
                [(run_id, award_id) for award_id in award_ids],
            )
            db.execute("UPDATE meta.ingest_runs SET updated_at = now() WHERE run_id = %s", (run_id,))

    def unfinished_award_ids(self, run_id: int) -> list[str]:
        with self._database.connect() as db:
            rows = db.execute(
                "SELECT award_id FROM meta.ingest_awards "
                "WHERE run_id = %s AND status <> 'done' ORDER BY award_id",
                (run_id,),
            )
            return [row["award_id"] for row in rows]

    def save_award(self, run_id: int, result: AwardResult) -> None:
        # Raw data and status change together, so a crash leaves them consistent
        with self._database.connect() as db:
            db.execute(
                "INSERT INTO raw.awards (run_id, award_id, detail, transactions) "
                "VALUES (%s, %s, %s, %s) ON CONFLICT (run_id, award_id) DO NOTHING",
                (run_id, result.award_id, Jsonb(result.detail), Jsonb(result.transactions)),
            )
            db.execute(
                "UPDATE meta.ingest_awards SET status = 'done', stage = NULL, error = NULL, "
                "attempts = attempts + 1, worker = %s, duration_ms = %s, finished_at = now() "
                "WHERE run_id = %s AND award_id = %s",
                (result.worker, result.duration_ms, run_id, result.award_id),
            )
            db.execute("UPDATE meta.ingest_runs SET updated_at = now() WHERE run_id = %s", (run_id,))

    def record_failure(self, run_id: int, result: AwardResult) -> None:
        with self._database.connect() as db:
            db.execute(
                "UPDATE meta.ingest_awards SET status = 'failed', stage = %s, error = %s, "
                "attempts = attempts + 1, worker = %s, duration_ms = %s, finished_at = now() "
                "WHERE run_id = %s AND award_id = %s",
                (result.stage, (result.error or "")[:500], result.worker, result.duration_ms,
                 run_id, result.award_id),
            )
            db.execute("UPDATE meta.ingest_runs SET updated_at = now() WHERE run_id = %s", (run_id,))

    def publish(self, run_id: int) -> None:
        statements = (SQL_DIR / "transform.sql").read_text()
        # One database transaction: readers never see a half-built run
        with self._database.connect() as db:
            for statement in statements.split(";"):
                if statement.strip():
                    db.execute(statement, {"run_id": run_id})
            db.execute(
                "UPDATE meta.ingest_runs SET status = 'succeeded', finished_at = now() "
                "WHERE run_id = %s",
                (run_id,),
            )

    def fail(self, run_id: int, error: str) -> None:
        with self._database.connect() as db:
            db.execute(
                "UPDATE meta.ingest_runs SET status = 'failed', error = %s, "
                "finished_at = now() WHERE run_id = %s",
                (error[:500], run_id),
            )
