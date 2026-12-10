import asyncio
import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.dependencies import get_conversation_store, get_review_service
from app.main import app
from src.agents.progress import ProgressStep
from src.config import load_app_config
from src.errors import ConfigError
from src.models import Citation, Finding, ReviewResult
from src.utils.checkpointer.conversation_store import MemoryConversationStore

client = TestClient(app)


class FakeService:
    async def review(self, question: str, conversation_id: str, on_step=None) -> ReviewResult:
        if on_step:
            on_step(ProgressStep(kind="delegate", agent="Orchestrator", text="→ Spending analyst: look", at=0.1))
        return ReviewResult(answer=f"answer to {question}", findings=[], rejected=[])


@pytest.fixture(autouse=True)
def fake_service():
    # Tests must never call a real model
    app.dependency_overrides[get_review_service] = FakeService
    yield
    app.dependency_overrides.clear()


def test_health():
    assert client.get("/health").json() == {"status": "ok"}


def test_review_returns_answer():
    response = client.post("/reviews", json={"question": "Review contract 36C77624C0113"})
    assert response.status_code == 200
    assert "36C77624C0113" in response.json()["answer"]


def test_review_rejects_oversized_question():
    assert client.post("/reviews", json={"question": "x" * 1001}).status_code == 422


def test_setup_problem_is_reported():
    def broken():
        raise ConfigError("OPENAI_API_KEY is not set. Add it to .env.")

    app.dependency_overrides[get_review_service] = broken
    response = client.post("/reviews", json={"question": "Review something"})
    assert response.status_code == 503
    assert "OPENAI_API_KEY" in response.json()["detail"]


def test_conversation_id_is_created_then_reused():
    first = client.post("/reviews", json={"question": "hello"}).json()["conversation_id"]
    again = client.post("/reviews", json={"question": "more", "conversation_id": first})
    assert again.json()["conversation_id"] == first


def test_review_rejects_bad_conversation_id():
    body = {"question": "hello", "conversation_id": "not-a-uuid"}
    assert client.post("/reviews", json=body).status_code == 422


def test_startup_opens_the_checkpointer(monkeypatch):
    # Memory storage and no tracing, so this test needs no database or MLflow
    config = load_app_config()
    memory = config.model_copy(update={
        "checkpointer": "memory", "tracing": config.tracing.model_copy(update={"backend": "none"}),
    })
    monkeypatch.setattr("app.main.load_app_config", lambda: memory)
    # The with-block runs the app's startup and shutdown
    with TestClient(app):
        assert app.state.checkpointer is not None and app.state.conversations is not None


# ---- conversation list

@pytest.fixture
def store():
    memory = MemoryConversationStore()
    app.dependency_overrides[get_conversation_store] = lambda: memory
    return memory


def test_conversations_are_listed_newest_first_and_can_be_opened(store):
    first, second = str(uuid4()), str(uuid4())
    finding = Finding(claim="c", citations=[Citation(source="s", record_id="r1")])
    asyncio.run(store.add_turn(first, "Review contract 36C26124C0093", ReviewResult(answer="a1", findings=[finding], rejected=[])))
    asyncio.run(store.add_turn(second, "Another one", ReviewResult(answer="b1", findings=[], rejected=[])))
    asyncio.run(store.add_turn(first, "And its amendments?", ReviewResult(answer="a2", findings=[], rejected=[])))

    listed = client.get("/conversations").json()["conversations"]
    assert [(c["id"], c["title"], c["turns"]) for c in listed] == [
        (first, "Review contract 36C26124C0093", 2), (second, "Another one", 1)]
    turns = client.get(f"/conversations/{first}").json()["turns"]
    assert [t["question"] for t in turns] == ["Review contract 36C26124C0093", "And its amendments?"]
    assert turns[0]["findings"][0]["citations"][0]["record_id"] == "r1"


def test_unknown_or_malformed_conversation_ids(store):
    assert client.get(f"/conversations/{uuid4()}").status_code == 404
    assert client.get("/conversations/not-a-uuid").status_code == 422
    assert client.get("/conversations?limit=0").status_code == 422


def stream_lines(response) -> list[dict]:
    return [json.loads(line) for line in response.iter_lines() if line and '"tick"' not in line]


def test_stream_accepts_then_follows_the_turn_to_idle():
    with client.stream("POST", "/reviews/stream", json={"question": "hello"}) as response:
        assert response.status_code == 200
        lines = stream_lines(response)
    types = [line["type"] for line in lines]
    assert types[0] == "accepted" and types[-1] == "idle"
    assert ["started", "step", "finished"] == [t for t in types if t in ("started", "step", "finished")]
    finished = next(line for line in lines if line["type"] == "finished")
    assert finished["answer"] == "answer to hello"
    assert finished["conversation_id"] == lines[0]["conversation_id"]


def test_stream_reports_a_failed_turn_without_details():
    class Broken:
        async def review(self, question, conversation_id, on_step=None):
            raise RuntimeError("secret internals")

    app.dependency_overrides[get_review_service] = Broken
    with client.stream("POST", "/reviews/stream", json={"question": "hello"}) as response:
        failed = [line for line in stream_lines(response) if line["type"] == "failed"]
    assert failed == [{"type": "failed", "question": "hello", "detail": "The review failed. See the API log."}]
    assert client.post("/reviews", json={"question": "hello"}).status_code == 502


def test_following_or_stopping_an_idle_conversation():
    conversation_id = uuid4()
    with client.stream("GET", f"/reviews/{conversation_id}/stream") as response:
        assert stream_lines(response) == [{"type": "idle"}]
    assert client.post(f"/reviews/{conversation_id}/cancel").json() == {"stopped": False}
