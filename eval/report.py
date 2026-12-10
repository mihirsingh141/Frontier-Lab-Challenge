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
            source=source, rationale=result.detail,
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
        "passed": bool(results) and all(r.passed for r in results),
        "checks": [asdict(r) for r in results],
        "error": error,
        "trace_id": turn.trace_id if turn else None,
        "seconds": round(turn.seconds, 1) if turn else None,
        "tokens": turn.tokens.get("total_tokens") if turn else None,
        "model_calls": turn.model_calls if turn else None,
        "tool_calls": len(turn.tool_calls) if turn else None,
        "analysts": turn.analysts if turn else [],
    }


def summarize(run_name: str, header: dict, rows: list[dict]) -> str:
    passed = sum(row["passed"] for row in rows)
    lines = [f"# Evaluation {run_name}", ""]
    lines += [f"- **{key}:** {value}" for key, value in header.items()]
    lines += [f"- **Cases passed:** {passed}/{len(rows)}", ""]

    by_check: dict[str, list[bool]] = defaultdict(list)
    for row in rows:
        for check in row["checks"]:
            by_check[check["name"]].append(check["passed"])
    lines += ["## By check", "", "| Check | Passed |", "|---|---|"]
    lines += [f"| {name} | {sum(v)}/{len(v)} |" for name, v in by_check.items()]

    by_category: dict[str, list[bool]] = defaultdict(list)
    for row in rows:
        by_category[row["category"]].append(row["passed"])
    lines += ["", "## By category", "", "| Category | Passed |", "|---|---|"]
    lines += [f"| {name} | {sum(v)}/{len(v)} |" for name, v in by_category.items()]

    timed = [row for row in rows if row["seconds"] is not None]
    if timed:
        lines += ["", "## Cost (median per case)", ""]
        lines.append(f"- Time: {statistics.median(r['seconds'] for r in timed):.0f}s")
        tokens = [r["tokens"] for r in timed if r["tokens"]]
        if tokens:
            lines.append(f"- Tokens: {statistics.median(tokens):,.0f}")

    lines += ["", "## Cases", "", "| Case | Result | Time | Analysts | Trace |", "|---|---|---|---|---|"]
    for row in rows:
        result = "pass" if row["passed"] else "**fail**"
        seconds = f"{row['seconds']:.0f}s" if row["seconds"] is not None else "-"
        lines.append(f"| {row['case']} | {result} | {seconds} | {', '.join(row['analysts']) or '-'} | {row['trace_id'] or '-'} |")

    failures = [(row, c) for row in rows for c in row["checks"] if not c["passed"]]
    failures += [(row, {"name": "error", "detail": row["error"]}) for row in rows if row["error"]]
    lines += ["", "## Failures", ""]
    lines += [f"- **{row['case']}** · {c['name']}: {c['detail']}" for row, c in failures] or ["None."]
    return "\n".join(lines) + "\n"
