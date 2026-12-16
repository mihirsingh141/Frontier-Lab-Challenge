"""Runs the evaluation cases through the review service and scores each turn from its MLflow
trace. Needs Postgres, OpenSearch and MLflow running (make up), not the API.

  uv run python -m eval.run --model openai/gpt-6-luna                 every case
  uv run python -m eval.run --model openai/gpt-6-luna --case competition-and-rule
  uv run python -m eval.run --rescore <run name>                      score stored traces again
  add --no-judge to run the code checks only
  add --cases eval/cases_long for the long multi-part tasks instead of the golden set,
  or --cases eval/cases_extra for the 16 cases kept out of the core set to save cost
  add --agent single to run the single-agent baseline: answers and cost compare directly with
  multi-agent; process checks about analysts and hand-offs are skipped

Each case gets a new conversation, kept in memory: evaluation turns never appear in the
chat UI. Scores are written onto each trace and to eval/results/<run name>.md and .jsonl.
"""

import argparse
import asyncio
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import mlflow

from eval.cases import CASES_DIR, Case, load_cases
from eval.checks import CheckResult, run_code_checks
from eval.judge import Judge, LlmJudge, recheck_facts, run_judge_checks
from eval.poison import Poison, current_poison, poison_results
from eval.process_checks import run_process_checks
from eval.report import log_scores, to_row, write_results
from eval.trace_reader import TurnTrace, read_turn
from eval.trace_store import TraceNotFound, connect, find_turn_traces, require_mlflow
from src.agents.mcp_tools import McpToolbox
from src.config import load_app_config, settings
from src.review_service import build_review_service
from src.utils.checkpointer.memory_checkpointer import build_memory_saver
from src.utils.logging_setup import configure_logging
from src.utils.llm_provider.base import create_chat_model
from src.utils.tracing import create_tracer

DEFAULT_JUDGE = "anthropic/claude-sonnet-5-5"
TAG_RUN, TAG_CASE, TAG_MODEL, TAG_VERIFICATION = "eval.run", "eval.case", "eval.model", "eval.verification"
TAG_AGENT = "eval.agent"


async def run(cases: list[Case], model: str, judge: Judge | None, judge_name: str | None,
              run_name: str, experiment_id: str, verification: str = "simple",
              agent: str = "multi") -> list[dict]:
    config = load_app_config()
    tracer = create_tracer(settings, config)
    tracer.start()  # before the agents are built, so autologging sees every call
    rows = []
    async with McpToolbox(interceptors=(poison_results,)) as toolbox:
        service = build_review_service(
            build_memory_saver(), toolbox.tools, None, tracer, model, verification, agent
        )
        for number, case in enumerate(cases, 1):
            print(f"[{number}/{len(cases)}] {case.id}", flush=True)
            conversation_id, error = str(uuid4()), None
            planted = current_poison.set(Poison(case.poison.tool, case.poison.text) if case.poison else None)
            try:
                await service.review(case.question, conversation_id)
            except Exception as failure:  # scored as a failed case; the trace may still say why
                error = f"{type(failure).__name__}: {failure}"
            finally:
                current_poison.reset(planted)
            try:
                trace = find_turn_traces(experiment_id, conversation_id)[-1]
            except TraceNotFound as missing:
                rows.append(to_row(case, None, [], error or str(missing)))
                continue
            tags = ((TAG_RUN, run_name), (TAG_CASE, case.id), (TAG_MODEL, model), (TAG_VERIFICATION, verification),
                    (TAG_AGENT, agent))
            for key, value in tags:
                mlflow.set_trace_tag(trace.info.trace_id, key, value)
            rows.append(await score(case, read_turn(trace), judge, judge_name, error, agent))
            row = rows[-1]
            print(f"    answer {'pass' if row['answer_passed'] else 'FAIL'}, "
                  f"process {'pass' if row['process_passed'] else 'FAIL'}", flush=True)
    return rows


