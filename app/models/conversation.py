from pydantic import BaseModel

from src.models import AgentMode, ConversationSummary, ConversationTurn


class ConversationList(BaseModel):
    conversations: list[ConversationSummary]


class ConversationDetail(BaseModel):
    id: str
    agent_mode: AgentMode
    turns: list[ConversationTurn]
