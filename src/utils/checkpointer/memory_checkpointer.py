from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.memory import InMemorySaver

from src.utils.checkpointer.base import BaseCheckpointerProvider, ChatStorage, register_checkpointer
from src.utils.checkpointer.conversation_store import MemoryConversationStore
from src.utils.checkpointer.serializer import build_serializer


def build_memory_saver() -> InMemorySaver:
    return InMemorySaver(serde=build_serializer())


@register_checkpointer("memory")
class MemoryCheckpointerProvider(BaseCheckpointerProvider):
    """For tests and quick local runs: history is lost when the process stops."""

    @asynccontextmanager
    async def open(self) -> AsyncIterator[ChatStorage]:
        yield ChatStorage(build_memory_saver(), MemoryConversationStore())
