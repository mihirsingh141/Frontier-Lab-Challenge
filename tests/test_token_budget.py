import asyncio

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from src.agents.graph import build_review_graph
from src.agents.orchestrator import Orchestrator
from src.agents.token_budget import TokenMeter, TurnLimitReached
from src.agents.verifier import CitationVerifier
from src.config import TokenBudgetConfig
from src.models import Citation, Finding, InvestigationResult
from src.review_service import ReviewService
from src.utils.checkpointer.conversation_store import MemoryConversationStore
from src.utils.checkpointer.memory_checkpointer import build_memory_saver


def model_event(kind: str, tokens: int = 0) -> dict:
    output = AIMessage("", usage_metadata={"input_tokens": tokens, "output_tokens": 0, "total_tokens": tokens})
    return {"event": kind, "data": {"output": output}}


def test_the_meter_stops_a_turn_before_the_next_model_call():
    meter = TokenMeter(turn_limit=300)
    meter.observe(model_event("on_chat_model_start"))
    meter.observe(model_event("on_chat_model_end", 200))
    meter.observe(model_event("on_chat_model_start"))  # 200 used, under the limit: allowed
    meter.observe(model_event("on_chat_model_end", 200))
    with pytest.raises(TurnLimitReached):
        meter.observe(model_event("on_chat_model_start"))  # 400 used
    assert meter.used == 400


class UsageModel(BaseChatModel):
    """Answers "x" and reports 200 tokens used, like a real model call does."""

    @property
    def _llm_type(self) -> str:
        return "usage-fake"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        usage = {"input_tokens": 150, "output_tokens": 50, "total_tokens": 200}
        return ChatResult(generations=[ChatGeneration(message=AIMessage("x", usage_metadata=usage))])


class CallingOrchestrator(Orchestrator):
    """Makes `calls` real (fake) model calls per turn, 200 tokens each, then returns one finding."""

    def __init__(self, calls: int | list[int]) -> None:
        self.plan, self.runs, self.made = ([calls] if isinstance(calls, int) else calls), 0, 0

    async def investigate(self, question, rejected):
        self.runs += 1
        calls = self.plan[min(self.runs, len(self.plan)) - 1]  # the last entry repeats
        model = UsageModel()
        for _ in range(calls):
            await model.ainvoke("hi")
            self.made += 1
        return InvestigationResult(
            findings=[Finding(claim="ok", citations=[Citation(source="t", record_id="r1")])],
            evidence={"r1": "record"},
        )


def service(orchestrator, turn_limit, store=None) -> ReviewService:
    graph = build_review_graph(orchestrator, CitationVerifier(), build_memory_saver())
    return ReviewService(graph, store, budget=TokenBudgetConfig(turn_limit=turn_limit))


def test_a_turn_over_its_limit_is_stopped_and_saved_with_a_notice():
    async def scenario():
        store, orchestrator = MemoryConversationStore(), CallingOrchestrator(calls=5)
        result = await service(orchestrator, 300, store).review("q", "c1")
        return result, await store.turns("c1"), orchestrator.made

    result, turns, made = asyncio.run(scenario())
    assert result.limit_reached == "turn_limit"
    assert made == 2  # two calls of 200 tokens ran; the third was not made
    assert "token limit" in result.answer and "Nothing had been verified" in result.answer
    assert turns[0].limit_reached == "turn_limit"


def test_the_limit_is_per_answer_so_earlier_turns_do_not_count():
    async def scenario():
        svc = service(CallingOrchestrator(calls=2), 500)  # each turn uses 400
        return [await svc.review("q", "c1"), await svc.review("q2", "c1")]

    first, second = asyncio.run(scenario())
    assert first.limit_reached == "" and second.limit_reached == ""
    assert [f.claim for f in second.findings] == ["ok"]


def test_a_stopped_turn_does_not_show_the_previous_turns_findings():
    async def scenario():
        svc = service(CallingOrchestrator(calls=[1, 5]), 300)
        first = await svc.review("q", "c1")
        return first, await svc.review("q2", "c1")

    first, second = asyncio.run(scenario())
    assert [f.claim for f in first.findings] == ["ok"]
    assert second.limit_reached == "turn_limit" and second.findings == []
