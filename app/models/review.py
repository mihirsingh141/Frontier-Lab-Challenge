from uuid import UUID

from pydantic import BaseModel, Field

from src.models import Finding


class ReviewRequest(BaseModel):
    # Length cap: input validation before anything reaches a model
    question: str = Field(min_length=1, max_length=1000)
    # Omit to start a new conversation; send it back to continue one
    conversation_id: UUID | None = None


class ReviewResponse(BaseModel):
    conversation_id: UUID
    answer: str
    findings: list[Finding] = []
    rejected_count: int = 0
