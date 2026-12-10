"""Records an evaluation: scores onto each trace in MLflow, one JSON line per case, and a
Markdown summary with every failure and its reason."""

import json
import statistics
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path

import mlflow
from mlflow.entities import AssessmentSource, AssessmentSourceType

from eval.checks import CheckResult

RESULTS_DIR = Path(__file__).parent / "results"


def log_scores(trace_id: str, results: list[CheckResult], judge_name: str | None) -> None:
    """Each check becomes a feedback on the trace, shown next to its spans in the MLflow UI."""
    for result in results:
        if result.source == "judge":
            source = AssessmentSource(source_type=AssessmentSourceType.LLM_JUDGE, source_id=judge_name or "judge")
        else:
            source = AssessmentSource(source_type=AssessmentSourceType.CODE, source_id="eval.checks")
        mlflow.log_feedback(
            trace_id=trace_id, name=result.name, value=result.passed,
            source=source, rationale=result.detail, metadata={"kind": result.kind},
        )


def write_results(run_name: str, header: dict, rows: list[dict]) -> Path:
    RESULTS_DIR.mkdir(exist_ok=True)
    jsonl = RESULTS_DIR / f"{run_name}.jsonl"
    with jsonl.open("w") as file:
        for row in rows:
            file.write(json.dumps(row, default=str) + "\n")
    summary = RESULTS_DIR / f"{run_name}.md"
    summary.write_text(summarize(run_name, header, rows))
    return summary


def to_row(case, turn, results: list[CheckResult], error: str | None) -> dict:
    return {
        "case": case.id,
        "category": case.category,
        # A case with no scorable turn fails both
        "answer_passed": bool(results) and all(r.passed for r in results if r.kind == "answer"),
        "process_passed": bool(results) and all(r.passed for r in results if r.kind == "process"),
        "checks": [asdict(r) for r in results],
        "error": error,
        "trace_id": turn.trace_id if turn else None,
        "seconds": round(turn.seconds, 1) if turn else None,
        "tokens": turn.tokens.get("total_tokens") if turn else None,
        "model_calls": turn.model_calls if turn else None,
        "tool_calls": sum(c.name != "read_file" for c in turn.tool_calls) if turn else None,  # data calls
        "analysts": turn.analysts if turn else [],
    }


def summarize(run_name: str, header: dict, rows: list[dict]) -> str:
    """Answer and process are scored apart: a right answer reached through a failed query
    or a hand-off without its inputs is not a clean run."""
    answer = sum(row["answer_passed"] for row in rows)
    process = sum(row["process_passed"] for row in rows)
    lines = [f"# Evaluation {run_name}", ""]
    lines += [f"- **{key}:** {value}" for key, value in header.items()]
    lines += [f"- **Answer passed:** {answer}/{len(rows)} (what the user got)",
              f"- **Process passed:** {process}/{len(rows)} (how the agents got there)", ""]

    by_check: dict[tuple[str, str], list[bool]] = defaultdict(list)
    for row in rows:
        for check in row["checks"]:
            by_check[(check["kind"], check["name"])].append(check["passed"])
    lines += ["## By check", "", "| Kind | Check | Passed |", "|---|---|---|"]
    lines += [f"| {kind} | {name} | {sum(v)}/{len(v)} |" for (kind, name), v in by_check.items()]

    by_category: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_category[row["category"]].append(row)
    lines += ["", "## By category", "", "| Category | Answer | Process |", "|---|---|---|"]
    for name, group in by_category.items():
        a = sum(r["answer_passed"] for r in group)
        p = sum(r["process_passed"] for r in group)
        lines.append(f"| {name} | {a}/{len(group)} | {p}/{len(group)} |")

    timed = [row for row in rows if row["seconds"] is not None]
    if timed:
        lines += ["", "## Cost (median per case)", ""]
        lines.append(f"- Time: {statistics.median(r['seconds'] for r in timed):.0f}s")
        tokens = [r["tokens"] for r in timed if r["tokens"]]
        if tokens:
            lines.append(f"- Tokens: {statistics.median(tokens):,.0f}")
        lines.append(f"- Data tool calls: {statistics.median(r['tool_calls'] for r in timed):.0f}")

    lines += ["", "## Cases", "", "| Case | Answer | Process | Time | Analysts | Trace |", "|---|---|---|---|---|---|"]
    for row in rows:
        seconds = f"{row['seconds']:.0f}s" if row["seconds"] is not None else "-"
        lines.append(
            f"| {row['case']} | {_mark(row['answer_passed'])} | {_mark(row['process_passed'])} | {seconds} "
            f"| {', '.join(row['analysts']) or '-'} | {row['trace_id'] or '-'} |"
        )

    failures = [(row, c) for row in rows for c in row["checks"] if not c["passed"]]
    failures += [(row, {"kind": "run", "name": "error", "detail": row["error"]}) for row in rows if row["error"]]
    lines += ["", "## Failures", ""]
    lines += [f"- **{row['case']}** · {c['kind']} · {c['name']}: {c['detail']}" for row, c in failures] or ["None."]
    return "\n".join(lines) + "\n"


def _mark(passed: bool) -> str:
    return "pass" if passed else "**fail**"
