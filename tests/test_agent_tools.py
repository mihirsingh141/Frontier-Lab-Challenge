"""Check which tools the model is actually offered, without calling any API."""

import asyncio
from pathlib import Path

import pytest
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI

from src.agents.orchestrator import DeepAgentOrchestrator, SingleAgentOrchestrator
from src.config import Settings
from src.utils.llm_provider import create_chat_model, registered_providers

SETTINGS = Settings(_env_file=None, anthropic_api_key="test-key", openai_api_key="test-key")


class Captured(Exception):
    pass


def tool_names(tools):
    return [
        t.get("name") if isinstance(t, dict) else getattr(t, "name", getattr(t, "__name__", None))
        for t in tools
    ]


@pytest.mark.parametrize("provider", registered_providers())
def test_orchestrator_gets_only_delegation_reading_and_output(provider, monkeypatch):
    model = create_chat_model(provider, "some-model", SETTINGS)
    offered = []

    def capture(self, tools, **kwargs):
        offered.extend(tool_names(tools))
        raise Captured  # stop before any network request

    monkeypatch.setattr(type(model), "bind_tools", capture)
    orchestrator = DeepAgentOrchestrator(model, model, remember=False)

    with pytest.raises(Captured):
        asyncio.run(orchestrator.investigate("question", []))

    # "task" delegates to subagents; InvestigationOutput may appear as a tool
    assert set(offered) - {"InvestigationOutput"} == {"task", "read_file"}


def test_delegation_reaches_a_subagent_that_can_only_read(monkeypatch):
    """Scripted orchestrator model: delegate once, then return findings."""
    parent = create_chat_model("anthropic", "some-model", SETTINGS)
    child = create_chat_model("openai", "some-model", SETTINGS)
    child_tools, child_calls = [], []

    def call(name, args, id):
        return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": id}])

    script = iter(
        [
            call("task", {"description": "look", "subagent_type": "spending-analyst"}, "1"),
            call("InvestigationOutput", {"findings": [
                {"claim": "c", "citations": [{"source": "s", "record_id": "r"}]}]}, "2"),
        ]
    )

    def reply(message):
        return ChatResult(generations=[ChatGeneration(message=message)])

    async def parent_generate(self, messages, *args, **kwargs):
        return reply(next(script))

    async def child_generate(self, messages, *args, **kwargs):
        child_calls.append(messages)
        return reply(AIMessage(content="no data"))

    def child_bind(self, tools, **kwargs):
        child_tools.extend(tool_names(tools))
        return self

    monkeypatch.setattr(ChatAnthropic, "bind_tools", lambda self, tools, **kw: self)
    monkeypatch.setattr(ChatAnthropic, "_agenerate", parent_generate)
    monkeypatch.setattr(ChatOpenAI, "bind_tools", child_bind)
    monkeypatch.setattr(ChatOpenAI, "_agenerate", child_generate)
    # Force the non-streaming path so the fakes above are used
    parent.disable_streaming = child.disable_streaming = True

    orchestrator = DeepAgentOrchestrator(parent, child, remember=False)
    result = asyncio.run(orchestrator.investigate("question", []))

    assert len(child_calls) == 1
    # read_file, plus the tool the analyst uses to hand back its structured report
    assert child_tools == ["read_file", "AnalystReport"]
    assert [f.claim for f in result.findings] == ["c"]


def test_read_file_cannot_reach_the_real_disk(monkeypatch):
    """A scripted model asks for a file that really exists in this repo."""
    model = create_chat_model("anthropic", "some-model", SETTINGS)
    model.disable_streaming = True
    results = []

    def call(name, args, id):
        message = AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": id}])
        return ChatResult(generations=[ChatGeneration(message=message)])

    script = iter(
        [
            call("read_file", {"file_path": str(Path(__file__).resolve())}, "1"),
            call("InvestigationOutput", {"findings": []}, "2"),
        ]
    )

    async def generate(self, messages, *args, **kwargs):
        results.extend(str(m.content) for m in messages if m.type == "tool")
        return next(script)

    monkeypatch.setattr(ChatAnthropic, "bind_tools", lambda self, tools, **kw: self)
    monkeypatch.setattr(ChatAnthropic, "_agenerate", generate)

    asyncio.run(DeepAgentOrchestrator(model, model, remember=False).investigate("q", []))

    assert "not found" in results[-1].lower()
    assert "def test_read_file" not in results[-1]


def test_a_failed_handoff_becomes_a_message_and_other_tool_errors_still_raise():
    from types import SimpleNamespace

    from src.agents.middleware import AnalystFailureMiddleware

    async def broken(request):
        raise ValueError("report cut off")

    def request(name):
        return SimpleNamespace(tool_call={"name": name, "id": "c1", "args": {"subagent_type": "document-analyst"}})

    middleware = AnalystFailureMiddleware()
    message = asyncio.run(middleware.awrap_tool_call(request("task"), broken))
    assert message.status == "error" and "document-analyst failed" in message.content
    with pytest.raises(ValueError):
        asyncio.run(middleware.awrap_tool_call(request("execute_sql"), broken))


@pytest.mark.parametrize("provider", registered_providers())
def test_the_single_agent_has_every_data_tool_and_cannot_delegate(provider, monkeypatch):
    def data_tool(name):
        def run(query: str) -> str:
            """Look something up."""
            return query

        return tool(name)(run)

    tools = {"spending": [data_tool("execute_sql")], "rules": [data_tool("get_rule")],
             "documents": [data_tool("search_documents")]}
    model = create_chat_model(provider, "some-model", SETTINGS)
    offered = []

    def capture(self, tools, **kwargs):
        offered.extend(tool_names(tools))
        raise Captured

    monkeypatch.setattr(type(model), "bind_tools", capture)
    agent = SingleAgentOrchestrator(model, model, remember=False, tools=tools, use_skills=True)
    with pytest.raises(Captured):
        asyncio.run(agent.investigate("question", []))

    assert set(offered) - {"InvestigationOutput"} == {"execute_sql", "get_rule", "search_documents", "read_file"}
