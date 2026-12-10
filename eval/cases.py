"""Evaluation cases: loaded from cases.yaml and validated, so a typo fails before any run."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, model_validator

CASES_FILE = Path(__file__).parent / "cases.yaml"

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


def load_cases(path: Path = CASES_FILE, only: list[str] | None = None) -> list[Case]:
    cases = [Case.model_validate(raw) for raw in yaml.safe_load(path.read_text())]
    ids = [case.id for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("case ids must be unique")
    if only:
        unknown = set(only) - set(ids)
        if unknown:
            raise ValueError(f"unknown case ids: {', '.join(sorted(unknown))}")
        cases = [case for case in cases if case.id in only]
    return cases
