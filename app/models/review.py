from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from src.agents.verifier import Verification
from src.handoff import MAX_UPLOAD_CHARS, InvalidHandoff, check_handoff
from src.models import Finding, Source


class ReviewRequest(BaseModel):
    # Length cap: input validation before anything reaches a model
    question: str = Field(min_length=1, max_length=1000)
    # Omit to start a new conversation; send it back to continue one
    conversation_id: UUID | None = None
    # "provider/model" from GET /models; omit for the default. Can differ per message.
    model: str | None = Field(default=None, max_length=100)
    # simple: every finding cites a record a tool returned. deep: also, a model checks each
    # finding against the full text of its cited records (slower). Can differ per message.
    verification: Verification = "simple"
    # The text of a handoff file from GET /conversations/{id}/handoff, to start a new thread
    # from an earlier one. Checked here; the agent reads it as untrusted background.
    handoff: str | None = Field(default=None, max_length=MAX_UPLOAD_CHARS)

    @field_validator("handoff")
    @classmethod
    def handoff_is_ours(cls, text: str | None) -> str | None:
        try:
            return check_handoff(text) if text else None
        except InvalidHandoff as error:
            raise ValueError(str(error)) from error


class TokenUsage(BaseModel):
    used: int  # tokens this conversation has used in all
    limit: int
    warn_at: float  # share of the limit at which the UI warns


class ReviewResponse(BaseModel):
    conversation_id: UUID
    answer: str
    findings: list[Finding] = []
    sources: list[Source] = []  # what the answer's [n] markers point to
    rejected_count: int = 0
    usage: TokenUsage
    # "turn_limit": stopped at the per-answer limit. "conversation_limit": no room left in this one.
    limit_reached: str = ""


class CancelResponse(BaseModel):
    stopped: bool  # false if nothing was running or waiting


class ModelGroup(BaseModel):
    provider: str  # "openai"; a choice is "<provider>/<model>"
    label: str  # "OpenAI"
    models: list[str]


class ModelsResponse(BaseModel):
    default: str | None  # None if no provider has a key
    groups: list[ModelGroup]
