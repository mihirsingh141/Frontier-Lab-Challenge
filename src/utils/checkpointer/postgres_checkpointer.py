from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from src.models import AgentMode, ConversationSummary, ConversationTurn, ReviewResult
from src.utils.checkpointer.base import BaseCheckpointerProvider, ChatStorage, register_checkpointer
from src.utils.checkpointer.conversation_store import ConversationStore, make_title
from src.utils.checkpointer.serializer import build_serializer
from src.utils.repository.postgres_repository import postgres_conninfo

# Its own schema: the read-only agent role is granted the `agent` schema only, so
# execute_sql can never read people's conversations
CONVERSATION_TABLES = """
CREATE SCHEMA IF NOT EXISTS chat;
CREATE TABLE IF NOT EXISTS chat.conversations (
    id uuid PRIMARY KEY,
    title text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS conversations_recent ON chat.conversations (updated_at DESC);
CREATE TABLE IF NOT EXISTS chat.turns (
    conversation_id uuid NOT NULL REFERENCES chat.conversations (id) ON DELETE CASCADE,
    turn integer NOT NULL,
    question text NOT NULL,
    answer text NOT NULL,
    findings jsonb NOT NULL DEFAULT '[]',
    rejected_count integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (conversation_id, turn)
);
ALTER TABLE chat.turns ADD COLUMN IF NOT EXISTS sources jsonb NOT NULL DEFAULT '[]';
ALTER TABLE chat.turns ADD COLUMN IF NOT EXISTS limit_reached text NOT NULL DEFAULT '';
-- Its own table: the mode is fixed when the first message is sent, before the conversation
-- (created with its first finished turn) exists
CREATE TABLE IF NOT EXISTS chat.conversation_modes (
    conversation_id uuid PRIMARY KEY,
    mode text NOT NULL
)
"""


class PostgresConversationStore(ConversationStore):
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    async def setup(self) -> None:
        # One statement at a time: the pool prepares statements, and a prepared
        # statement cannot hold several commands
        async with self._pool.connection() as db:
            for statement in CONVERSATION_TABLES.split(";"):
                if statement.strip():
                    await db.execute(statement)

    async def lock_mode(self, conversation_id: str, requested: AgentMode) -> AgentMode:
        # One statement decides, so two first messages sent together cannot pick differently.
        # A conversation that already has turns but no row predates the choice: multi.
        async with self._pool.connection() as db:
            await db.execute(
                """INSERT INTO chat.conversation_modes (conversation_id, mode)
                   SELECT %(id)s::uuid, CASE WHEN EXISTS (
                       SELECT 1 FROM chat.conversations WHERE id = %(id)s::uuid) THEN 'multi' ELSE %(mode)s END
                   ON CONFLICT (conversation_id) DO NOTHING""",
                {"id": conversation_id, "mode": requested},
            )
        return await self.mode(conversation_id)

    async def mode(self, conversation_id: str) -> AgentMode:
        async with self._pool.connection() as db:
            row = await (await db.execute(
                "SELECT mode FROM chat.conversation_modes WHERE conversation_id = %s", (conversation_id,)
            )).fetchone()
        return row["mode"] if row else "multi"

    async def add_turn(self, conversation_id: str, question: str, result: ReviewResult) -> None:
        async with self._pool.connection() as db, db.transaction():  # both rows or neither
            await db.execute(
                """INSERT INTO chat.conversations (id, title) VALUES (%s, %s)
                   ON CONFLICT (id) DO UPDATE SET updated_at = now()""",
                (conversation_id, make_title(question)),
            )
            await db.execute(
                """INSERT INTO chat.turns
                       (conversation_id, turn, question, answer, findings, sources, rejected_count,
                        limit_reached)
                   SELECT %(id)s, coalesce(max(turn), 0) + 1, %(question)s, %(answer)s,
                          %(findings)s, %(sources)s, %(rejected)s, %(limit)s
                   FROM chat.turns WHERE conversation_id = %(id)s""",
                {
                    "id": conversation_id, "question": question, "answer": result.answer,
                    "findings": Jsonb([f.model_dump(mode="json") for f in result.findings]),
                    "sources": Jsonb([s.model_dump(mode="json") for s in result.sources]),
                    "rejected": len(result.rejected),
                    "limit": result.limit_reached,
                },
            )

    async def recent(self, limit: int) -> list[ConversationSummary]:
        async with self._pool.connection() as db:
            cursor = await db.execute(
                """SELECT c.id::text AS id, c.title, c.updated_at, count(t.turn) AS turns
                   FROM chat.conversations c
                   LEFT JOIN chat.turns t ON t.conversation_id = c.id
                   GROUP BY c.id
                   ORDER BY c.updated_at DESC
                   LIMIT %s""",
                (limit,),
            )
            return [ConversationSummary(**row) for row in await cursor.fetchall()]

    async def turns(self, conversation_id: str) -> list[ConversationTurn] | None:
        async with self._pool.connection() as db:
            found = await (await db.execute(
                "SELECT 1 FROM chat.conversations WHERE id = %s", (conversation_id,)
            )).fetchone()
            if not found:
                return None
            cursor = await db.execute(
                """SELECT question, answer, findings, sources, rejected_count, limit_reached,
                          created_at
                   FROM chat.turns WHERE conversation_id = %s ORDER BY turn""",
                (conversation_id,),
            )
            return [ConversationTurn(**row) for row in await cursor.fetchall()]


@register_checkpointer("postgres")
class PostgresCheckpointerProvider(BaseCheckpointerProvider):
    @asynccontextmanager
    async def open(self) -> AsyncIterator[ChatStorage]:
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
            conversations = PostgresConversationStore(pool)  # shares the pool
            await conversations.setup()
            yield ChatStorage(saver, conversations)
        finally:
            await pool.close()
