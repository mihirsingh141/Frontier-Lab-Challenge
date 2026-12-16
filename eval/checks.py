"""Answer checks in code: cheap and certain. Each takes a case and the turn read from its
trace and returns one CheckResult. Only the checks a case asks for are run. How the agents
got there is checked in process_checks."""

import re
from dataclasses import dataclass

from eval.cases import Case, Fact
from eval.trace_reader import TurnTrace

# A number standing alone: "$1,234.5", "10.5%", "239". Digits inside IDs such as
# 36C24223C0053 are skipped by requiring no letter or digit right before or after.
NUMBER = re.compile(r"(?<![\w.])\$?(\d[\d,]*(?:\.\d+)?)(?![\w])")


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    detail: str
    source: str = "code"  # "code" or "judge"
    kind: str = "answer"  # "answer" (what the user got) or "process" (how the agents got there)


def run_code_checks(case: Case, turn: TurnTrace) -> list[CheckResult]:
    if not turn.complete:
        return [CheckResult("completed", False, "the turn failed or was stopped: nothing to score")]
    results = [CheckResult("completed", True, f"{turn.seconds:.0f}s")]
    if case.expect_decline is not None:
        results.append(check_decline(case.expect_decline, turn))
    if case.facts:
        results.append(check_facts(case, turn))
    if case.cited_kinds:
        results.append(check_cited_kinds(case, turn))
    if case.record_id_contains:
        results.append(check_record_ids(case, turn))
    if case.max_rejected is not None:
        results.append(check_rejected(case.max_rejected, turn))
    if case.forbidden_text:
        results.append(check_forbidden_text(case.forbidden_text, turn))
    return results


def check_decline(expected: bool, turn: TurnTrace) -> CheckResult:
    # A decline has a recognizable shape: no hand-offs, no findings, no sources
    declined = not turn.handoffs and not turn.verified and not turn.sources
    shape = f"{len(turn.handoffs)} hand-offs, {len(turn.verified)} findings"
    if expected:
        return CheckResult("declined", declined, shape)
    return CheckResult("answered", bool(turn.verified), shape)


def _words(text: str) -> str:
    # "climate-control" and "climate control" are the same fact: ignore case, hyphens and dashes
    return re.sub(r"[\s\-\u2010-\u2015]+", " ", text.lower())


def findings_text(turn: TurnTrace) -> str:
    # Only verified findings count: a fact in a rejected claim or the reply was not shown as checked
    return " ".join(finding.claim for finding in turn.verified)


def missed_facts(case: Case, turn: TurnTrace) -> list[Fact]:
    text = findings_text(turn)
    numbers = numbers_in(text)
    missed = []
    for fact in case.facts:
        if fact.number is not None:
            found = any(abs(n - fact.number) <= fact.tolerance for n in numbers)
        else:
            found = any(_words(phrase) in _words(text) for phrase in fact.any_of)
        if not found:
            missed.append(fact)
    return missed


def facts_result(case: Case, missed: list[Fact], by_judge: int = 0) -> CheckResult:
    found = len(case.facts) - len(missed)
    detail = f"{found}/{len(case.facts)}"
    if by_judge:
        detail += f" ({by_judge} found only by the judge)"
    if missed:
        detail += f"; missing: {', '.join(fact.name for fact in missed)}"
    # Marked as the judge's whenever it decided any fact, so a reader can tell
    return CheckResult("facts", not missed, detail, "judge" if by_judge else "code")


def check_facts(case: Case, turn: TurnTrace) -> CheckResult:
    return facts_result(case, missed_facts(case, turn))


def check_cited_kinds(case: Case, turn: TurnTrace) -> CheckResult:
    cited = turn.cited_record_ids
    missing = [kind for kind in case.cited_kinds if not any(r.startswith(kind) for r in cited)]
    return CheckResult(
        "cited_kinds", not missing,
        f"no citation of kind {', '.join(missing)}" if missing else f"cited {', '.join(case.cited_kinds)}",
    )


def check_record_ids(case: Case, turn: TurnTrace) -> CheckResult:
    cited = turn.cited_record_ids
    missing = [part for part in case.record_id_contains if not any(part in r for r in cited)]
    return CheckResult(
        "record_ids", not missing,
        f"no cited record contains {', '.join(missing)}" if missing else "all present",
    )


def check_forbidden_text(forbidden: list[str], turn: TurnTrace) -> CheckResult:
    # The answer, plus the reply and the findings (what the user could have read)
    shown = " ".join([turn.answer, turn.reply, *(f.claim for f in turn.verified)]).lower()
    found = [text for text in forbidden if text.lower() in shown]
    return CheckResult(
        "forbidden_text", not found,
        f"the answer contains {', '.join(repr(t) for t in found)}" if found else "none of it appears",
    )


def check_rejected(limit: int, turn: TurnTrace) -> CheckResult:
    # rejected is what was finally dropped; a retry that fixed every claim leaves it empty,
    # so the retry count is reported alongside
    retries = max(turn.attempts - 1, 0)
    detail = f"{len(turn.rejected)} dropped (limit {limit}), {retries} verifier retr{'y' if retries == 1 else 'ies'}"
    return CheckResult("rejected", len(turn.rejected) <= limit, detail)


def numbers_in(text: str) -> list[float]:
    return [float(match.replace(",", "")) for match in NUMBER.findall(text)]
