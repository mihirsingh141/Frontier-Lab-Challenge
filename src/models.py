"""Domain models shared by the agents and the API. src/ owns them so it never imports app/."""

from datetime import datetime

from pydantic import BaseModel, Field


class Citation(BaseModel):
    source: str = Field(description="Where it came from, e.g. usaspending")
    record_id: str = Field(description="ID of the exact record or passage a tool returned")
    url: str = ""


class Finding(BaseModel):
    claim: str
    # Required: a claim without a source is not a valid finding
    citations: list[Citation] = Field(min_length=1)


class Rejection(BaseModel):
    finding: Finding
    reason: str


class InvestigationOutput(BaseModel):
    """What the orchestrator agent must return."""

    reply: str = Field(
        default="",
        description=(
            "Short chat text shown to the user: greetings, a question back, a refusal, or a "
            "one-line framing of the findings. No facts or figures of its own: every fact "
            "belongs in findings with a citation."
        ),
    )
    findings: list[Finding]


class InvestigationResult(BaseModel):
    reply: str = ""
    findings: list[Finding]
    # record_id -> text that tools actually returned during this run
    evidence: dict[str, str] = {}


class ReviewResult(BaseModel):
    answer: str
    findings: list[Finding]
    rejected: list[Rejection]


class ConversationSummary(BaseModel):
    """One entry in the conversation list."""

    id: str
    title: str  # the first question, shortened
    updated_at: datetime
    turns: int


class ConversationTurn(BaseModel):
    """One question and the checked answer, as the user saw it."""

    question: str
    answer: str
    findings: list[Finding] = []
    rejected_count: int = 0
    created_at: datetime
