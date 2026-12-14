import asyncio
import os
from uuid import uuid4

import pytest
import yaml

from src.agents.graph import build_review_graph
from src.agents.orchestrator import Orchestrator
from src.agents.verifier import CitationVerifier
from src.config import CONFIG_PATH, Settings, load_app_config
from src.errors import ConfigError
from src.models import Citation, Finding, InvestigationResult, Rejection, ReviewResult, Source
from src.review_service import ReviewService
from src.utils.checkpointer import create_checkpointer_provider


def settings(**values) -> Settings:
    return Settings(_env_file=None, **values)


def config_with(checkpointer: str):
    return load_app_config().model_copy(update={"checkpointer": checkpointer})


def test_unknown_checkpointer():
    with pytest.raises(ConfigError, match="Unknown checkpointer 'nope'"):
        create_checkpointer_provider(settings(), config_with("nope"))


def test_compose_database_matches_config():
    # Compose cannot read config.yaml, so the values exist twice; catch them drifting apart
    db = load_app_config().postgres
    compose = yaml.safe_load((CONFIG_PATH.parent.parent / "docker-compose.yml").read_text())
    service = compose["services"]["postgres"]

    assert service["environment"] == {
        "POSTGRES_DB": db.database,
        "POSTGRES_USER": db.user,
        "POSTGRES_PASSWORD": db.password.get_secret_value(),
    }
    assert service["ports"] == [f"127.0.0.1:{db.port}:5432"]


class OnceOnly(Orchestrator):
    """Retrieves a record only when told to, so later turns depend on saved evidence."""

    def __init__(self, retrieve: bool) -> None:
        self.retrieve = retrieve

    async def investigate(self, question, rejected):
        claim = Finding(claim=question or "retry", citations=[Citation(source="s", record_id="r1")])
        return InvestigationResult(findings=[claim], evidence={"r1": "x"} if self.retrieve else {})


@pytest.mark.skipif(
    not os.getenv("TEST_POSTGRES"), reason="set TEST_POSTGRES=1 with a database running"
)
def test_state_survives_a_restart_in_postgres():
    env = Settings()
    conversation = f"test-{os.urandom(8).hex()}"

    async def turn(question, retrieve):
        # A fresh pool, saver and graph each time, like a restarted API
        async with create_checkpointer_provider(env, config_with("postgres")).open() as storage:
            saver = storage.checkpointer
            graph = build_review_graph(OnceOnly(retrieve), CitationVerifier(), saver)
            try:
                return await ReviewService(graph).review(question, conversation)
            finally:
                if not retrieve:
                    await saver.adelete_thread(conversation)

    asyncio.run(turn("first", retrieve=True))
    second = asyncio.run(turn("second", retrieve=False))

    # Passes verification only if turn one's evidence came back from the database
    assert [f.claim for f in second.findings] == ["second"]


@pytest.mark.skipif(
    not os.getenv("TEST_POSTGRES"), reason="set TEST_POSTGRES=1 with a database running"
)
def test_conversation_list_survives_a_restart_in_postgres():
    conversation = str(uuid4())
    finding = Finding(claim="grew 216%", citations=[Citation(source="s", record_id="r1")])

    async def go():
        async with create_checkpointer_provider(Settings(), config_with("postgres")).open() as storage:
            first = ReviewResult(answer="a1", findings=[finding], rejected=[Rejection(finding=finding, reason="x")],
                                 sources=[Source(number=1, record_id="r1", kind="other", label="Record one")])
            await storage.conversations.add_turn(conversation, "First   question\nabout X", first)
            await storage.conversations.add_turn(conversation, "second", ReviewResult(answer="a2", findings=[], rejected=[]))
        # A fresh pool, like a restarted API
        async with create_checkpointer_provider(Settings(), config_with("postgres")).open() as storage:
            listed = [c for c in await storage.conversations.recent(200) if c.id == conversation]
            turns = await storage.conversations.turns(conversation)
            missing = await storage.conversations.turns(str(uuid4()))
            async with storage.checkpointer.conn.connection() as db:  # clean up the test rows
                await db.execute("DELETE FROM chat.conversations WHERE id = %s", (conversation,))
        return listed, turns, missing

    listed, turns, missing = asyncio.run(go())
    assert [(c.title, c.turns) for c in listed] == [("First question about X", 2)]
    assert [(t.question, t.answer, t.rejected_count) for t in turns] == [
        ("First   question\nabout X", "a1", 1), ("second", "a2", 0)]
    assert turns[0].findings == [finding] and missing is None
    assert [s.label for s in turns[0].sources] == ["Record one"]


def test_each_review_turn_is_added_to_the_conversation_list():
    from src.utils.checkpointer.conversation_store import MemoryConversationStore
    from src.utils.checkpointer.memory_checkpointer import build_memory_saver

    store = MemoryConversationStore()
    graph = build_review_graph(OnceOnly(retrieve=True), CitationVerifier(), build_memory_saver())
    service = ReviewService(graph, store)
    asyncio.run(service.review("first", "c1"))
    asyncio.run(service.review("second", "c1"))
    turns = asyncio.run(store.turns("c1"))
    assert [t.question for t in turns] == ["first", "second"]
    assert [f.claim for f in turns[0].findings] == ["first"]
    assert [s.record_id for s in turns[0].sources] == ["r1"]


def test_a_failed_save_does_not_lose_the_answer():
    from src.utils.checkpointer.conversation_store import MemoryConversationStore
    from src.utils.checkpointer.memory_checkpointer import build_memory_saver

    class Broken(MemoryConversationStore):
        async def add_turn(self, *args):
            raise RuntimeError("database down")

    graph = build_review_graph(OnceOnly(retrieve=True), CitationVerifier(), build_memory_saver())
    result = asyncio.run(ReviewService(graph, Broken()).review("first", "c1"))
    assert [f.claim for f in result.findings] == ["first"]


@pytest.mark.skipif(not os.getenv("TEST_POSTGRES"), reason="set TEST_POSTGRES=1 with a database running")
def test_the_first_agent_mode_wins_in_postgres():
    async def go():
        new, old = str(uuid4()), str(uuid4())
        async with create_checkpointer_provider(Settings(), config_with("postgres")).open() as storage:
            store = storage.conversations
            await store.add_turn(old, "before the choice existed", ReviewResult(answer="a", findings=[], rejected=[]))
            modes = [await store.lock_mode(new, "single"), await store.lock_mode(new, "multi"),
                     await store.lock_mode(old, "single"), await store.mode(str(uuid4()))]
            async with storage.checkpointer.conn.connection() as db:  # clean up the test rows
                await db.execute("DELETE FROM chat.conversations WHERE id = %s", (old,))
                await db.execute("DELETE FROM chat.conversation_modes WHERE conversation_id IN (%s, %s)", (new, old))
        return modes

    assert asyncio.run(go()) == ["single", "single", "multi", "multi"]
