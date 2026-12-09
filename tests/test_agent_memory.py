"""The real deep agent inside the real graph, with a scripted model (no API calls)."""

import asyncio

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from src.agents.graph import build_review_graph
from src.agents.orchestrator import DeepAgentOrchestrator
from src.agents.verifier import CitationVerifier
from src.review_service import ReviewService
from src.utils.checkpointer.memory_checkpointer import build_memory_saver


class ScriptedModel(BaseChatModel):
    """Always claims something unsupported, and records every prompt it receives."""

    prompts: list = []
    fail: bool = False

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, *args, **kwargs):
        if self.fail:
            raise RuntimeError("model down")
        self.prompts.append("\n".join(str(m.content) for m in messages if m.type != "system"))
        if "Context Extraction" in self.prompts[-1]:  # the summarizer's call
            return ChatResult(generations=[ChatGeneration(message=AIMessage("SUMMARY-MARKER"))])
        number = len(self.prompts)
        call = {
            "name": "InvestigationOutput",
            "id": f"call-{number}",
            "args": {"findings": [
                {"claim": f"claim-{number}", "citations": [{"source": "s", "record_id": "x"}]}
            ]},
        }
        message = AIMessage(content="", tool_calls=[call])
        return ChatResult(generations=[ChatGeneration(message=message)])


def chat(**options):
    model = ScriptedModel(prompts=[])
    orchestrator = DeepAgentOrchestrator(model, model, **options)
    service = ReviewService(build_review_graph(orchestrator, CitationVerifier(), build_memory_saver()))
    return model, lambda q, c="c1": asyncio.run(service.review(q, c))


def test_agent_remembers_the_chat_and_its_mistakes():
    model, ask = chat()
    ask("alpha question")
    ask("beta question")

    latest = model.prompts[-1]
    assert "alpha question" in latest and "beta question" in latest
    assert "claim-1" in latest and "rejected" in latest
    assert latest.count("alpha question") == 1  # a retry doesn't repeat the question


def test_conversations_do_not_share_agent_memory():
    model, ask = chat()
    ask("alpha question", "alice")
    ask("beta question", "bob")

    assert "alpha question" not in model.prompts[-1]


def test_old_history_is_summarized():
    model, ask = chat(summarize_at_tokens=300, keep_messages=2)
    ask("alpha question " + "padding " * 200)
    ask("beta question")
    ask("gamma question")

    # The agent's first look at the third question (not the summarizer's own calls)
    seen = next(
        p for p in model.prompts if "gamma question" in p and "Context Extraction" not in p
    )
    assert "SUMMARY-MARKER" in seen
    assert "padding" not in seen


def test_chat_recovers_after_a_failed_turn():
    model, ask = chat()
    ask("alpha question")
    model.fail = True
    with pytest.raises(RuntimeError):
        ask("lost question")
    model.fail = False
    ask("gamma question")

    assert "gamma question" in model.prompts[-1]
