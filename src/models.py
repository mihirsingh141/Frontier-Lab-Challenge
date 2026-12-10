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


class Source(BaseModel):
    """A cited record, described for a person. Built by code from the stored tool result,
    never written by the model, so the label and link say what was really retrieved."""

    number: int  # what the answer's [n] markers point to
    record_id: str  # kept for audit: the exact record the verifier checked
    kind: str  # award, modifications, query, rule, document or other
    label: str  # e.g. "Award 36C24424C0031 · RBVETCO, LLC"
    detail: str = ""  # e.g. "USAspending award record" or the SQL query
    url: str = ""  # only links this code built from a known source


class ReviewResult(BaseModel):
    answer: str
    findings: list[Finding]
    rejected: list[Rejection]
    sources: list[Source] = []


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
    sources: list[Source] = []
    rejected_count: int = 0
    created_at: datetime
