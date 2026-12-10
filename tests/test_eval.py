"""Scorers on the real trace in tests/fixtures (the competition-and-rule case, which passed),
plus edited copies of it for the failures."""

import asyncio
import dataclasses
from pathlib import Path

import pytest
from mlflow.entities import Trace

from eval.cases import Case, load_cases
from eval.checks import numbers_in, run_code_checks
from eval.judge import Judge, Verdict, run_judge_checks
from eval.report import summarize, to_row
from eval.trace_reader import read_turn

FIXTURE = Path(__file__).parent / "fixtures" / "trace_competition_and_rule.json"


@pytest.fixture(scope="module")
def turn():
    return read_turn(Trace.from_json(FIXTURE.read_text()))


@pytest.fixture(scope="module")
def case():
    return load_cases(only=["competition-and-rule"])[0]


def by_name(results):
    return {r.name: r for r in results}


def test_every_case_in_the_file_loads():
    assert load_cases()


def test_a_fact_needs_a_number_or_phrases():
    with pytest.raises(ValueError):
        Case.model_validate({"id": "x", "category": "c", "question": "q", "facts": [{"name": "empty"}]})


def test_the_recorded_turn_passes_every_code_check(turn, case):
    results = by_name(run_code_checks(case, turn))
    assert all(r.passed for r in results.values()), results
    assert results["facts"].detail == "5/5"
    assert set(results) == {"completed", "answered", "analysts", "facts", "cited_kinds", "record_ids", "rejected"}


def test_failures_name_what_went_wrong(turn, case):
    # The same turn, as if the orchestrator had skipped the rules analyst and kept one claim
    spending_only = dataclasses.replace(
        turn,
        handoffs=turn.handoffs[:1],
        verified=[f for f in turn.verified if "6.302" not in f.claim],
    )
    results = by_name(run_code_checks(case, spending_only))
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


def test_summary_lists_failures_with_reasons(turn, case):
    results = run_code_checks(case, dataclasses.replace(turn, handoffs=turn.handoffs[:1]))
    text = summarize("r", {"Model": "m"}, [to_row(case, turn, results, None)])
    assert "Cases passed:** 0/1" in text
    assert "competition-and-rule** · analysts: missing rules-analyst" in text
