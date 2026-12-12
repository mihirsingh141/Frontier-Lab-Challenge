import asyncio
import json
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.dependencies import get_review_services, get_turn_runner
from app.model_choice import ReviewServices, UnknownModel
from app.models.review import CancelResponse, ReviewRequest, ReviewResponse, TokenUsage
from app.turn_runner import Event, Failed, Finished, Idle, Queued, QueueFull, Started, Stopped, TurnRunner
from src.agents.progress import ProgressStep
from src.config import load_app_config
from src.models import ReviewResult

router = APIRouter(prefix="/reviews", tags=["reviews"])

FAILED = "The review failed. See the API log."  # details go to the log, not to the caller
FULL = "Too many messages are already waiting in this conversation. Try again shortly."
TICK_SECONDS = 1.0  # a heartbeat line when nothing else happens, so a reader can react to Stop


def submit(runner: TurnRunner, services: ReviewServices, request: ReviewRequest):
    # Random IDs are hard to guess, but there is no authentication yet
    conversation_id = request.conversation_id or uuid4()
    try:
        # The model is picked per message; the conversation's memory carries over
        model = request.model or services.default()
        service = services.get(model, request.verification)
    except UnknownModel as error:
        raise HTTPException(422, str(error)) from error
    try:
        turn = runner.submit(service, request.question, str(conversation_id), model, request.handoff)
    except QueueFull as error:
        raise HTTPException(429, FULL) from error
    return conversation_id, turn


def token_usage(used: int) -> TokenUsage:
    budget = load_app_config().token_budget
    return TokenUsage(used=used, limit=budget.conversation_limit, warn_at=budget.warn_at)


def response_for(conversation_id: UUID, result: ReviewResult) -> ReviewResponse:
    return ReviewResponse(
        conversation_id=conversation_id,
        answer=result.answer, findings=result.findings, sources=result.sources,
        rejected_count=len(result.rejected),
        usage=token_usage(result.tokens_used), limit_reached=result.limit_reached,
    )


def as_json(conversation_id: UUID, event: Event | None) -> dict:
    match event:
        case None:
            return {"type": "tick"}
        case ProgressStep():
            return {"type": "step", **event.model_dump()}
        case Queued(questions):
            return {"type": "queued", "questions": questions}
        case Started(question, elapsed, model):
            return {"type": "started", "question": question, "elapsed": round(elapsed, 1), "model": model}
        case Finished(question, result):
            body = response_for(conversation_id, result).model_dump(mode="json")
            return {"type": "finished", "question": question, **body}
        case Stopped(question):
            return {"type": "stopped", "question": question}
        case Failed(question):
            return {"type": "failed", "question": question, "detail": FAILED}
        case Idle():
            return {"type": "idle"}


async def follow_lines(runner: TurnRunner, conversation_id: UUID, first: dict | None = None) -> AsyncIterator[str]:
    """JSON lines for one conversation until nothing is running or waiting in it."""
    events = runner.follow(str(conversation_id))
    try:
        if first is not None:
            yield json.dumps(first) + "\n"
        while True:
            try:
                event = await asyncio.wait_for(events.get(), TICK_SECONDS)
            except TimeoutError:
                event = None
            yield json.dumps(as_json(conversation_id, event)) + "\n"
            if isinstance(event, Idle):
                return
    finally:
        # Reached when the reader disconnects too. The turns carry on; only this listener goes.
        runner.unfollow(str(conversation_id), events)


@router.post("", response_model=ReviewResponse)
async def create_review(
    request: ReviewRequest,
    services: ReviewServices = Depends(get_review_services),
    runner: TurnRunner = Depends(get_turn_runner),
) -> ReviewResponse:
    """Answer one question and return when done (used by the evaluation and tests).
    If the conversation is busy, it waits its turn."""
    conversation_id, turn = submit(runner, services, request)
    outcome = await turn.outcome
    if isinstance(outcome, Finished):
        return response_for(conversation_id, outcome.result)
    if isinstance(outcome, Stopped):
        raise HTTPException(409, "The answer was stopped before it finished.")
    raise HTTPException(502, FAILED)


@router.post("/stream")
async def stream_review(
    request: ReviewRequest,
    services: ReviewServices = Depends(get_review_services),
    runner: TurnRunner = Depends(get_turn_runner),
) -> StreamingResponse:
    """Send a message and follow the conversation: it runs now, or after the messages ahead
    of it. Lines: accepted, then queued / started / step / finished / stopped / failed, with
    tick heartbeats, and idle last. If the caller disconnects, every turn still runs and is saved."""
    # Submitted before the response begins, so a full queue still gets a plain 429
    conversation_id, _ = submit(runner, services, request)
    accepted = {"type": "accepted", "conversation_id": str(conversation_id)}
    return StreamingResponse(follow_lines(runner, conversation_id, accepted), media_type="application/x-ndjson")


@router.get("/{conversation_id}/stream")
async def follow_conversation(
    conversation_id: UUID, runner: TurnRunner = Depends(get_turn_runner)
) -> StreamingResponse:
    """Follow a conversation without sending anything: the running turn's steps so far, then
    live. Just "idle" if nothing is running. The UI reconnects with this after every redraw."""
    return StreamingResponse(follow_lines(runner, conversation_id), media_type="application/x-ndjson")


@router.post("/{conversation_id}/cancel", response_model=CancelResponse)
async def cancel_conversation(
    conversation_id: UUID, runner: TurnRunner = Depends(get_turn_runner)
) -> CancelResponse:
    """Stop the running answer and drop waiting messages. What the agent did so far stays in
    its memory, and the stopped question is saved to the conversation."""
    return CancelResponse(stopped=runner.cancel(str(conversation_id)))
