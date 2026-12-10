from uuid import UUID

from pydantic import BaseModel, Field

from src.models import Finding, Source


class ReviewRequest(BaseModel):
    # Length cap: input validation before anything reaches a model
    question: str = Field(min_length=1, max_length=1000)
    # Omit to start a new conversation; send it back to continue one
    conversation_id: UUID | None = None


class ReviewResponse(BaseModel):
    conversation_id: UUID
    answer: str
    findings: list[Finding] = []
    sources: list[Source] = []  # what the answer's [n] markers point to
    rejected_count: int = 0


class CancelResponse(BaseModel):
    stopped: bool  # false if nothing was running or waiting
