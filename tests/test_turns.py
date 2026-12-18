import asyncio

import pytest

from app.turn_runner import MAX_QUEUED, Finished, Idle, QueueFull, Stopped, TurnRunner
from src.agents.progress import ProgressStep, ProgressTracker, describe_tool
from src.models import ReviewResult


class SlowService:
    """Each question waits until the test releases it."""

    def __init__(self) -> None:
        self.gates: dict[str, asyncio.Event] = {}
        self.started = []

    def release(self, question):
        self.gates.setdefault(question, asyncio.Event()).set()

    async def review(self, question, conversation_id, on_step=None):
        self.started.append(question)
        if on_step:
            on_step(ProgressStep(kind="tool", agent="Spending analyst", text=f"working on {question}", at=0.0))
        await self.gates.setdefault(question, asyncio.Event()).wait()
        return ReviewResult(answer=f"answer to {question}", findings=[], rejected=[])


async def settle():
    for _ in range(5):
        await asyncio.sleep(0)


def test_messages_sent_while_busy_wait_their_turn_in_order():
    async def scenario():
        runner, service = TurnRunner(), SlowService()
        first = runner.submit(service, "first", "c1")
        second = runner.submit(service, "second", "c1")
        runner.submit(service, "other conversation", "c2")  # not held up by c1
        await settle()
        assert service.started == ["first", "other conversation"]
        service.release("first")
        assert isinstance(await first.outcome, Finished)
        await settle()
        assert service.started[-1] == "second"
        service.release("second")
        service.release("other conversation")
        assert (await second.outcome).result.answer == "answer to second"
        await settle()
        assert not runner.is_busy("c1")

    asyncio.run(scenario())


def test_the_queue_has_a_limit():
    async def scenario():
        runner, service = TurnRunner(), SlowService()
        runner.submit(service, "running", "c1")
        await settle()
        for n in range(MAX_QUEUED):
            runner.submit(service, f"waiting {n}", "c1")
        with pytest.raises(QueueFull):
            runner.submit(service, "one too many", "c1")
        runner.cancel("c1")

    asyncio.run(scenario())


def test_stop_cancels_the_running_turn_and_clears_the_queue():
    async def scenario():
        runner, service = TurnRunner(), SlowService()
        running = runner.submit(service, "running", "c1")
        waiting = runner.submit(service, "waiting", "c1")
        await settle()
        assert runner.cancel("c1")
        assert isinstance(await running.outcome, Stopped)
        assert isinstance(await waiting.outcome, Stopped)
        await settle()
        assert service.started == ["running"] and not runner.is_busy("c1")
        assert not runner.cancel("c1")  # nothing left to stop

    asyncio.run(scenario())


def test_a_late_follower_gets_the_steps_so_far_then_live_events():
    async def scenario():
        runner, service = TurnRunner(), SlowService()
        runner.submit(service, "first", "c1")
        await settle()
        runner.submit(service, "second", "c1")
        events = runner.follow("c1")  # like the UI reconnecting after a redraw
        service.release("first")
        service.release("second")
        seen = []
        while not isinstance(seen[-1:] and seen[-1], Idle):
            seen.append(await events.get())
        names = [type(e).__name__ for e in seen]
        assert names[:3] == ["Queued", "Started", "ProgressStep"]  # replay of what was running
        assert seen[0].questions == ["second"]
        assert names.count("Finished") == 2 and names[-1] == "Idle"

    asyncio.run(scenario())


def test_following_an_idle_conversation_ends_at_once():
    async def scenario():
        return await TurnRunner().follow("nothing").get()

    assert isinstance(asyncio.run(scenario()), Idle)


def event(kind, name, run_id="r1", data=None, agent=None, node=None):
    metadata = {"lc_agent_name": agent, "langgraph_node": node}
    return {"event": kind, "name": name, "run_id": run_id, "data": data or {}, "metadata": metadata}


