"""The trace reader on a real trace (trimmed: model prompts and streaming events removed).

The fixture is the turn "How much competition did contract 36C24223C0053 get compared with
similar awards, and which FAR section lists the exceptions to full and open competition?"
run on gpt-6-luna on 2026-12-10. If LangChain or MLflow change the trace layout, re-record
it and these tests show what moved.
"""

from pathlib import Path

import pytest
from mlflow.entities import Trace

from eval.trace_reader import ORCHESTRATOR, _tool_output, read_turn

FIXTURE = Path(__file__).parent / "fixtures" / "trace_competition_and_rule.json"


@pytest.fixture(scope="module")
def turn():
    return read_turn(Trace.from_json(FIXTURE.read_text()))


def test_final_state_comes_from_the_root_span(turn):
    assert turn.complete
    assert turn.question.startswith("How much competition did contract 36C24223C0053")
    assert len(turn.verified) == 4 and turn.rejected == []
    assert "ecfr:6.302:2023-01-24" in turn.cited_record_ids
    assert turn.cited_record_ids <= set(turn.evidence)  # what the verifier checked against
    assert turn.answer.count("\n- ") == 4


def test_handoffs_in_order_with_the_brief_and_report(turn):
    assert turn.analysts == ["spending-analyst", "rules-analyst"]
    spending = turn.handoffs[0]
    assert spending.ok and "36C24223C0053" in spending.task
    assert '"facts"' in spending.result  # the analyst's AnalystReport JSON


def test_tool_calls_are_labelled_with_the_agent_that_made_them(turn):
    by_agent = {(call.agent, call.name) for call in turn.tool_calls}
    assert ("rules-analyst", "get_rule") in by_agent
    assert ("spending-analyst", "execute_sql") in by_agent
    assert all(call.agent != ORCHESTRATOR for call in turn.tool_calls)  # it only delegates
    # The signing date was handed to the rules analyst and used to read the rule
    assert [call.inputs["as_of"] for call in turn.calls("get_rule")] == ["2023-01-24"]
    assert '"record_id": "ecfr:6.302:2023-01-24"' in turn.calls("get_rule")[0].output
    # Every analyst call is grouped under its hand-off
    rules = turn.handoffs[1]
    assert [call.name for call in turn.calls_in(rules)] == ["read_file", "search_rules", "get_rule"]
    assert sum(len(turn.calls_in(h)) for h in turn.handoffs) == len(turn.tool_calls)
    skills = [call.inputs["file_path"] for call in turn.calls("read_file")]
    assert skills == ["/spending/competition-review/SKILL.md", "/rules/rule-lookup/SKILL.md"]


def test_cost_figures(turn):
    assert turn.models == ["gpt-6-luna"]
    assert turn.model_calls == 13
    assert turn.tokens["total_tokens"] == 44681
    assert 30 < turn.seconds < 40


def test_a_failed_handoff_is_marked_not_ok():
    # What AnalystFailureMiddleware returns when an analyst fails
    failed = {"content": "The document-analyst failed and returned nothing.", "status": "error"}
    assert _tool_output(failed) == ("The document-analyst failed and returned nothing.", True)
    assert _tool_output({"update": {"messages": [failed]}})[1] is True
    assert _tool_output({"content": [{"type": "text", "text": "{}"}]}) == ("{}", False)
