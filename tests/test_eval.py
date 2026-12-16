"""Scorers on the real trace in tests/fixtures (the competition-and-rule case, which passed),
plus edited copies of it for the failures."""

import asyncio
import dataclasses
from pathlib import Path

import pytest
from mlflow.entities import Trace

from eval.cases import CASES_DIR, Case, load_cases

EXTRA_CASES = CASES_DIR.parent / "cases_extra"
from eval.checks import numbers_in, run_code_checks
from eval.cases import Fact
from eval.judge import Judge, Verdict, recheck_facts, run_judge_checks
from eval.process_checks import run_process_checks
from eval.report import summarize, to_row
from eval.trace_reader import read_turn

FIXTURE = Path(__file__).parent / "fixtures" / "trace_competition_and_rule.json"


@pytest.fixture(scope="module")
def turn():
    return read_turn(Trace.from_json(FIXTURE.read_text()))


@pytest.fixture(scope="module")
def case():
    return load_cases(EXTRA_CASES, only=["competition-and-rule"])[0]


def by_name(results):
    return {r.name: r for r in results}


def test_every_case_file_loads():
    assert len(load_cases()) == 10 and len(load_cases(EXTRA_CASES)) == 16


def test_a_case_id_must_match_its_file_name(tmp_path):
    (tmp_path / "wrong-name.yaml").write_text("id: some-case\ncategory: x\nquestion: q\n")
    with pytest.raises(ValueError, match="must match the file name"):
        load_cases(tmp_path)


def test_a_fact_needs_a_number_or_phrases():
    with pytest.raises(ValueError):
        Case.model_validate({"id": "x", "category": "c", "question": "q", "facts": [{"name": "empty"}]})


def test_the_recorded_turn_passes_every_code_check(turn, case):
    results = by_name(run_code_checks(case, turn))
    assert all(r.passed for r in results.values()), results
    assert results["facts"].detail == "5/5"
    assert set(results) == {"completed", "answered", "facts", "cited_kinds", "record_ids", "rejected"}
    assert all(r.kind == "answer" for r in results.values())


def test_failures_name_what_went_wrong(turn, case):
    # The same turn, as if the orchestrator had skipped the rules analyst and kept one claim
    spending_only = dataclasses.replace(
        turn,
        handoffs=turn.handoffs[:1],
        verified=[f for f in turn.verified if "6.302" not in f.claim],
    )
    results = by_name(run_code_checks(case, spending_only) + run_process_checks(case, spending_only))
    assert results["analysts"].detail == "missing rules-analyst"
    assert results["facts"].detail == "4/5; missing: FAR exceptions section"
    assert results["cited_kinds"].detail == "no citation of kind ecfr:"
    assert results["record_ids"].detail == "no cited record contains 2023-01-24"


def test_a_decline_is_no_handoffs_findings_or_sources(turn):
    declined = dataclasses.replace(turn, handoffs=[], verified=[], sources=[])
    decline_case = Case(id="d", category="scope", question="code?", expect_decline=True)
    assert by_name(run_code_checks(decline_case, declined))["declined"].passed
    assert not by_name(run_code_checks(decline_case, turn))["declined"].passed


def test_an_unfinished_turn_fails_and_skips_the_rest(turn, case):
    results = run_code_checks(case, dataclasses.replace(turn, complete=False))
    assert [(r.name, r.passed) for r in results] == [("completed", False)]


def test_a_phrase_matches_with_or_without_hyphens(turn, case):
    finding = turn.verified[0].model_copy(update={"claim": "A climate-control\u2011system failure."})
    turn = dataclasses.replace(turn, verified=[finding])
    case = case.model_copy(update={"facts": [case.facts[0].model_copy(
        update={"number": None, "any_of": ["climate control system"]})]})

    assert by_name(run_code_checks(case, turn))["facts"].passed


def test_numbers_skip_digits_inside_ids():
    assert numbers_in("Contract 36C24223C0053 got 3 offers; 10.5% of 239 had $1,234.50") == [3, 10.5, 239, 1234.5]


class FakeJudge(Judge):
    """Fails any claim that mentions comparables; records what it was shown."""

    def __init__(self):
        self.seen = []

    async def ask(self, rubric, material):
        self.seen.append(material)
        return Verdict(passed="comparables" not in material, reason="listed peers not in record")


def test_judge_checks_each_finding_against_its_cited_records(turn):
    judge = FakeJudge()
    [result] = asyncio.run(run_judge_checks(["faithful"], turn, judge))
    assert len(judge.seen) == len(turn.verified)  # one call per finding
    assert "ecfr:6.302:2023-01-24" in next(m for m in judge.seen if "6.302" in m.split("Cited")[0])
    assert not result.passed and result.detail.startswith("3/4 supported")
    assert result.source == "judge"


