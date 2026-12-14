from uuid import UUID

from pydantic import BaseModel, Field

from src.agents.verifier import Verification
from src.models import AgentMode, Finding, Source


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
    # multi: an orchestrator with three analysts. single: one agent with every tool. Chosen by a
    # conversation's first message and then fixed; omit it to keep the conversation's choice.
    agent_mode: AgentMode | None = None


class ReviewResponse(BaseModel):
    conversation_id: UUID
    answer: str
    findings: list[Finding] = []
    sources: list[Source] = []  # what the answer's [n] markers point to
    rejected_count: int = 0
    # "turn_limit" if the answer was stopped at the token limit for one answer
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
