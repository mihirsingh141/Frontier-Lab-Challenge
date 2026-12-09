import pytest
from fastapi.testclient import TestClient

from app.dependencies import get_review_service
from app.main import app
from src.errors import ConfigError
from src.models import ReviewResult

client = TestClient(app)


class FakeService:
    async def review(self, question: str, conversation_id: str) -> ReviewResult:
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


def test_startup_opens_the_checkpointer():
    # The with-block runs the app's startup and shutdown
    with TestClient(app):
        assert app.state.checkpointer is not None