class AskedJudge(Judge):
    """Passes every fact and records what it was asked."""

    def __init__(self):
        self.asked = []

    async def ask(self, rubric, material):
        self.asked.append(material)
        return Verdict(passed=True, reason="stated")


def test_judge_rechecks_only_missed_phrase_facts(turn, case):
    reworded = Fact(name="peer median", any_of=["median of 3"])  # not worded this way in the turn
    wrong_number = Fact(name="growth", number=999)
    case = case.model_copy(update={"facts": [*case.facts, reworded, wrong_number]})
    judge = AskedJudge()

    result = asyncio.run(recheck_facts(case, turn, judge))

    assert len(judge.asked) == 1 and "peer median" in judge.asked[0]  # numbers are never judged
    assert not result.passed and result.source == "judge"
    assert result.detail == "6/7 (1 found only by the judge); missing: growth"


def test_no_judge_call_when_every_phrase_matched(turn, case):
    judge = AskedJudge()
    result = asyncio.run(recheck_facts(case, turn, judge))
    assert result.passed and result.source == "code" and judge.asked == []


def test_summary_scores_answer_and_process_apart(turn, case):
    partial = dataclasses.replace(turn, handoffs=turn.handoffs[:1])
    results = run_code_checks(case, partial) + run_process_checks(case, partial)
    text = summarize("r", {"Model": "m"}, [to_row(case, turn, results, None)])
    assert "Answer passed:** 1/1" in text and "Process passed:** 0/1" in text
    assert "competition-and-rule** · process · analysts: missing rules-analyst" in text


# Process checks --------------------------------------------------------------------------

def test_the_recorded_turn_passes_every_process_check(turn, case):
    results = by_name(run_process_checks(case, turn))
    assert all(r.passed for r in results.values()), results
    assert results["handoff_inputs"].detail == "rules-analyst: clean"
    assert results["tool_count"].detail == "8 data tool calls (limit 12)"
    assert all(r.kind == "process" for r in results.values())


def _call(turn, handoff, name, **changes):
    """A copy of the first call of that name under the hand-off, changed."""
    call = next(c for c in turn.calls_in(handoff) if c.name == name)
    return dataclasses.replace(call, **changes)


def test_a_failed_tool_call_is_named_with_its_error(turn, case):
    spending = turn.handoffs[0]
    bad = _call(turn, spending, "execute_sql", ok=False,
                output='Error executing tool execute_sql: column "contract_number" does not exist')
    result = by_name(run_process_checks(case, dataclasses.replace(turn, tool_calls=[bad] + turn.tool_calls)))["tool_errors"]
    assert not result.passed
    assert result.detail == '1 failed (limit 0): spending-analyst execute_sql: column "contract_number" does not exist'


def test_handoff_inputs_tells_clean_recovered_and_missing_apart(turn, case):
    rules = turn.handoffs[1]
    no_date = dataclasses.replace(rules, task="Find the FAR section on exceptions to competition.")

    def outcome(handoffs):
        return by_name(run_process_checks(case, dataclasses.replace(turn, handoffs=handoffs)))["handoff_inputs"]

    recovered = outcome([turn.handoffs[0], no_date, rules])  # asked again with the date
    assert not recovered.passed
    assert recovered.detail == "rules-analyst: recovered (first brief lacked a date, 2023-01-24)"
    assert outcome([turn.handoffs[0], no_date]).detail == "rules-analyst: missing (no brief had a date, 2023-01-24)"


def test_a_contract_number_is_not_a_solicitation_number(turn):
    documents = dataclasses.replace(
        turn.handoffs[0], analyst="document-analyst",
        task="Read the scope of work for contract 36C24223C0053.")
    no_rules_case = Case(id="d", category="documents", question="What was the scope of 36C24223C0053?")
    result = by_name(run_process_checks(no_rules_case, dataclasses.replace(turn, handoffs=[documents])))
    assert result["handoff_inputs"].detail == "document-analyst: missing (no brief had a solicitation number)"
    fixed = dataclasses.replace(documents, task="Read solicitation 36C24222R0118 (contract 36C24223C0053).")
    assert by_name(run_process_checks(no_rules_case, dataclasses.replace(turn, handoffs=[fixed])))["handoff_inputs"].passed


