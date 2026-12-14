"""Runs the agents' SQL on Postgres as the read-only role."""

import psycopg
from psycopg import sql

from src.utils.repository.base import ReadOnlySqlRepository, SqlRejected, SqlResult
from src.utils.repository.postgres_database import PostgresDatabase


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
