"""Runs each conversation's turns one at a time, in the order they were sent, apart from
the HTTP requests that sent them.

- A message sent while a turn is running waits in that conversation's queue.
- Anyone can follow a conversation at any time: they get the running turn's steps so far,
  then live events. The UI reconnects this way after every Streamlit rerun or page reload.
- Stop cancels the running turn and clears the queue.

All of this is in memory, so it suits one API process: a restart loses queued messages
(finished and stopped turns are already saved). With several workers it would move to a
shared store such as Redis or a Postgres table.
"""

import asyncio
import logging
import time
from collections import deque
from dataclasses import dataclass, field

from src.agents.progress import ProgressStep
from src.models import ReviewResult
from src.review_service import ReviewService

logger = logging.getLogger(__name__)

MAX_QUEUED = 3  # waiting messages per conversation, not counting the running one


class QueueFull(Exception):
    """Too many messages are already waiting in this conversation."""


# What followers receive, in order
@dataclass
class Queued:
    questions: list[str]  # waiting, oldest first


@dataclass
class Started:
    question: str
    elapsed: float = 0.0  # seconds it has been running, for a follower joining late
    model: str = ""  # "provider/model" answering it


@dataclass
class Finished:
    question: str
    result: ReviewResult


@dataclass
class Stopped:
    question: str


@dataclass
class Failed:
    question: str  # the details are in the log, not sent to callers


@dataclass
class Idle:
    """Nothing running or waiting: a follower can stop listening."""


Outcome = Finished | Stopped | Failed
Event = Queued | Started | ProgressStep | Outcome | Idle


@dataclass
class Turn:
    question: str
    service: ReviewService
    outcome: asyncio.Future  # resolves to Finished, Stopped or Failed
    model: str = ""
    handoff: str | None = None  # notes from an earlier thread, sent with this message
    steps: list[ProgressStep] = field(default_factory=list)  # replayed to late followers
    started_at: float = 0.0  # time.monotonic() when it began running


@dataclass
class Line:
    """One conversation's queue and the people following it."""

    waiting: deque[Turn] = field(default_factory=deque)
    current: Turn | None = None
    task: asyncio.Task | None = None  # the running turn
    worker: asyncio.Task | None = None  # works through the queue; holding it keeps it alive
    followers: set[asyncio.Queue] = field(default_factory=set)


class TurnRunner:
    def __init__(self) -> None:
        self._lines: dict[str, Line] = {}

    def submit(
        self, service: ReviewService, question: str, conversation_id: str, model: str = "",
        handoff: str | None = None,
    ) -> Turn:
        line = self._lines.get(conversation_id)
        if line is None:
            line = self._lines[conversation_id] = Line()
            line.worker = asyncio.create_task(self._work(conversation_id, line))
        elif len(line.waiting) >= MAX_QUEUED:
            raise QueueFull(conversation_id)
        turn = Turn(question, service, asyncio.get_running_loop().create_future(), model, handoff)
        line.waiting.append(turn)
        if line.current is not None:  # it has to wait: tell whoever is watching
            self._publish(line, Queued(self._waiting(line)))
        return turn

    def follow(self, conversation_id: str) -> asyncio.Queue:
        """Events for this conversation from now on, starting with what is already running."""
        events: asyncio.Queue[Event] = asyncio.Queue()
        line = self._lines.get(conversation_id)
        if line is None:
            events.put_nowait(Idle())
            return events
        events.put_nowait(Queued(self._waiting(line)))
        if line.current is not None:
            turn = line.current
            events.put_nowait(Started(turn.question, time.monotonic() - turn.started_at, turn.model))
            for step in line.current.steps:
                events.put_nowait(step)
        line.followers.add(events)
        return events

    def unfollow(self, conversation_id: str, events: asyncio.Queue) -> None:
        if line := self._lines.get(conversation_id):
            line.followers.discard(events)

    def cancel(self, conversation_id: str) -> bool:
        """Stop the running turn and drop the waiting ones. False if nothing was running."""
        line = self._lines.get(conversation_id)
        if line is None:
            return False
        while line.waiting:  # never started, so there is nothing to save for them
            turn = line.waiting.popleft()
            turn.outcome.set_result(Stopped(turn.question))
        self._publish(line, Queued([]))
        if line.task is not None and not line.task.done():
            line.task.cancel()
        return True

    def is_busy(self, conversation_id: str) -> bool:
        return conversation_id in self._lines

    async def _work(self, conversation_id: str, line: Line) -> None:
        while line.waiting:
            turn = line.current = line.waiting.popleft()
            turn.started_at = time.monotonic()
            self._publish(line, Queued(self._waiting(line)))
            self._publish(line, Started(turn.question, 0.0, turn.model))

            def on_step(step: ProgressStep, turn: Turn = turn) -> None:
                turn.steps.append(step)
                self._publish(line, step)

            line.task = asyncio.create_task(turn.service.review(turn.question, conversation_id, on_step, turn.handoff))
            # wait(), not await: a cancelled turn must not cancel this worker too
            await asyncio.wait([line.task])
            outcome = self._outcome(turn.question, line.task)
            line.current = line.task = None
            turn.outcome.set_result(outcome)
            self._publish(line, outcome)
        del self._lines[conversation_id]
        self._publish(line, Idle())

    @staticmethod
    def _outcome(question: str, task: asyncio.Task) -> Outcome:
        if task.cancelled():
            return Stopped(question)
        if error := task.exception():
            logger.error("Review failed", exc_info=error)
            return Failed(question)
        return Finished(question, task.result())

    @staticmethod
    def _waiting(line: Line) -> list[str]:
        return [turn.question for turn in line.waiting]

    @staticmethod
    def _publish(line: Line, event: Event) -> None:
        for follower in line.followers:
            follower.put_nowait(event)
