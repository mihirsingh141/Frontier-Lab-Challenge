"""orchestrator -> verifier -> (retry once) -> report

The graph, not the model, guarantees that verification runs. One graph run is one
chat turn. The chat history lives inside the orchestrator agent; this graph's state
only holds what verification needs.
"""

from typing import TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from src.agents.orchestrator import Orchestrator
from src.agents.sources import number_sources
from src.agents.verifier import Verifier
from src.models import Finding, Rejection, Source

MAX_ATTEMPTS = 2  # first try plus one retry


class ReviewState(TypedDict):
    # Kept across turns
    evidence: dict[str, str]  # so follow-ups can cite records fetched earlier
    unreported: list[Rejection]  # final rejections the agent has not been told about yet
    stopped: str  # a question stopped before its answer; told to the agent next turn
    tokens_used: int  # this conversation's total, for the conversation limit
    # Reset every turn
    question: str
    reply: str  # the agent's latest chat text, not yet checked
    findings: list[Finding]  # latest, not yet verified
    verified: list[Finding]  # accumulates across attempts
    rejected: list[Rejection]  # from the latest attempt
    attempts: int
    unchecked: list[Finding]  # shown, but the deep check could not run on them
    answer: str
    sources: list[Source]  # what the answer's [n] markers point to


def stopped_note(question: str) -> str:
    return (
        "[Note from the app, not the user] Your answer to "
        f"{question!r} was stopped before it finished (by the user or the token limit); "
        "nothing from it was shown to them."
    )


def new_turn(question: str) -> dict:
    # evidence, unreported, stopped and tokens_used are left out on purpose: the checkpointer keeps them
    return {
        "question": question, "reply": "", "findings": [], "verified": [],
        "rejected": [], "attempts": 0, "unchecked": [], "answer": "", "sources": [],
    }


def build_report(reply: str, verified: list[Finding], sources: list[Source], unchecked: int = 0) -> str:
    # Plain code: the checked reply, then verified claims only, each marked with the
    # numbers of its sources (the full source list is returned alongside)
    numbers = {s.record_id: s.number for s in sources}

    def marks(finding: Finding) -> str:
        cited = sorted({numbers[c.record_id] for c in finding.citations})
        return ", ".join(str(n) for n in cited)

    bullets = "\n".join(f"- {f.claim} [{marks(f)}]" for f in verified)
    note = (
        f"_The deep check could not run on {unchecked} finding(s); they passed the citation check only._"
        if unchecked else ""
    )
    parts = [part for part in (reply.strip(), bullets, note) if part]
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
            result = await orchestrator.investigate(None, state["rejected"])
        return {
            # A retry only fixes claims, so the first reply stays (its text would be about
            # the correction, which the user never saw)
            "reply": state["reply"] if state["attempts"] else result.reply,
            "findings": result.findings,
            "evidence": {**state.get("evidence", {}), **result.evidence},
            "attempts": state["attempts"] + 1,
            "stopped": "",  # told now
        }

    async def verify(state: ReviewState) -> dict:
        result = await verifier.verify(state["findings"], state["evidence"])
        new = [f for f in result.verified if f not in state["verified"]]
        return {
            "verified": state["verified"] + new, "rejected": result.rejected,
            "unchecked": state["unchecked"] + [f for f in result.unchecked if f not in state["unchecked"]],
        }

    def report(state: ReviewState) -> dict:
        sources = number_sources(state["verified"], state["evidence"])
        return {
            # The reply is shown as written: only findings are checked for now
            "answer": build_report(state["reply"], state["verified"], sources, len(state["unchecked"])),
            "sources": sources,
            "unreported": state["rejected"],
        }

    def after_verify(state: ReviewState) -> str:
        retry = state["rejected"] and state["attempts"] < MAX_ATTEMPTS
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
