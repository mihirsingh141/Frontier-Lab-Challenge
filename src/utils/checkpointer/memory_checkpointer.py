from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.memory import InMemorySaver

from src.utils.checkpointer.base import BaseCheckpointerProvider, register_checkpointer
from src.utils.checkpointer.serializer import build_serializer


def build_memory_saver() -> InMemorySaver:
    return InMemorySaver(serde=build_serializer())


@register_checkpointer("memory")
class MemoryCheckpointerProvider(BaseCheckpointerProvider):
    """For tests and quick local runs: history is lost when the process stops."""

    @asynccontextmanager
    async def open(self) -> AsyncIterator[InMemorySaver]:
        yield build_memory_saver()
