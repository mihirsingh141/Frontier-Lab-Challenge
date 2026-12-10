"""Postgres implementation of every repository. All Postgres-specific code lives here."""

from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from src.config import AppConfig, Settings
from src.ingest.awards.models import AwardResult, AwardSolicitation, IngestRun, IngestScope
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
    register_backend,
)

SQL_DIR = Path(__file__).parent / "sql" / "postgres"
# A "running" run with no progress for this long is assumed to have died
STALE_AFTER = "10 minutes"
FAILURES_SHOWN = 20


def postgres_conninfo(settings: Settings, config: AppConfig, read_only: bool = False) -> str:
    db = config.postgres
    user = db.readonly_user if read_only else db.user
    password = db.readonly_password if read_only else db.password
    # make_conninfo escapes values, so any password characters are safe
    return make_conninfo(
        host=settings.postgres_host or db.host,
        port=db.port,
        dbname=db.database,
        user=user,
        password=password.get_secret_value(),
        connect_timeout=5,
    )


class PostgresDatabase:
    """Connections and one-time setup, shared by the repositories."""

    def __init__(self, settings: Settings, config: AppConfig) -> None:
        self.config = config
        self.owner_conninfo = postgres_conninfo(settings, config)
        self.read_only_conninfo = postgres_conninfo(settings, config, read_only=True)
        self._initialized = False

    def connect(self) -> psycopg.Connection:
        # Short-lived connections: simple, and only one thread writes at a time
        return psycopg.connect(self.owner_conninfo, row_factory=dict_row)

    def initialize(self) -> None:
        if self._initialized:
            return
        db_config = self.config.postgres
        role = sql.Identifier(db_config.readonly_user)
        password = sql.Literal(db_config.readonly_password.get_secret_value())
        with self.connect() as db:
            db.execute((SQL_DIR / "schema.sql").read_text())
            exists = db.execute(
                "SELECT 1 FROM pg_roles WHERE rolname = %s", (db_config.readonly_user,)
            ).fetchone()
            verb = "ALTER" if exists else "CREATE"
            db.execute(sql.SQL(f"{verb} ROLE {{}} LOGIN PASSWORD {{}}").format(role, password))
            # Every session of this role is read-only, whatever the client asks for
            db.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(role))
            # It may see only the `agent` schema's views: no raw data, no chat checkpoints
            db.execute(sql.SQL("GRANT USAGE ON SCHEMA agent TO {}").format(role))
            db.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA agent TO {}").format(role))
        self._initialized = True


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


class PostgresReadOnlySqlRepository(ReadOnlySqlRepository):
    """Connects as the read-only role: its grants, not this code, are the safety boundary."""

    def __init__(self, database: PostgresDatabase) -> None:
        self._database = database

    def run(self, query: str, max_rows: int, timeout_seconds: float) -> SqlResult:
        try:
            with psycopg.connect(self._database.read_only_conninfo) as db:
                db.read_only = True  # also asked of the server for this transaction
                with db.cursor() as cursor:
                    # SET LOCAL lasts for this transaction only
                    cursor.execute(
                        sql.SQL("SET LOCAL statement_timeout = {}").format(
                            sql.Literal(int(timeout_seconds * 1000))
                        )
                    )
                    # prepare=True makes the server parse it as exactly one statement.
                    # Without it, "SELECT 1; DROP ..." would run as plain text.
                    cursor.execute(query, prepare=True)
                    columns = [column.name for column in cursor.description]
                    rows = cursor.fetchmany(max_rows + 1)
        except psycopg.errors.QueryCanceled as error:
            raise SqlRejected(f"Query took longer than {timeout_seconds:g}s and was stopped.") from error
        except psycopg.errors.Error as error:
            # First line only: enough to correct the query, no server internals
            raise SqlRejected(str(error).strip().splitlines()[0][:300]) from error
        return SqlResult(columns, rows[:max_rows], truncated=len(rows) > max_rows)


class PostgresSolicitationRepository(SolicitationRepository):
    def __init__(self, database: PostgresDatabase) -> None:
        self._database = database

    def solicitations(self, limit: int, only: list[str] | None = None) -> list[AwardSolicitation]:
        # One award per solicitation number (several awards can share one), lowest award id first
        query = """
            SELECT DISTINCT ON (solicitation) award_id, solicitation, awarded_on FROM (
                SELECT award_id,
                       detail -> 'latest_transaction_contract_data' ->> 'solicitation_identifier' AS solicitation,
                       (detail ->> 'date_signed')::date AS awarded_on
                FROM raw.awards
                WHERE run_id = (SELECT max(run_id) FROM meta.ingest_runs WHERE status = 'succeeded')
            ) a
            WHERE solicitation IS NOT NULL AND solicitation <> ''
              AND (%(only)s::text[] IS NULL OR solicitation = ANY(%(only)s))
            ORDER BY solicitation, award_id
        """
        with self._database.connect() as db:
            rows = db.execute(
                f"SELECT * FROM ({query}) s ORDER BY solicitation LIMIT %(limit)s", {"only": only or None, "limit": limit}
            ).fetchall()
        return [AwardSolicitation(award_id=r["award_id"], solicitation_number=r["solicitation"], awarded_on=r["awarded_on"]) for r in rows]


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