def test_progress_shows_handoffs_tools_and_the_verifier():
    from src.models import Finding, Rejection

    rejection = Rejection(finding=Finding(claim="x"), reason="wrong number or date: says 3", category="wrong number or date")
    tracker = ProgressTracker()
    brief = {"subagent_type": "spending-analyst", "description": "Find award 36C26124C0093"}
    steps = [
        tracker.step(event("on_tool_start", "task", "t1", {"input": brief})),
        tracker.step(event("on_tool_start", "get_award", "t2", {"input": {"award_id": "36C26124C0093"}}, "spending-analyst")),
        tracker.step(event("on_chat_model_start", "ChatOpenAI", "t3")),  # not a step
        tracker.step(event("on_tool_end", "task", "t1")),
        tracker.step(event("on_chain_end", "verifier", "t4", {"output": {"verified": [1, 2], "rejected": [rejection]}}, node="verifier")),
    ]
    assert [s.kind if s else None for s in steps] == ["delegate", "tool", None, "done", "verify"]
    assert (steps[0].agent, steps[0].text) == ("Orchestrator", "→ Spending analyst: Find award 36C26124C0093")
    assert (steps[1].agent, steps[1].text) == ("Spending analyst", "get_award 36C26124C0093")
    assert steps[3].agent == "Spending analyst" and steps[3].text.startswith("finished (")
    assert (steps[4].agent, steps[4].text) == ("Verifier", "2 claim(s) passed, 1 rejected (1 wrong number or date)")


def test_tool_descriptions_stay_short_and_name_the_thing_asked_for():
    assert describe_tool("read_file", {"file_path": "/spending/award-database/SKILL.md"}) == "read skill award-database"
    assert describe_tool("read_document_pages", {"file_name": "SOW.pdf", "first_page": 1, "last_page": 5}) == "read SOW.pdf p1–5"
    assert describe_tool("search_documents", {"query": "scope of work"}) == 'search_documents "scope of work"'
    assert describe_tool("execute_sql", {"query": "SELECT 1"}) == "query the baseline database"
    assert len(describe_tool("search_rules", {"query": "x" * 500})) < 90


def test_the_turn_log_writes_handoffs_tool_calls_and_a_summary(caplog):
    from langchain_core.messages import AIMessage, ToolMessage

    from src.agents.token_budget import TokenMeter
    from src.agents.turn_log import TurnLog

    caplog.set_level("INFO", logger="review")
    meter = TokenMeter(10_000)
    tracker, log = ProgressTracker(), TurnLog("abcdef1234", "How much did 36C26124C0093 grow?", meter)
    error = [{"type": "text", "text": 'Error executing tool execute_sql: column "x" does not exist'}]
    failed = ToolMessage(error, tool_call_id="c", status="error")  # how MCP errors arrive
    model = AIMessage("", usage_metadata={"input_tokens": 100, "output_tokens": 20, "total_tokens": 120})
    events = [
        event("on_tool_start", "task", "t1", {"input": {"subagent_type": "spending-analyst", "description": "Find it"}}),
        event("on_tool_start", "execute_sql", "t2", {"input": {"query": "SELECT x"}}, "spending-analyst"),
        event("on_tool_end", "execute_sql", "t2", {"output": failed}, "spending-analyst"),
        event("on_chat_model_end", "ChatOpenAI", "t3", {"output": model}),
        event("on_tool_end", "task", "t1"),
    ]
    for e in events:
        meter.observe(e)
        log.event(e, tracker.step(e))
    log.finished({"verified": [1, 2], "rejected": [], "attempts": 1})

    lines = [r.getMessage() for r in caplog.records]
    assert all(line.startswith("[abcdef12]") for line in lines)
    assert "new turn: How much did 36C26124C0093 grow?" in lines[0]
    assert "Orchestrator: → Spending analyst: Find it" in lines[1]
    assert 'Spending analyst: query the baseline database' in lines[2] and 'FAILED: column "x" does not exist' in lines[2]
    assert "Spending analyst: finished (" in lines[3]
    assert "2 finding(s), 0 rejected, 1 model calls, 120 tokens, 1 tool calls (1 failed)" in lines[4]


def test_deep_verification_shows_its_start_as_a_step():
    start = event("on_chain_start", "verifier", "v", {"input": {"findings": [1, 2, 3]}}, node="verifier")
    assert ProgressTracker().step(start) is None  # the simple check is instant
    step = ProgressTracker(deep=True).step(start)
    assert (step.agent, step.text) == ("Verifier", "deep check of 3 claim(s)")


def test_the_verifier_step_says_when_the_reply_was_rejected():
    output = {"verified": [1], "rejected": [], "reply_issue": object()}
    step = ProgressTracker().step(event("on_chain_end", "verifier", "v", {"output": output}, node="verifier"))
    assert step.text == "1 claim(s) passed, reply rejected (facts not in the findings)"
