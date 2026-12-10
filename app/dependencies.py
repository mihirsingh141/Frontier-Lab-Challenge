from functools import lru_cache

from fastapi import Request

from app.turn_runner import TurnRunner
from src.config import load_app_config, settings
from src.ingest.awards.service import IngestService
from src.ingest.awards.wiring import build_ingest_service
from src.review_service import ReviewService, build_review_service
from src.utils.checkpointer.conversation_store import ConversationStore


def get_review_service(request: Request) -> ReviewService:
    # Built once, on first request, so a missing model key doesn't stop the API starting.
    # The checkpointer was opened at startup and lives as long as the app.
    state = request.app.state
    if not hasattr(state, "review_service"):
        state.review_service = build_review_service(
            state.checkpointer, state.tools, state.conversations, state.tracer
        )
    return state.review_service


def get_turn_runner(request: Request) -> TurnRunner:
    # One for the app: it knows which conversations have a turn running
    state = request.app.state
    if not hasattr(state, "turn_runner"):
        state.turn_runner = TurnRunner()
    return state.turn_runner


def get_conversation_store(request: Request) -> ConversationStore:
    # Opened at startup with the checkpointer, from the same backend
    return request.app.state.conversations


@lru_cache  # one HTTP client and rate limiter for the whole process
def get_ingest_service() -> IngestService:
    return build_ingest_service(settings, load_app_config())
