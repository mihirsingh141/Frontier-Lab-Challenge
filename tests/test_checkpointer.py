import asyncio
import os

import pytest
import yaml

from src.agents.graph import build_review_graph
from src.agents.orchestrator import Orchestrator
from src.agents.verifier import CitationVerifier
from src.config import CONFIG_PATH, Settings, load_app_config
from src.errors import ConfigError
from src.models import Citation, Finding, InvestigationResult
from src.review_service import ReviewService
from src.utils.checkpointer import create_checkpointer_provider


def settings(**values) -> Settings:
    return Settings(_env_file=None, **values)


def test_unknown_checkpointer():
    with pytest.raises(ConfigError, match="Unknown CHECKPOINTER"):
        create_checkpointer_provider(settings(checkpointer="nope"), load_app_config())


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
    env = Settings(checkpointer="postgres")
    conversation = f"test-{os.urandom(8).hex()}"

    async def turn(question, retrieve):
        # A fresh pool, saver and graph each time, like a restarted API
        async with create_checkpointer_provider(env, load_app_config()).open() as saver:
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
