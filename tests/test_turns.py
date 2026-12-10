import asyncio

import pytest

from app.turn_runner import ConversationBusy, TurnRunner
from src.agents.progress import ProgressTracker, describe_tool
from src.models import ReviewResult


class SlowService:
    def __init__(self) -> None:
        self.release = asyncio.Event()
        self.finished = []

    async def review(self, question, conversation_id, on_step=None):
        await self.release.wait()
        self.finished.append(question)
        return ReviewResult(answer="done", findings=[], rejected=[])


def test_a_conversation_runs_one_turn_at_a_time():
    async def scenario():
        runner, service = TurnRunner(), SlowService()
        events = runner.start(service, "first", "c1")
        with pytest.raises(ConversationBusy):
            runner.start(service, "second", "c1")
        runner.start(service, "other conversation", "c2")  # other conversations are not blocked
        service.release.set()
        assert isinstance(await events.get(), ReviewResult)
        await asyncio.sleep(0)  # let the done callback run
        assert not runner.is_running("c1")
        runner.start(service, "now allowed", "c1")

    asyncio.run(scenario())


def test_a_turn_finishes_even_if_nobody_reads_its_progress():
    async def scenario():
        runner, service = TurnRunner(), SlowService()
        runner.start(service, "question", "c1")  # the queue is dropped, like a closed tab
        service.release.set()
        while runner.is_running("c1"):
            await asyncio.sleep(0.01)
        assert service.finished == ["question"]

    asyncio.run(scenario())


def event(kind, name, run_id="r1", data=None, agent=None, node=None):
    metadata = {"lc_agent_name": agent, "langgraph_node": node}
    return {"event": kind, "name": name, "run_id": run_id, "data": data or {}, "metadata": metadata}


def test_progress_shows_handoffs_tools_and_the_verifier():
    tracker = ProgressTracker()
    brief = {"subagent_type": "spending-analyst", "description": "Find award 36C26124C0093"}
    steps = [
        tracker.step(event("on_tool_start", "task", "t1", {"input": brief})),
        tracker.step(event("on_tool_start", "get_award", "t2", {"input": {"award_id": "36C26124C0093"}}, "spending-analyst")),
        tracker.step(event("on_chat_model_start", "ChatOpenAI", "t3")),  # not a step
        tracker.step(event("on_tool_end", "task", "t1")),
        tracker.step(event("on_chain_end", "verifier", "t4", {"output": {"verified": [1, 2], "rejected": [3]}}, node="verifier")),
    ]
    assert [s.kind if s else None for s in steps] == ["delegate", "tool", None, "done", "verify"]
    assert (steps[0].agent, steps[0].text) == ("Orchestrator", "→ Spending analyst: Find award 36C26124C0093")
    assert (steps[1].agent, steps[1].text) == ("Spending analyst", "get_award 36C26124C0093")
    assert steps[3].agent == "Spending analyst" and steps[3].text.startswith("finished (")
    assert (steps[4].agent, steps[4].text) == ("Verifier", "2 claim(s) passed, 1 rejected")


def test_tool_descriptions_stay_short_and_name_the_thing_asked_for():
    assert describe_tool("read_file", {"file_path": "/spending/cost-growth-review/SKILL.md"}) == "read skill cost-growth-review"
    assert describe_tool("read_document_pages", {"file_name": "SOW.pdf", "first_page": 1, "last_page": 5}) == "read SOW.pdf p1–5"
    assert describe_tool("search_documents", {"query": "scope of work"}) == 'search_documents "scope of work"'
    assert describe_tool("execute_sql", {"query": "SELECT 1"}) == "query the baseline database"
    assert len(describe_tool("search_rules", {"query": "x" * 500})) < 90
