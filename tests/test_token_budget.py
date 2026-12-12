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
        self.plan, self.runs = ([calls] if isinstance(calls, int) else calls), 0

    async def investigate(self, question, rejected):
        self.runs += 1
        calls = self.plan[min(self.runs, len(self.plan)) - 1]  # the last entry repeats
        model = UsageModel()
        for _ in range(calls):
            await model.ainvoke("hi")
        return InvestigationResult(
            findings=[Finding(claim="ok", citations=[Citation(source="t", record_id="r1")])],
            evidence={"r1": "record"},
        )


def service(orchestrator, turn_limit, conversation_limit, store=None) -> ReviewService:
    graph = build_review_graph(orchestrator, CitationVerifier(), build_memory_saver())
    budget = TokenBudgetConfig(turn_limit=turn_limit, conversation_limit=conversation_limit)
    return ReviewService(graph, store, budget=budget)


def test_a_turn_over_its_limit_is_stopped_and_saved_with_a_notice():
    async def scenario():
        store, orchestrator = MemoryConversationStore(), CallingOrchestrator(calls=5)
        result = await service(orchestrator, 300, 10_000, store).review("q", "c1")
        return result, await store.turns("c1")

    result, turns = asyncio.run(scenario())
    assert result.limit_reached == "turn_limit"
    assert result.tokens_used == 400  # two calls ran; the third was not made
    assert "token limit" in result.answer and "Nothing had been verified" in result.answer
    assert turns[0].limit_reached == "turn_limit" and turns[0].tokens_used == 400


def test_a_turn_under_its_limit_is_normal_and_the_conversation_total_grows():
    async def scenario():
        svc = service(CallingOrchestrator(calls=2), 10_000, 10_000)
        return [await svc.review("q", "c1"), await svc.review("q2", "c1")]

    first, second = asyncio.run(scenario())
    assert first.limit_reached == "" and first.tokens_used == 400
    assert second.tokens_used == 800  # kept in the conversation's state between turns


def test_a_full_conversation_takes_no_more_turns():
    async def scenario():
        orchestrator = CallingOrchestrator(calls=2)
        svc = service(orchestrator, 10_000, 500)
        await svc.review("q", "c1")  # 400 of 500
        await svc.review("q2", "c1")  # starts under the limit, ends over it
        blocked = await svc.review("q3", "c1")
        return blocked, orchestrator.runs

    blocked, runs = asyncio.run(scenario())
    assert blocked.limit_reached == "conversation_limit" and "new thread" in blocked.answer
    assert runs == 2  # the third question never reached the agent


def test_a_new_conversation_starts_from_zero():
    async def scenario():
        svc = service(CallingOrchestrator(calls=2), 10_000, 500)
        await svc.review("q", "c1")
        return await svc.review("q", "c2")

    assert asyncio.run(scenario()).tokens_used == 400


def test_a_stopped_turn_does_not_show_the_previous_turns_findings():
    async def scenario():
        svc = service(CallingOrchestrator(calls=[1, 5]), 300, 10_000)
        first = await svc.review("q", "c1")
        return first, await svc.review("q2", "c1")

    first, second = asyncio.run(scenario())
    assert [f.claim for f in first.findings] == ["ok"]
    assert second.limit_reached == "turn_limit" and second.findings == []
