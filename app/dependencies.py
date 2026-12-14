from functools import lru_cache

from fastapi import Request

from app.model_choice import ReviewServices
from app.turn_runner import TurnRunner
from src.config import load_app_config, settings
from src.ingest.awards.service import IngestService
from src.ingest.awards.wiring import build_ingest_service
from src.review_service import build_review_service
from src.utils.checkpointer.conversation_store import ConversationStore


def get_review_services(request: Request) -> ReviewServices:
    # Each model's service is built on first use, so a missing key doesn't stop the API
    # starting. The checkpointer was opened at startup and lives as long as the app.
    state = request.app.state
    if not hasattr(state, "review_services"):
        state.review_services = ReviewServices(
            lambda choice, verification, agent_mode: build_review_service(
                state.checkpointer, state.tools, state.conversations, state.tracer, choice, verification,
                agent_mode,
            ),
            load_app_config().models,
            settings,
        )
    return state.review_services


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
