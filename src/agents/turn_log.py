"""One terminal line per hand-off, tool call and verifier step, and a summary per turn.

Built from the same events as the progress steps and under the same rule: names, short
arguments, timings and counts only, never document or answer text. MLflow keeps the full trace.
"""

import logging
import time

from src.agents.token_budget import TokenMeter
from src.agents.progress import OUTPUT_TOOLS, ProgressStep, agent_label, describe_tool, shorten

logger = logging.getLogger("review")
ERROR_CHARS = 120  # our own tools' error messages, e.g. a SQL error, shortened


class TurnLog:
    def __init__(self, conversation_id: str, question: str, meter: TokenMeter) -> None:
        self._meter = meter  # counts the turn's tokens; the log only reports them
        self._tag = f"[{conversation_id[:8]}]"  # enough to match a line to its MLflow session
        self._started = time.monotonic()
        # run_id of each running tool -> (agent, what it was asked, start time)
        self._tools: dict[str, tuple[str, str, float]] = {}
        self._tool_calls = self._failed_tools = self._model_calls = 0
        logger.info("%s new turn: %s", self._tag, shorten(question, 100))

    def event(self, event: dict, step: ProgressStep | None) -> None:
        kind, name = event["event"], event.get("name", "")
        data = event.get("data", {})
        if step is not None and step.kind != "tool":
            # Hand-offs, analysts finishing and the verifier, worded as in the UI
            self._line(f"{step.agent}: {step.text}")
        elif kind == "on_tool_start" and name != "task" and name not in OUTPUT_TOOLS:
            agent = agent_label(event.get("metadata", {}).get("lc_agent_name"))
            self._tools[event["run_id"]] = (agent, describe_tool(name, data.get("input") or {}), time.monotonic())
        elif kind in ("on_tool_end", "on_tool_error") and event["run_id"] in self._tools:
            agent, asked, started = self._tools.pop(event["run_id"])
            error = tool_error(data) if kind == "on_tool_end" else str(data.get("error", "error"))
            self._tool_calls += 1
            outcome = "ok"
            if error:
                self._failed_tools += 1
                outcome = f"FAILED: {shorten(error, ERROR_CHARS)}"
            self._line(f"{agent}: {asked} ({time.monotonic() - started:.1f} s, {outcome})")
        elif kind == "on_chat_model_end":
            self._model_calls += 1

    def finished(self, state: dict) -> None:
        retries = max(state.get("attempts", 1) - 1, 0)  # attempts counts verifier rounds
        self._line(
            f"turn done: {len(state['verified'])} finding(s), {len(state['rejected'])} rejected, "
            f"{self._model_calls} model calls, {self._meter.used:,} tokens, "
            f"{self._tool_calls} tool calls ({self._failed_tools} failed)"
            + (f", {retries} verifier retries" if retries else "")
        )

    def limit_reached(self, error: BaseException) -> None:
        self._line(f"turn stopped at the token limit ({error})")

    def stopped(self) -> None:
        self._line("turn stopped by the user")

    def failed(self, error: BaseException) -> None:
        logger.error("%s %5.1fs turn failed: %s", self._tag, self._elapsed(), type(error).__name__)

    def _elapsed(self) -> float:
        return time.monotonic() - self._started

    def _line(self, text: str) -> None:
        logger.info("%s %5.1fs %s", self._tag, self._elapsed(), text)


def tool_error(data: dict) -> str | None:
    """MCP tool errors do not raise: they come back as a ToolMessage with status "error"."""
    output = data.get("output")
    if getattr(output, "status", None) == "error":
        content = output.content
        if isinstance(content, list):  # MCP content parts: [{"type": "text", "text": ...}]
            content = " ".join(part.get("text", "") for part in content if isinstance(part, dict))
        text = str(content)
        if text.startswith("Error executing tool "):  # "Error executing tool execute_sql: <message>"
            text = text.split(": ", 1)[-1]
        return text
    return None