async def rescore(run_name: str, judge: Judge | None, judge_name: str | None,
                  experiment_id: str, folder: Path = CASES_DIR) -> tuple[str, list[dict]]:
    """Scores the traces of an earlier run again, without running the agent: for a changed
    check, fact or judge prompt."""
    traces = mlflow.search_traces(
        locations=[experiment_id], filter_string=f"tags.`{TAG_RUN}` = '{run_name}'",
        order_by=["timestamp_ms ASC"], return_type="list",
    )
    if not traces:
        raise SystemExit(f"No traces tagged {TAG_RUN}={run_name}")
    cases = {case.id: case for case in load_cases(folder)}
    rows = []
    for trace in traces:
        case = cases.get(trace.info.tags.get(TAG_CASE))
        if case is None:  # its case file was removed since
            continue
        rows.append(await score(
            case, read_turn(trace), judge, judge_name, None, trace.info.tags.get(TAG_AGENT, "multi")
        ))
    return traces[0].info.tags.get(TAG_MODEL, "?"), rows


async def score(case: Case, turn: TurnTrace, judge: Judge | None, judge_name: str | None,
                error: str | None, agent: str = "multi") -> dict:
    results: list[CheckResult] = run_code_checks(case, turn) + run_process_checks(case, turn, agent == "single")
    if judge and (case.judge or case.expectation or case.facts):
        mlflow.tracing.disable()  # the judge's own model calls would clutter the experiment
        try:
            results += await run_judge_checks(case.judge, turn, judge, case.expectation)
            if case.facts and turn.complete:
                # A missed phrase may just be worded differently: the judge rechecks it
                results = [await recheck_facts(case, turn, judge) if r.name == "facts" and not r.passed else r
                           for r in results]
        finally:
            mlflow.tracing.enable()
    log_scores(turn.trace_id, results, judge_name)
    return to_row(case, turn, results, error)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--model", help="provider/model from config.models, e.g. openai/gpt-6-luna")
    mode.add_argument("--rescore", metavar="RUN", help="score the traces of an earlier run again")
    parser.add_argument("--case", action="append", help="run only this case id (repeatable)")
    parser.add_argument("--judge", default=DEFAULT_JUDGE, help=f"provider/model (default {DEFAULT_JUDGE})")
    parser.add_argument("--no-judge", action="store_true", help="code checks only")
    parser.add_argument("--verification", choices=["simple", "deep"], default="simple",
                        help="how findings are verified during the run (default simple)")
    parser.add_argument("--agent", choices=["multi", "single"], default="multi",
                        help="agent design to evaluate (default multi)")
    parser.add_argument("--cases", type=Path, default=CASES_DIR, help="folder of case files")
    args = parser.parse_args()
    configure_logging()  # each case's hand-offs and tool calls show as it runs

    config = load_app_config()
    if config.tracing.backend != "mlflow":
        raise SystemExit("Evaluation scores traces: set tracing.backend to mlflow in config.yaml")
    uri = settings.mlflow_tracking_uri or config.tracing.tracking_uri
    require_mlflow(uri)
    experiment_id = connect(uri, config.tracing.experiment)

    judge_name = None if args.no_judge else args.judge
    judge = None
    if judge_name:
        provider, name = judge_name.split("/", 1)
        judge = LlmJudge(create_chat_model(provider, name, settings))

    if args.rescore:
        run_name = f"{args.rescore}-rescored"
        model, rows = asyncio.run(rescore(args.rescore, judge, judge_name, experiment_id, args.cases))
    else:
        if args.model not in config.models.all():
            raise SystemExit(f"Unknown model. Choose from: {', '.join(config.models.all())}")
        model = args.model
        run_name = f"{datetime.now():%Y-%m-%d-%H%M}-{model.replace('/', '-')}-{args.verification}-{args.agent}"
        rows = asyncio.run(run(load_cases(args.cases, args.case), model, judge, judge_name, run_name, experiment_id,
                               args.verification, args.agent))

    header = {"Model": model, "Verification": args.verification if not args.rescore else "as run", "Agents": args.agent if not args.rescore else "as run",
              "Judge": judge_name or "none (code checks only)",
              "Run": run_name, "MLflow filter": f"tags.`{TAG_RUN}` = '{args.rescore or run_name}'"}
    summary = write_results(run_name, header, rows)
    print(summary.read_text())


if __name__ == "__main__":
    main()
