"""Domain models shared by the agents and the API. src/ owns them so it never imports app/."""

from datetime import datetime

from pydantic import BaseModel, Field


class Citation(BaseModel):
    source: str = Field(description="Where it came from, e.g. usaspending")
    record_id: str = Field(description="ID of the exact record or passage a tool returned")
    # No url: links are built by code from the records (see Source), never taken from the model


class Finding(BaseModel):
    claim: str
    # A claim needs a source, but that is checked by the verifier, not here: a schema
    # error would fail the whole answer, while a rejected claim is retried or dropped alone
    citations: list[Citation] = []


class Rejection(BaseModel):
    finding: Finding
    reason: str  # told to the orchestrator so it can fix the claim
    # A fixed label such as "wrong number or date": safe to show in progress steps, unlike the
    # reason, which the deep verifier writes after reading untrusted records
    category: str = ""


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


class AnalystReport(BaseModel):
    """What each analyst returns to the orchestrator: short facts, not a written report.
    Output tokens are the slow part of a model call, so this keeps the analysts fast."""

    facts: list[Finding] = Field(
        default=[],
        description=(
            "One plain sentence per fact, no Markdown, most important first, each citing the "
            "record_id(s) of the tool results it came from. Copy figures exactly as returned."
        ),
    )
    gaps: list[str] = Field(
        default=[],
        description="What you could not find or answer, and why, in a short sentence each.",
    )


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
    # Tokens this conversation has used in all, after this turn
    tokens_used: int = 0
    # Why the answer is not a normal one: "turn_limit" (stopped part way) or
    # "conversation_limit" (not started: the conversation has used its budget)
    limit_reached: str = ""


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
    tokens_used: int = 0  # the conversation's total after this turn
    limit_reached: str = ""
    created_at: datetime
