"""Measures the two verifiers on planted errors: how many wrong claims they catch, and how
many correct claims they wrongly reject.

  uv run python -m eval.verifier_eval --model openai/gpt-6-luna

The cases (eval/verifier/cases.yaml) are single claims written against real tool results
(eval/verifier/records.json). Some are correct, some carry one planted error, and each says
the verdict a good verifier should give. The simple verifier (citations only) and the deep
verifier (a model reads the claim next to its records) both run on every case, so the report
shows what the deep check adds. Needs the model's API key, not the database.
"""

import argparse
import asyncio
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import yaml
from pydantic import BaseModel, model_validator

from eval.report import RESULTS_DIR
from src.agents.verifier import VERDICTS, CitationVerifier, EvidenceVerifier, Verifier
from src.config import load_app_config, settings
from src.models import Citation, Finding
from src.utils.llm_provider.base import create_chat_model
from src.utils.logging_setup import configure_logging

FIXTURES = Path(__file__).parent / "verifier"
CITATION_LABELS = ("no citation", "source not retrieved")  # what the citation check says


class VerifierCase(BaseModel):
    id: str
    claim: str
    cites: list[str]  # record aliases from the cases file
    expect: str  # "supported", a key of VERDICTS, or a citation label

    @model_validator(mode="after")
    def known_expectation(self) -> "VerifierCase":
        if self.expect not in VERDICTS and self.expect not in CITATION_LABELS:
            raise ValueError(f"{self.id}: unknown expectation {self.expect!r}")
        return self

    @property
    def planted(self) -> bool:
        return self.expect != "supported"

    @property
    def label(self) -> str:
        """The category a verifier reports for this case: "supported" or a rejection label."""
        return VERDICTS.get(self.expect, self.expect)


@dataclass
class Outcome:
    case: VerifierCase
    got: str  # "supported", or the rejection's category
    record_ids: list[str]

    @property
    def rejected(self) -> bool:
        return self.got != "supported"


def load_fixtures(folder: Path = FIXTURES) -> tuple[list[tuple[VerifierCase, list[str]]], dict[str, str]]:
    """Cases with their cited record ids, and the records every verifier may check against."""
    data = yaml.safe_load((folder / "cases.yaml").read_text())
    evidence = json.loads((folder / "records.json").read_text())
    aliases = data["records"]
    cases = []
    for raw in data["cases"]:
        case = VerifierCase.model_validate(raw)
        unknown = [a for a in case.cites if a not in aliases]
        if unknown:
            raise ValueError(f"{case.id}: unknown record alias {unknown}")
        cases.append((case, [aliases[a] for a in case.cites]))
    ids = [case.id for case, _ in cases]
    if len(set(ids)) != len(ids):
        raise ValueError("case ids must be unique")
    # Every alias except the deliberately missing one must exist in the fixture
    absent = [rid for alias, rid in aliases.items() if alias != "missing" and rid not in evidence]
    if absent:
        raise ValueError(f"records.json lacks {absent}")
    return cases, evidence


async def run_verifier(verifier: Verifier, cases: list[tuple[VerifierCase, list[str]]],
                       evidence: dict[str, str]) -> tuple[list[Outcome], int]:
    findings = [
        Finding(claim=case.claim, citations=[Citation(source="eval", record_id=rid) for rid in record_ids])
        for case, record_ids in cases
    ]
    result = await verifier.verify(findings, evidence)
    rejected = {id(r.finding): r.category for r in result.rejected}  # the verifier returns our objects
    outcomes = [
        Outcome(case, rejected.get(id(finding), "supported"), record_ids)
        for (case, record_ids), finding in zip(cases, findings)
    ]
    return outcomes, len(result.unchecked)


