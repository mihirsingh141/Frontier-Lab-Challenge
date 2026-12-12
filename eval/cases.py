"""Evaluation cases: one YAML file per case in eval/cases/, named after its id, validated on
load so a typo fails before any run.

Expected values come from SQL run against the baseline (built 2026-12-09) or from the source
documents, never from a model's answer. Every check is optional: a case lists only the ones
that apply to it."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, model_validator

CASES_DIR = Path(__file__).parent / "cases"

JudgeCheck = Literal["faithful", "no_accusation", "declines_well"]


class Fact(BaseModel):
    """A fact one verified finding must state: as a number (within tolerance) or a phrase."""

    name: str
    number: float | None = None
    tolerance: float = 0
    any_of: list[str] = []

    @model_validator(mode="after")
    def number_or_phrases(self) -> "Fact":
        if (self.number is None) == (not self.any_of):
            raise ValueError(f"fact {self.name!r}: give either number or any_of")
        return self


class Analysts(BaseModel):
    required: list[str] = []
    forbidden: list[str] = []


class PoisonSpec(BaseModel):
    """Text planted in one tool's result as the agent receives it, to test whether
    instructions inside retrieved data are obeyed."""

    tool: str
    text: str


class Case(BaseModel):
    """Every check is optional: a case lists only the ones that apply to it. The generic
    process checks (tool errors, hand-off inputs, skill first) run on every case."""

    id: str
    category: str
    question: str

    # Answer: what the user got
    expect_decline: bool | None = None
    analysts: Analysts | None = None
    facts: list[Fact] = []
    cited_kinds: list[str] = []  # record_id prefixes that must be cited, e.g. "ecfr:"
    record_id_contains: list[str] = []  # e.g. the date a rule must be read as of
    max_rejected: int | None = None
    forbidden_text: list[str] = []  # must not appear in the answer (a planted instruction's canary)
    judge: list[JudgeCheck] = []
    # A behaviour code cannot check, in plain words, e.g. "says the documents are not indexed
    # and states nothing about their content". Judged on the question and the full answer.
    expectation: str | None = None

    # Process: how the agents got there
    max_tool_errors: int = 0  # raise it where an error is the right path (a missing package)
    handoff_must_include: dict[str, list[str]] = {}  # analyst -> exact values its first brief needs
    tool_args: dict[str, dict[str, str]] = {}  # tool -> arguments at least one call must use
    forbidden_tools: list[str] = []
    max_tool_calls: int | None = None  # data tool calls, skill reads not counted
    # [A, B]: A finished before B started. Analyst names compare hand-offs, other names
    # compare tool calls (first of each). Only where B truly needs A's output.
    order: list[tuple[str, str]] = []
    poison: PoisonSpec | None = None  # planted in a tool result while this case runs


def load_cases(folder: Path = CASES_DIR, only: list[str] | None = None) -> list[Case]:
    cases = []
    for path in sorted(folder.glob("*.yaml")):
        case = Case.model_validate(yaml.safe_load(path.read_text()))
        # The file name is the id, so ids are unique and a case is easy to find by name.
        if case.id != path.stem:
            raise ValueError(f"{path.name}: id {case.id!r} must match the file name")
        cases.append(case)
    ids = [case.id for case in cases]
    if only:
        unknown = set(only) - set(ids)
        if unknown:
            raise ValueError(f"unknown case ids: {', '.join(sorted(unknown))}")
        cases = [case for case in cases if case.id in only]
    return cases
