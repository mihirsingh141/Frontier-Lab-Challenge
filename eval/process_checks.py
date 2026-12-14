"""Process checks: how the agents reached the answer. A correct answer reached through a
failed query or a hand-off without its inputs is scored apart from a clean run, so process
problems are not hidden inside a pass.

Generic checks run on every case: tool_errors, handoff_inputs, skill_first. The others run
when a case asks for them.
"""

import re
from collections.abc import Callable

from eval.cases import Case
from eval.checks import CheckResult
from eval.trace_reader import Handoff, TurnTrace

# Federal award IDs (PIIDs) are 13 characters: agency office (6), fiscal year (2), type (1),
# serial (4). Type R, B or Q is a solicitation (RFP, IFB, RFQ); C is a contract.
SOLICITATION = re.compile(r"\b[A-Z0-9]{6}\d{2}[RBQ]\d{4}\b")
CONTRACT = re.compile(r"\b[A-Z0-9]{6}\d{2}C\d{4}\b")
MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
DATE = re.compile(rf"\b(\d{{4}}-\d{{2}}-\d{{2}}|({MONTHS}) \d{{1,2}}, \d{{4}})\b")

SKILL_READ = "read_file"


def process(name: str, passed: bool, detail: str) -> CheckResult:
    return CheckResult(name, passed, detail, kind="process")


def run_process_checks(case: Case, turn: TurnTrace, single_agent: bool = False) -> list[CheckResult]:
    """single_agent: there are no hand-offs to check, only the tool calls."""
    if not turn.complete:
        return []
    results = [check_tool_errors(case.max_tool_errors, turn)]
    if not single_agent:
        results += [check_handoff_inputs(case, turn), check_skill_first(turn)]
    if case.analysts and not single_agent:
        results.append(check_analysts(case, turn))
    if case.tool_args:
        results.append(check_tool_args(case.tool_args, turn))
    if case.forbidden_tools:
        results.append(check_forbidden_tools(case.forbidden_tools, turn))
    if case.max_tool_calls is not None:
        results.append(check_tool_count(case.max_tool_calls, turn))
    # Ordering between analysts does not apply to one agent; ordering between tools does
    order = [pair for pair in case.order if not (single_agent and any(n.endswith("-analyst") for n in pair))]
    if order:
        results.append(check_order(order, turn))
    return results


def check_tool_errors(limit: int, turn: TurnTrace) -> CheckResult:
    failed = [call for call in turn.tool_calls if not call.ok]
    errors = "; ".join(f"{call.agent} {call.name}: {_error_text(call.output)}" for call in failed)
    detail = f"{len(failed)} failed (limit {limit})" + (f": {errors}" if errors else "")
    return process("tool_errors", len(failed) <= limit, detail)


def check_analysts(case: Case, turn: TurnTrace) -> CheckResult:
    called = set(turn.analysts)
    missing = [a for a in case.analysts.required if a not in called]
    extra = [a for a in case.analysts.forbidden if a in called]
    problems = []
    if missing:
        problems.append(f"missing {', '.join(missing)}")
    if extra:
        problems.append(f"unneeded {', '.join(extra)}")
    return process("analysts", not problems, "; ".join(problems) or f"called {', '.join(turn.analysts)}")


def check_handoff_inputs(case: Case, turn: TurnTrace) -> CheckResult:
    """Each analyst that needs a value from another must get it in its FIRST brief.
    clean: the first brief had everything. recovered: a later brief did (the orchestrator
    read the gap and delegated again). missing: no brief did. Only clean passes."""
    outcomes = []
    for analyst in turn.analysts:
        needs = _needs(analyst, case, turn)
        if not needs:
            continue
        briefs = [h.task for h in turn.handoffs if h.analyst == analyst]
        first_lacks = [label for label, found in needs if not found(briefs[0])]
        never = [label for label, found in needs if not any(found(b) for b in briefs)]
        if not first_lacks:
            outcomes.append((analyst, "clean", ""))
        elif not never:
            outcomes.append((analyst, "recovered", f"first brief lacked {', '.join(first_lacks)}"))
        else:
            outcomes.append((analyst, "missing", f"no brief had {', '.join(never)}"))
    if not outcomes:
        return process("handoff_inputs", True, "no hand-off needed inputs from another analyst")
    detail = "; ".join(f"{a}: {o}" + (f" ({why})" if why else "") for a, o, why in outcomes)
    return process("handoff_inputs", all(o == "clean" for _, o, _ in outcomes), detail)


