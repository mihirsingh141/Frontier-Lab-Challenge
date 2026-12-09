from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from src.utils.checkpointer.base import BaseCheckpointerProvider, register_checkpointer
from src.utils.checkpointer.serializer import build_serializer
from src.utils.repository.postgres_repository import postgres_conninfo


@register_checkpointer("postgres")
class PostgresCheckpointerProvider(BaseCheckpointerProvider):
    @asynccontextmanager
    async def open(self) -> AsyncIterator[AsyncPostgresSaver]:
        conninfo = postgres_conninfo(self.settings, self.config)
        pool = AsyncConnectionPool(
            conninfo,
            min_size=1,
            max_size=5,
            # autocommit and dict_row are required by the LangGraph saver
            kwargs={"autocommit": True, "row_factory": dict_row, "prepare_threshold": 0},
            # Replace connections that died, e.g. after a database restart
            check=AsyncConnectionPool.check_connection,
            open=False,
        )
        # wait=True: fail at startup if the database is unreachable
        await pool.open(wait=True, timeout=15)
        try:
            saver = AsyncPostgresSaver(pool, serde=build_serializer())
            await saver.setup()  # creates or migrates its tables; safe to repeat
            yield saver
        finally:
            await pool.close()
