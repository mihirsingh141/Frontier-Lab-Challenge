"""Runs each chat turn as its own asyncio task, apart from the HTTP request that started it.

If the caller goes away (tab closed, page reloaded, another conversation clicked), only the
reading of progress stops: the turn still finishes, is verified and is saved. A streaming
response that ran the agent itself would be cancelled with the connection instead.
"""

import asyncio
import logging
from dataclasses import dataclass

from src.agents.progress import ProgressStep
from src.models import ReviewResult
from src.review_service import ReviewService

logger = logging.getLogger(__name__)


class ConversationBusy(Exception):
    """A turn is already running in this conversation."""


@dataclass
class TurnFailed:
    """Put on the queue instead of a result; the details are in the log."""


# What a turn's queue carries: steps as they happen, then one result or failure
TurnEvent = ProgressStep | ReviewResult | TurnFailed


class TurnRunner:
    def __init__(self) -> None:
        # One running turn per conversation. Holding the task also keeps asyncio from
        # garbage-collecting it while it runs.
        self._running: dict[str, asyncio.Task] = {}

    def start(self, service: ReviewService, question: str, conversation_id: str) -> asyncio.Queue:
        # Two turns at once in one conversation would share, and interleave, its memory
        if conversation_id in self._running:
            raise ConversationBusy(conversation_id)
        events: asyncio.Queue[TurnEvent] = asyncio.Queue()
        task = asyncio.create_task(self._run(service, question, conversation_id, events))
        self._running[conversation_id] = task
        task.add_done_callback(lambda _: self._running.pop(conversation_id, None))
        return events

    def is_running(self, conversation_id: str) -> bool:
        return conversation_id in self._running

    @staticmethod
    async def _run(
        service: ReviewService, question: str, conversation_id: str, events: asyncio.Queue
    ) -> None:
        try:
            result = await service.review(question, conversation_id, on_step=events.put_nowait)
        except Exception:
            logger.exception("Review failed")
            events.put_nowait(TurnFailed())
            return
        events.put_nowait(result)
