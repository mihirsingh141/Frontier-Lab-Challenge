"""Reads what the evaluation needs out of the MLflow trace of one review turn.

Shape of a turn's trace (LangChain autolog, checked on a real trace on 2026-12-10):
- The root span's outputs are the review graph's final state: answer, reply, verified and
  rejected findings, sources, and the evidence (record_id -> tool text) the verifier used.
- Every tool call is a TOOL span named after the tool. A hand-off is the `task` tool, with
  the analyst in `inputs.subagent_type`.
- Spans run by an analyst carry `metadata.lc_agent_name`; the orchestrator's do not. An
  analyst's tool spans also carry `metadata.lc_subagent_tool_call_id`, the `tool_call_id` of
  the hand-off they ran under, so tool calls group exactly by hand-off.
- Model calls are CHAT_MODEL spans with the model name and token usage.

Span parents are NOT used: with `run_tracer_inline` they follow execution order, not who
called whom (each step nests under the step before it). Only span type, name and
lc_agent_name are relied on, so a change in nesting does not break the reader.
"""

import json
from dataclasses import dataclass

from mlflow.entities import SpanType, Trace

from src.models import Finding, Rejection

ORCHESTRATOR = "orchestrator"
HANDOFF_TOOL = "task"


@dataclass(frozen=True)
class ToolCall:
    agent: str  # analyst name, or "orchestrator"
    handoff_id: str | None  # the hand-off this call ran under; None for the orchestrator
    name: str
    inputs: dict
    output: str  # the text the tool returned (MCP tools return JSON text)
    ok: bool
    seconds: float
    start: float  # seconds from the start of the turn
    end: float


@dataclass(frozen=True)
class Handoff:
    call_id: str
    analyst: str
    task: str  # the brief the orchestrator wrote
    result: str  # the analyst's JSON report, or the failure message
    ok: bool
    seconds: float
    start: float  # seconds from the start of the turn
    end: float


@dataclass(frozen=True)
class TurnTrace:
    trace_id: str
    conversation_id: str
    complete: bool  # False if the turn failed or was stopped: no final state to score
    question: str
    reply: str
    answer: str
    verified: list[Finding]
    rejected: list[Rejection]  # dropped after the last verifier pass
    attempts: int  # orchestrator passes: 2 means the verifier sent claims back once
    sources: list[dict]
    evidence: dict[str, str]
    handoffs: list[Handoff]
    tool_calls: list[ToolCall]  # data and skill tools; hand-offs are in handoffs
    models: list[str]
    model_calls: int
    tokens: dict  # input_tokens, output_tokens, total_tokens, cache_* when reported
    seconds: float

    @property
    def analysts(self) -> list[str]:
        """Analysts called, in order, each once."""
        return list(dict.fromkeys(h.analyst for h in self.handoffs))

    @property
    def cited_record_ids(self) -> set[str]:
        return {c.record_id for f in self.verified for c in f.citations}

    def calls(self, name: str) -> list[ToolCall]:
        return [call for call in self.tool_calls if call.name == name]

    def calls_in(self, handoff: Handoff) -> list[ToolCall]:
        """The tool calls the analyst made for this hand-off, in order."""
        return [call for call in self.tool_calls if call.handoff_id == handoff.call_id]


def read_turn(trace: Trace) -> TurnTrace:
    spans = sorted(trace.data.spans, key=lambda span: span.start_time_ns)
    root = next(span for span in spans if span.parent_id is None)
    state = root.outputs if isinstance(root.outputs, dict) else {}
    handoffs, tool_calls, models, model_calls = [], [], [], 0

    def at(ns: int) -> float:
        return (ns - root.start_time_ns) / 1e9

    for span in spans:
        if span.span_type == SpanType.CHAT_MODEL:
            model_calls += 1
            model = span.get_attribute("mlflow.llm.model")
            if model and model not in models:
                models.append(model)
        elif span.span_type == SpanType.TOOL:
            inputs = span.inputs if isinstance(span.inputs, dict) else {}
            output, failed = _tool_output(span.outputs)
            ok = span.status.status_code.name != "ERROR" and not failed
            if span.name == HANDOFF_TOOL:
                handoffs.append(Handoff(
                    call_id=span.get_attribute("tool_call_id") or "",
                    analyst=inputs.get("subagent_type", "unknown"),
                    task=inputs.get("description", ""),
                    result=output, ok=ok, seconds=_seconds(span),
                    start=at(span.start_time_ns), end=at(span.end_time_ns),
                ))
            else:
                metadata = span.get_attribute("metadata") or {}
                tool_calls.append(ToolCall(
                    agent=_agent(span), handoff_id=metadata.get("lc_subagent_tool_call_id"),
                    name=span.name, inputs=inputs,
                    output=output, ok=ok, seconds=_seconds(span),
                    start=at(span.start_time_ns), end=at(span.end_time_ns),
                ))

    return TurnTrace(
        trace_id=trace.info.trace_id,
        conversation_id=trace.info.request_metadata.get("mlflow.trace.session", ""),
        complete=trace.info.state.name == "OK" and "answer" in state,
        question=(root.inputs or {}).get("question", "") if isinstance(root.inputs, dict) else "",
        reply=state.get("reply", ""),
        answer=state.get("answer", ""),
        verified=[Finding.model_validate(f) for f in state.get("verified", [])],
        rejected=[Rejection.model_validate(r) for r in state.get("rejected", [])],
        attempts=state.get("attempts", 0),
        sources=state.get("sources", []),
        evidence=state.get("evidence", {}),
        handoffs=handoffs,
        tool_calls=tool_calls,
        models=models,
        model_calls=model_calls,
        tokens=dict(trace.info.token_usage or {}),
        seconds=(trace.info.execution_duration or 0) / 1000,
    )


def _agent(span) -> str:
    metadata = span.get_attribute("metadata") or {}
    return metadata.get("lc_agent_name") or ORCHESTRATOR


def _seconds(span) -> float:
    return (span.end_time_ns - span.start_time_ns) / 1e9


def _tool_output(output) -> tuple[str, bool]:
    """(text, failed). Tool outputs come in three shapes: MCP content parts, a ToolMessage,
    or a Deep Agents Command whose update carries the analyst's ToolMessage."""
    if output is None:
        return "", False
    if isinstance(output, str):
        return output, False
    if not isinstance(output, dict):
        return json.dumps(output, default=str), False
    if isinstance(output.get("update"), dict):  # hand-off result
        messages = output["update"].get("messages") or []
        parts = [_tool_output(message) for message in messages]
        return "\n".join(text for text, _ in parts), any(failed for _, failed in parts)
    failed = output.get("status") == "error"
    content = output.get("content")
    if isinstance(content, list):  # MCP content parts
        texts = [part.get("text", "") for part in content if isinstance(part, dict)]
        return "\n".join(texts), failed
    if isinstance(content, str):
        return content, failed
    return json.dumps(output, default=str), failed
