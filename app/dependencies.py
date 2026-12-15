from fastapi import Request

from app.model_choice import ReviewServices
from app.turn_runner import TurnRunner
from src.utils.checkpointer.conversation_store import ConversationStore


# Both are created at startup (see main.py), so two first requests cannot each make their own
def get_review_services(request: Request) -> ReviewServices:
    return request.app.state.review_services


def get_turn_runner(request: Request) -> TurnRunner:
    # One for the app: it knows which conversations have a turn running
    return request.app.state.turn_runner


def get_conversation_store(request: Request) -> ConversationStore:
    # Opened at startup with the checkpointer, from the same backend
    return request.app.state.conversations
