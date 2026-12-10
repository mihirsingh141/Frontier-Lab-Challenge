import logging
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException

from app.dependencies import get_review_service
from app.models.review import ReviewRequest, ReviewResponse
from src.review_service import ReviewService

router = APIRouter(prefix="/reviews", tags=["reviews"])
logger = logging.getLogger(__name__)


@router.post("", response_model=ReviewResponse)
async def create_review(
    request: ReviewRequest, service: ReviewService = Depends(get_review_service)
) -> ReviewResponse:
    # Random IDs are hard to guess, but there is no authentication yet
    conversation_id = request.conversation_id or uuid4()
    try:
        result = await service.review(request.question, str(conversation_id))
    except Exception as error:
        # Details go to the log, not to the caller
        logger.exception("Review failed")
        raise HTTPException(502, "The review failed. See the API log.") from error
    return ReviewResponse(
        conversation_id=conversation_id,
        answer=result.answer, findings=result.findings, sources=result.sources,
        rejected_count=len(result.rejected),
    )
