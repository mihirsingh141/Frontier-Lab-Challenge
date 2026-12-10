from pydantic import BaseModel

from src.models import ConversationSummary, ConversationTurn


class ConversationList(BaseModel):
    conversations: list[ConversationSummary]


class ConversationDetail(BaseModel):
    id: str
    turns: list[ConversationTurn]
