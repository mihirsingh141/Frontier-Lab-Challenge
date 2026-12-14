"""Connection details and one-time setup, shared by the Postgres repositories."""

from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row

from src.config import AppConfig, Settings

SQL_DIR = Path(__file__).parent / "sql" / "postgres"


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
