"""orchestrator -> verifier -> (retry once) -> report

The graph, not the model, guarantees that verification runs. One graph run is one
chat turn. The chat history lives inside the orchestrator agent; this graph's state
only holds what verification needs.
"""

import logging
from typing import TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from src.agents.orchestrator import Orchestrator
from src.agents.sources import number_sources
from src.agents.verifier import Verifier
from src.models import Finding, Rejection, Source

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 2  # first try plus one retry


class ReviewState(TypedDict):
    # Kept across turns
    evidence: dict[str, str]  # so follow-ups can cite records fetched earlier
    unreported: list[Rejection]  # final rejections the agent has not been told about yet
    stopped: str  # a question stopped before its answer; told to the agent next turn
    # Reset every turn
    question: str
    reply: str  # the agent's latest chat text, not yet checked
    findings: list[Finding]  # latest, not yet verified
    verified: list[Finding]  # accumulates across attempts
    rejected: list[Rejection]  # from the latest attempt
    attempts: int
    unchecked: list[Finding]  # shown, but the deep check could not run on them
    reply_issue: Rejection | None  # the deep check found facts in the reply the findings lack
    answer: str
    sources: list[Source]  # what the answer's [n] markers point to


def stopped_note(question: str) -> str:
    return (
        "[Note from the app, not the user] Your answer to "
        f"{question!r} was stopped before it finished (by the user or the token limit); "
        "nothing from it was shown to them."
    )


def rejections(state: ReviewState) -> list[Rejection]:
    # What the agent is told: rejected claims, plus the reply if it was rejected. The reply
    # stays out of "rejected", which the user sees as a count of claims left out.
    reply = [state["reply_issue"]] if state.get("reply_issue") else []
    return state["rejected"] + reply


def new_turn(question: str) -> dict:
    # evidence, unreported and stopped are left out on purpose: the checkpointer keeps them
    return {
        "question": question, "reply": "", "findings": [], "verified": [],
        "rejected": [], "attempts": 0, "unchecked": [], "reply_issue": None,
        "answer": "", "sources": [],
    }


def build_report(
    reply: str, verified: list[Finding], sources: list[Source], unchecked: int = 0, reply_removed: bool = False
) -> str:
    # Plain code: the checked reply, then verified claims only, each marked with the
    # numbers of its sources (the full source list is returned alongside)
    numbers = {s.record_id: s.number for s in sources}

    def marks(finding: Finding) -> str:
        cited = sorted({numbers[c.record_id] for c in finding.citations})
        return ", ".join(str(n) for n in cited)

    bullets = "\n".join(f"- {f.claim} [{marks(f)}]" for f in verified)
    notes = []
    if reply_removed:
        notes.append("_The summary text was removed: it stated facts the verified findings do not contain._")
    if unchecked:
        notes.append(f"_The deep check could not run on {unchecked} finding(s); they passed the citation check only._")
    shown = "" if reply_removed else reply.strip()
    parts = [part for part in (shown, bullets, "\n\n".join(notes)) if part]
    return "\n\n".join(parts) or "No supported findings."


def build_review_graph(
    orchestrator: Orchestrator, verifier: Verifier, checkpointer: BaseCheckpointSaver
) -> CompiledStateGraph:
    async def orchestrate(state: ReviewState) -> dict:
        if state["attempts"] == 0:
            question = state["question"]
            if state.get("stopped"):  # so "never mind, instead..." makes sense to the agent
                question = f"{stopped_note(state['stopped'])}\n\n{question}"
            result = await orchestrator.investigate(question, state.get("unreported", []))
        else:
            # Retry: the question is already in the agent's history
            result = await orchestrator.investigate(None, rejections(state))
        # A retry for claims only keeps the first reply (its text would be about the
        # correction, which the user never saw). A rejected reply is replaced by the rewrite.
        keep_reply = state["attempts"] and state["reply_issue"] is None
        return {
            "reply": state["reply"] if keep_reply else result.reply,
            "findings": result.findings,
            "evidence": {**state.get("evidence", {}), **result.evidence},
            "attempts": state["attempts"] + 1,
            "stopped": "",  # told now
        }

    async def verify(state: ReviewState) -> dict:
        result = await verifier.verify(state["findings"], state["evidence"])
        new = [f for f in result.verified if f not in state["verified"]]
        verified = state["verified"] + new
        reply_issue = state["reply_issue"]
        # The reply is checked against every claim verified so far. A reply that passed stays
        # passed when more claims are verified, so only a new reply is checked again.
        # Simple mode never rejects it, and makes no model call.
        if state["attempts"] == 1 or reply_issue is not None:
            reply_issue = await verifier.check_reply(state["reply"], state["question"], verified)
        return {
            "verified": verified, "rejected": result.rejected, "reply_issue": reply_issue,
            "unchecked": state["unchecked"] + [f for f in result.unchecked if f not in state["unchecked"]],
        }

    def report(state: ReviewState) -> dict:
        sources = number_sources(state["verified"], state["evidence"])
        if state["reply_issue"] is not None:
            # Still wrong after the retry: the reply is not shown. The reason is model-written,
            # so it goes to the logs, not the user
            logger.info("Reply removed: %s", state["reply_issue"].reason)
        return {
            "answer": build_report(
                state["reply"], state["verified"], sources, len(state["unchecked"]),
                reply_removed=state["reply_issue"] is not None,
            ),
            "sources": sources,
            "unreported": rejections(state),
        }

    def after_verify(state: ReviewState) -> str:
        retry = (state["rejected"] or state["reply_issue"]) and state["attempts"] < MAX_ATTEMPTS
        return "orchestrator" if retry else "report"

    graph = StateGraph(ReviewState)
    graph.add_node("orchestrator", orchestrate)
    graph.add_node("verifier", verify)
    graph.add_node("report", report)
    graph.add_edge(START, "orchestrator")
    graph.add_edge("orchestrator", "verifier")
    graph.add_conditional_edges("verifier", after_verify, ["orchestrator", "report"])
    graph.add_edge("report", END)
    # The orchestrator agent's own state is saved through this checkpointer too
    return graph.compile(checkpointer=checkpointer)
