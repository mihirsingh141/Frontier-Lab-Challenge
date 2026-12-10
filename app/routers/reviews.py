import json
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.dependencies import get_review_service, get_turn_runner
from app.models.review import ReviewRequest, ReviewResponse
from app.turn_runner import ConversationBusy, TurnFailed, TurnRunner
from src.agents.progress import ProgressStep
from src.models import ReviewResult
from src.review_service import ReviewService

router = APIRouter(prefix="/reviews", tags=["reviews"])

FAILED = "The review failed. See the API log."  # details go to the log, not to the caller
BUSY = "This conversation is still answering an earlier question. Try again when it has finished."


def start_turn(runner: TurnRunner, service: ReviewService, request: ReviewRequest):
    # Random IDs are hard to guess, but there is no authentication yet
    conversation_id = request.conversation_id or uuid4()
    try:
        events = runner.start(service, request.question, str(conversation_id))
    except ConversationBusy as error:
        raise HTTPException(409, BUSY) from error
    return conversation_id, events


def response_for(conversation_id: UUID, result: ReviewResult) -> ReviewResponse:
    return ReviewResponse(
        conversation_id=conversation_id,
        answer=result.answer, findings=result.findings, sources=result.sources,
        rejected_count=len(result.rejected),
    )


@router.post("", response_model=ReviewResponse)
async def create_review(
    request: ReviewRequest,
    service: ReviewService = Depends(get_review_service),
    runner: TurnRunner = Depends(get_turn_runner),
) -> ReviewResponse:
    """Answer one question and return when done (used by the evaluation and tests)."""
    conversation_id, events = start_turn(runner, service, request)
    while True:
        event = await events.get()
        if isinstance(event, ReviewResult):
            return response_for(conversation_id, event)
        if isinstance(event, TurnFailed):
            raise HTTPException(502, FAILED)


@router.post("/stream")
async def stream_review(
    request: ReviewRequest,
    service: ReviewService = Depends(get_review_service),
    runner: TurnRunner = Depends(get_turn_runner),
) -> StreamingResponse:
    """Answer one question, sending one JSON line per step as it happens, then a last line
    with the result: {"type": "step", ...}, then {"type": "result", ...} or {"type": "error"}.
    If the caller disconnects, the turn still finishes and is saved."""
    # Started before the response begins, so a busy conversation still gets a plain 409
    conversation_id, events = start_turn(runner, service, request)

    async def lines() -> AsyncIterator[str]:
        while True:
            event = await events.get()
            if isinstance(event, ProgressStep):
                yield json.dumps({"type": "step", **event.model_dump()}) + "\n"
            elif isinstance(event, ReviewResult):
                body = response_for(conversation_id, event).model_dump(mode="json")
                yield json.dumps({"type": "result", **body}) + "\n"
                return
            else:
                yield json.dumps({"type": "error", "detail": FAILED}) + "\n"
                return

    return StreamingResponse(lines(), media_type="application/x-ndjson")
