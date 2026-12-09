"""The execute_sql tool's logic: light checks here, real protection in the database role."""

import hashlib
import re

from src.config import ToolsConfig
from src.mcp_server.errors import ToolInputError
from src.mcp_server.shaping import jsonable
from src.utils.repository import ReadOnlySqlRepository, SqlRejected

MAX_QUERY_CHARS = 4000
# Quick, friendly rejection. NOT the safety mechanism: the read-only role is.
READ_ONLY_START = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)


class SqlService:
    def __init__(self, repository: ReadOnlySqlRepository, config: ToolsConfig) -> None:
        self._repository = repository
        self._config = config

    def execute(self, query: str) -> dict:
        query = query.strip().rstrip(";").strip()
        if not query or len(query) > MAX_QUERY_CHARS:
            raise ToolInputError(f"Query must be between 1 and {MAX_QUERY_CHARS} characters.")
        if not READ_ONLY_START.match(query):
            raise ToolInputError("Only SELECT queries (optionally starting with WITH) are allowed.")
        try:
            result = self._repository.run(
                query, self._config.sql_max_rows, self._config.sql_timeout_seconds
            )
        except SqlRejected as error:
            raise ToolInputError(str(error)) from error
        limit = self._config.text_max_chars
        rows = [
            {column: jsonable(value, limit) for column, value in zip(result.columns, row, strict=True)}
            for row in result.rows
        ]
        digest = hashlib.sha1(" ".join(query.lower().split()).encode()).hexdigest()[:10]
        return {
            # Same query text gives the same ID, so repeated citations agree
            "record_id": f"sql:{digest}",
            "source": "Postgres, schema agent (baseline built from USAspending)",
            "query": query,
            "columns": result.columns,
            "rows": rows,
            "row_count": len(rows),
            "truncated": result.truncated,
        }