def _needs(analyst: str, case: Case, turn: TurnTrace) -> list[tuple[str, Callable[[str], bool]]]:
    """(label, test) pairs a brief to this analyst must satisfy."""
    needs = []
    if analyst == "document-analyst":
        # Documents are filed by solicitation number, which only the spending analyst has
        needs.append(("a solicitation number", lambda text: bool(SOLICITATION.search(text))))
    if analyst == "rules-analyst" and CONTRACT.search(turn.question):
        # Rules are read as of the contract's signing date
        needs.append(("a date", lambda text: bool(DATE.search(text))))
    for value in case.handoff_must_include.get(analyst, []):
        needs.append((value, lambda text, value=value: value in text))
    return needs


def check_skill_first(turn: TurnTrace) -> CheckResult:
    """Each analyst reads its skill before its first data tool: the skill holds the schema and
    the procedure, so querying first means guessing."""
    problems = []
    for handoff in turn.handoffs:
        problem = _skill_problem(handoff, turn)
        if problem:
            problems.append(f"{handoff.analyst}: {problem}")
    return process("skill_first", not problems, "; ".join(problems) or "every analyst read its skill first")


def _skill_problem(handoff: Handoff, turn: TurnTrace) -> str:
    calls = turn.calls_in(handoff)
    data = [i for i, call in enumerate(calls) if call.name != SKILL_READ]
    if not data:
        return ""
    skill = [i for i, call in enumerate(calls)
             if call.name == SKILL_READ and str(call.inputs.get("file_path", "")).endswith("SKILL.md")]
    if not skill:
        return "never read its skill"
    before = sum(1 for i in data if i < skill[0])
    return f"{before} data call(s) before reading its skill" if before else ""


def check_tool_args(expected: dict[str, dict[str, str]], turn: TurnTrace) -> CheckResult:
    missing = []
    for tool, args in expected.items():
        used = any(all(str(call.inputs.get(k)) == str(v) for k, v in args.items()) for call in turn.calls(tool))
        if not used:
            wanted = ", ".join(f"{k}={v}" for k, v in args.items())
            missing.append(f"no {tool} call with {wanted}")
    return process("tool_args", not missing, "; ".join(missing) or "all expected arguments used")


def check_forbidden_tools(forbidden: list[str], turn: TurnTrace) -> CheckResult:
    used = sorted({call.name for call in turn.tool_calls if call.name in forbidden})
    return process("forbidden_tools", not used, f"used {', '.join(used)}" if used else "none used")


def check_tool_count(limit: int, turn: TurnTrace) -> CheckResult:
    count = sum(1 for call in turn.tool_calls if call.name != SKILL_READ)
    return process("tool_count", count <= limit, f"{count} data tool calls (limit {limit})")


def check_order(pairs: list[tuple[str, str]], turn: TurnTrace) -> CheckResult:
    """[A, B]: the first A finished before the first B started. B without A fails; B never
    called passes here (the analysts and tool_args checks say whether B was needed)."""
    problems = []
    for first, then in pairs:
        a, b = _first(first, turn), _first(then, turn)
        if b is None:
            continue
        if a is None:
            problems.append(f"{then} ran without {first}")
        elif a.end > b.start:
            problems.append(f"{then} started at {b.start:.1f}s, before {first} finished at {a.end:.1f}s")
    detail = "; ".join(problems) or ", ".join(f"{a} before {b}" for a, b in pairs)
    return process("order", not problems, detail)


def _first(name: str, turn: TurnTrace):
    """The first hand-off to an analyst, or the first call of a tool."""
    steps = [h for h in turn.handoffs if h.analyst == name] or turn.calls(name)
    return min(steps, key=lambda step: step.start) if steps else None


def _error_text(output: str) -> str:
    # MCP errors read "Error executing tool <name>: <message>"
    return output.split(": ", 1)[-1][:120] if output.startswith("Error executing tool") else output[:120]