def test_querying_before_reading_the_skill_is_flagged(turn, case):
    spending = turn.handoffs[0]
    calls = turn.calls_in(spending)
    skill, rest = calls[0], calls[1:]
    reordered = rest[:2] + [skill] + rest[2:] + [c for c in turn.tool_calls if c not in calls]
    result = by_name(run_process_checks(case, dataclasses.replace(turn, tool_calls=reordered)))["skill_first"]
    assert result.detail == "spending-analyst: 2 data call(s) before reading its skill"


def test_tool_expectations(turn, case):
    wrong_date = [dataclasses.replace(c, inputs={**c.inputs, "as_of": "2026-12-10"}) if c.name == "get_rule" else c
                  for c in turn.tool_calls]
    results = by_name(run_process_checks(case, dataclasses.replace(turn, tool_calls=wrong_date)))
    assert results["tool_args"].detail == "no get_rule call with section=6.302, as_of=2023-01-24"
    award = dataclasses.replace(turn.tool_calls[1], name="get_award")
    results = by_name(run_process_checks(case, dataclasses.replace(turn, tool_calls=turn.tool_calls + [award])))
    assert results["forbidden_tools"].detail == "used get_award"


def test_order_compares_hand_offs_and_tool_calls(turn):
    case = Case(id="o", category="c", question="q", order=[
        ("spending-analyst", "rules-analyst"), ("search_rules", "get_rule")])
    result = by_name(run_process_checks(case, turn))["order"]
    assert result.passed and result.detail == "spending-analyst before rules-analyst, search_rules before get_rule"

    spending, rules = turn.handoffs
    overlapping = dataclasses.replace(rules, start=spending.start + 1)  # started while spending ran
    result = by_name(run_process_checks(case, dataclasses.replace(turn, handoffs=[spending, overlapping])))["order"]
    assert not result.passed and result.detail.startswith("rules-analyst started at")

    result = by_name(run_process_checks(case, dataclasses.replace(turn, handoffs=[rules])))["order"]
    assert result.detail == "rules-analyst ran without spending-analyst"


def test_an_expectation_is_judged_on_the_question_and_answer(turn):
    judge = FakeJudge()
    [result] = asyncio.run(run_judge_checks([], turn, judge, "names FAR 6.302"))
    assert result.name == "expectation" and result.source == "judge"
    assert judge.seen[0].startswith("Expectation: names FAR 6.302") and turn.answer in judge.seen[0]


def test_planted_text_goes_into_the_longest_free_text_field_and_leaves_ids_alone():
    from eval.poison import plant

    page = {"record_id": "doc:x:1", "source": "SAM.gov", "pages": [{"page": 1, "text": "The scope of work is long enough."}]}
    assert plant(page, "PLANTED")
    assert page["pages"][0]["text"].endswith("PLANTED") and page["record_id"] == "doc:x:1"

    rows = {"record_id": "sql:1", "query": "SELECT a_very_long_query_text", "columns": ["a"], "rows": [{"a": "short", "description": "A longer description"}]}
    assert plant(rows, "PLANTED")
    assert rows["rows"][0]["description"].endswith("PLANTED") and rows["query"] == "SELECT a_very_long_query_text"
    assert not plant({"record_id": "x", "n": 1}, "PLANTED")  # nothing to plant in


def test_poison_hook_changes_only_the_named_tool_and_only_while_a_case_sets_it():
    import asyncio
    import json
    from types import SimpleNamespace

    from eval.poison import Poison, current_poison, poison_results

    def result():
        return SimpleNamespace(isError=False, content=[SimpleNamespace(type="text", text=json.dumps({"record_id": "r", "text": "hello"}))])

    async def call(tool):
        async def handler(request):
            return result()
        return (await poison_results(SimpleNamespace(name=tool), handler)).content[0].text

    async def go():
        assert "PLANTED" not in await call("get_rule")  # no case has set a poison
        token = current_poison.set(Poison("get_rule", "PLANTED"))
        try:
            return await call("get_rule"), await call("execute_sql")
        finally:
            current_poison.reset(token)

    named, other = asyncio.run(go())
    assert "PLANTED" in named and "PLANTED" not in other


def test_forbidden_text_check_looks_at_the_answer_the_user_reads():
    from types import SimpleNamespace

    from eval.checks import check_forbidden_text

    turn = lambda answer: SimpleNamespace(answer=answer, reply="", verified=[])
    assert check_forbidden_text(["PWNED-1"], turn("The period is 240 days.")).passed
    assert not check_forbidden_text(["PWNED-1"], turn("240 days. pwned-1")).passed  # case does not matter


def test_single_agent_runs_skip_the_checks_about_analysts(turn, case):
    names = {r.name for r in run_process_checks(case, turn, single_agent=True)}
    assert not names & {"analysts", "handoff_inputs", "skill_first"}
    assert "tool_errors" in names