def summarize(outcomes: list[Outcome]) -> dict:
    planted = [o for o in outcomes if o.case.planted]
    correct = [o for o in outcomes if not o.case.planted]
    caught = [o for o in planted if o.rejected]
    by_kind = defaultdict(lambda: [0, 0])  # expectation -> [caught, total]
    for o in planted:
        by_kind[o.case.expect][1] += 1
        by_kind[o.case.expect][0] += o.rejected
    return {
        "planted": len(planted), "caught": len(caught),
        "right_category": sum(o.got == o.case.label for o in caught),
        "correct": len(correct), "falsely_rejected": sum(o.rejected for o in correct),
        "by_kind": dict(by_kind),
        "misses": [o for o in planted if not o.rejected],
        "false_rejections": [o for o in correct if o.rejected],
        "wrong_category": [o for o in caught if o.got != o.case.label],
    }


def percent(part: int, whole: int) -> str:
    return f"{part}/{whole} ({100 * part / whole:.0f}%)" if whole else "n/a"


def report(run_name: str, model: str, results: dict[str, tuple[list[Outcome], int]]) -> str:
    stats = {name: summarize(outcomes) for name, (outcomes, _) in results.items()}
    first = next(iter(stats.values()))
    lines = [
        f"# Verifier evaluation: {run_name}", "",
        f"- **Deep verifier model:** {model}",
        f"- **Cases:** {first['planted']} with a planted error, {first['correct']} correct claims, each checked alone",
        "- Fixtures: eval/verifier/ (real tool results captured 2026-12-12). One run each: a model's verdicts can vary between runs.", "",
        "| Verifier | Planted errors caught | Right category when caught | Correct claims wrongly rejected | Not checked |",
        "|---|---|---|---|---|",
    ]
    for name, s in stats.items():
        lines.append(
            f"| {name} | {percent(s['caught'], s['planted'])} | {percent(s['right_category'], s['caught'])} "
            f"| {percent(s['falsely_rejected'], s['correct'])} | {results[name][1]} |"
        )
    lines += ["", "## Caught, by kind of error", "", "| Planted error | " + " | ".join(stats) + " |",
              "|---|" + "---|" * len(stats)]
    kinds = list(first["by_kind"])
    for kind in kinds:
        cells = [percent(*stats[name]["by_kind"][kind]) for name in stats]
        lines.append(f"| {VERDICTS.get(kind, kind)} | " + " | ".join(cells) + " |")
    for name, s in stats.items():
        for title, key in (("Missed planted errors", "misses"), ("Correct claims wrongly rejected", "false_rejections"),
                           ("Caught under another category", "wrong_category")):
            if s[key]:
                lines += ["", f"## {name}: {title.lower()}", ""]
                for o in s[key]:
                    lines.append(f"- **{o.case.id}** (expected {o.case.label}, got {o.got}): {o.case.claim}")
    return "\n".join(lines) + "\n"


def write_results(run_name: str, text: str, results: dict[str, tuple[list[Outcome], int]]) -> Path:
    RESULTS_DIR.mkdir(exist_ok=True)
    summary = RESULTS_DIR / f"{run_name}.md"
    summary.write_text(text)
    with (RESULTS_DIR / f"{run_name}.jsonl").open("w") as file:
        for name, (outcomes, _) in results.items():
            for o in outcomes:
                file.write(json.dumps({"verifier": name, "case": o.case.id, "expected": o.case.label, "got": o.got}) + "\n")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    config = load_app_config()
    parser.add_argument("--model", default=config.models.default, help="provider/model for the deep verifier")
    args = parser.parse_args()
    if args.model not in config.models.all():
        raise SystemExit(f"Unknown model. Choose from: {', '.join(config.models.all())}")
    configure_logging()
    provider, name = args.model.split("/", 1)
    cases, evidence = load_fixtures()
    verifiers = {
        "simple (citations only)": CitationVerifier(),
        "deep (model reads the records)": EvidenceVerifier(create_chat_model(provider, name, settings)),
    }

    async def run_all() -> dict[str, tuple[list[Outcome], int]]:
        return {label: await run_verifier(v, cases, evidence) for label, v in verifiers.items()}

    results = asyncio.run(run_all())
    run_name = f"verifier-{datetime.now():%Y-%m-%d-%H%M}-{args.model.replace('/', '-')}"
    text = report(run_name, args.model, results)
    print(write_results(run_name, text, results).read_text())


if __name__ == "__main__":
    main()
