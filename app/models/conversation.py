from pydantic import BaseModel

from app.models.review import TokenUsage
from src.models import ConversationSummary, ConversationTurn


class ConversationList(BaseModel):
    conversations: list[ConversationSummary]


class ConversationDetail(BaseModel):
    id: str
    turns: list[ConversationTurn]
    usage: TokenUsage
