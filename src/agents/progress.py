"""Turn LangGraph's event stream into short progress steps the user can follow live:
the orchestrator handing work to an analyst, each tool an analyst calls, and the verifier.

Only names, short arguments and counts are shown, never model or document text: tool
results are untrusted, and a step list is for following progress, not for reading answers.
"""

import time
from collections import Counter
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel

BRIEF_CHARS = 160  # the orchestrator's instructions to an analyst, shortened
ARGUMENT_CHARS = 60
# The structured-output tools some models use to return their answer: not a step
OUTPUT_TOOLS = {"AnalystReport", "InvestigationOutput"}


class ProgressStep(BaseModel):
    kind: Literal["delegate", "tool", "done", "verify"]
    agent: str  # who acted: "Orchestrator", "Spending analyst", "Verifier"
    text: str
    at: float  # seconds since the turn started


def agent_label(name: str | None) -> str:
    # "spending-analyst" -> "Spending analyst"
    return name.replace("-", " ").capitalize() if name else "Agent"


def shorten(text: str, limit: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def describe_tool(name: str, args: dict) -> str:
    """One line on what a tool was asked, e.g. 'get_award 36C26124C0093'."""
    if name == "read_file":
        # Analysts only read skill files; name the skill, not the path
        return f"read skill {PurePosixPath(str(args.get('file_path', ''))).parent.name}"
    if name == "execute_sql":
        return "query the baseline database"
    if name == "read_document_pages":
        pages = f"p{args.get('first_page')}"
        if args.get("last_page") not in (None, args.get("first_page")):
            pages += f"–{args.get('last_page')}"
        return f"read {shorten(args.get('file_name', ''), ARGUMENT_CHARS)} {pages}"
    detail = (
        args.get("award_id") or args.get("section") or args.get("query")
        or args.get("solicitation_number") or ""
    )
    if name.startswith("search_") and detail:
        detail = f'"{detail}"'
    return f"{name} {shorten(detail, ARGUMENT_CHARS)}".strip()


class ProgressTracker:
    """Feed it every event of one turn; it returns a step for the events worth showing.
    deep: the turn uses deep verification, which takes seconds, so its start is shown too."""

    def __init__(self, deep: bool = False) -> None:
        self._started, self._deep = time.monotonic(), deep
        # run_id of each running hand-off -> (analyst, start time), to report its duration
        self._handoffs: dict[str, tuple[str, float]] = {}

    def step(self, event: dict) -> ProgressStep | None:
        kind, name = event["event"], event.get("name", "")
        data = event.get("data", {})
        now = time.monotonic() - self._started

        if kind == "on_tool_start" and name == "task":
            # The orchestrator delegating: Deep Agents' task tool names the analyst
            args = data.get("input") or {}
            analyst = agent_label(args.get("subagent_type"))
            self._handoffs[event["run_id"]] = (analyst, now)
            brief = shorten(args.get("description", ""), BRIEF_CHARS)
            return ProgressStep(kind="delegate", agent="Orchestrator", text=f"→ {analyst}: {brief}", at=now)

        if kind == "on_tool_end" and event["run_id"] in self._handoffs:
            analyst, started = self._handoffs.pop(event["run_id"])
            return ProgressStep(kind="done", agent=analyst, text=f"finished ({now - started:.1f} s)", at=now)

        if kind == "on_tool_start" and name not in OUTPUT_TOOLS:
            # Each sub-agent's runs carry its name in metadata (set by Deep Agents)
            agent = agent_label(event.get("metadata", {}).get("lc_agent_name"))
            return ProgressStep(kind="tool", agent=agent, text=describe_tool(name, data.get("input") or {}), at=now)

        is_verifier = name == "verifier" and event.get("metadata", {}).get("langgraph_node") == "verifier"
        if kind == "on_chain_start" and is_verifier and self._deep:
            findings = len((data.get("input") or {}).get("findings", []))
            return ProgressStep(kind="verify", agent="Verifier", text=f"deep check of {findings} claim(s)", at=now)

        if kind == "on_chain_end" and is_verifier:
            output = data.get("output") or {}
            rejected = output.get("rejected", [])
            text = f"{len(output.get('verified', []))} claim(s) passed"
            if rejected:
                # Fixed category labels only: the reasons quote untrusted records
                counts = Counter(r.category or "rejected" for r in rejected)
                text += f", {len(rejected)} rejected (" + ", ".join(f"{n} {c}" for c, n in counts.items()) + ")"
            if output.get("unchecked"):
                text += f", {len(output['unchecked'])} not deep-checked"
            if output.get("reply_issue"):
                text += ", reply rejected (facts not in the findings)"
            return ProgressStep(kind="verify", agent="Verifier", text=text, at=now)
        return None
