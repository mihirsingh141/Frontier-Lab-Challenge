"""The conversation list the UI shows: each conversation's title and its turns.

The agent's memory (LangGraph checkpoints) is internal and serialized, so it is not read
for display. This store keeps what the user saw: the question, the checked answer and its
sources. It is opened with the checkpointer and uses the same backend, so the two agree.
"""

from abc import ABC, abstractmethod
from datetime import UTC, datetime

from src.models import ConversationSummary, ConversationTurn, ReviewResult

TITLE_CHARS = 80


def make_title(question: str) -> str:
    title = " ".join(question.split())
    return title if len(title) <= TITLE_CHARS else title[: TITLE_CHARS - 1] + "…"


class ConversationStore(ABC):
    @abstractmethod
    async def add_turn(self, conversation_id: str, question: str, result: ReviewResult) -> None:
        """Save one finished turn. The first turn creates the conversation, titled by its question."""

    @abstractmethod
    async def recent(self, limit: int) -> list[ConversationSummary]:
        """Most recently active first."""

    @abstractmethod
    async def turns(self, conversation_id: str) -> list[ConversationTurn] | None:
        """In order; None when there is no such conversation."""


class MemoryConversationStore(ConversationStore):
    """For tests and quick local runs: lost when the process stops, like the memory checkpointer."""

    def __init__(self) -> None:
        self._titles: dict[str, str] = {}
        self._turns: dict[str, list[ConversationTurn]] = {}

    async def add_turn(self, conversation_id: str, question: str, result: ReviewResult) -> None:
        self._titles.setdefault(conversation_id, make_title(question))
        self._turns.setdefault(conversation_id, []).append(ConversationTurn(
            question=question, answer=result.answer, findings=result.findings, sources=result.sources,
            rejected_count=len(result.rejected), tokens_used=result.tokens_used,
            limit_reached=result.limit_reached, created_at=datetime.now(UTC),
        ))

    async def recent(self, limit: int) -> list[ConversationSummary]:
        summaries = [
            ConversationSummary(id=cid, title=self._titles[cid], updated_at=turns[-1].created_at, turns=len(turns))
            for cid, turns in self._turns.items()
        ]
        return sorted(summaries, key=lambda s: s.updated_at, reverse=True)[:limit]

    async def turns(self, conversation_id: str) -> list[ConversationTurn] | None:
        found = self._turns.get(conversation_id)
        return list(found) if found is not None else None
