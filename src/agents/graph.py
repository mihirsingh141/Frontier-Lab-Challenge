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
from src.agents.verifier import Verifier
from src.models import Finding, Rejection

MAX_ATTEMPTS = 2  # first try plus one retry


class ReviewState(TypedDict):
    # Kept across turns
    evidence: dict[str, str]  # so follow-ups can cite records fetched earlier
    unreported: list[Rejection]  # final rejections the agent has not been told about yet
    # Reset every turn
    question: str
    findings: list[Finding]  # latest, not yet verified
    verified: list[Finding]  # accumulates across attempts
    rejected: list[Rejection]  # from the latest attempt
    attempts: int
    answer: str


def new_turn(question: str) -> dict:
    # evidence and unreported are left out on purpose: the checkpointer keeps them
    return {
        "question": question, "findings": [], "verified": [],
        "rejected": [], "attempts": 0, "answer": "",
    }


def build_report(verified: list[Finding]) -> str:
    # Plain code on verified claims only, so unchecked prose cannot reach the user
    if not verified:
        return "No supported findings."
    return "\n".join(
        f"- {f.claim} [{', '.join(c.record_id for c in f.citations)}]" for f in verified
    )


def build_review_graph(
    orchestrator: Orchestrator, verifier: Verifier, checkpointer: BaseCheckpointSaver
) -> CompiledStateGraph:
    async def orchestrate(state: ReviewState) -> dict:
        if state["attempts"] == 0:
            result = await orchestrator.investigate(state["question"], state.get("unreported", []))
        else:
            # Retry: the question is already in the agent's history
            result = await orchestrator.investigate(None, state["rejected"])
        return {
            "findings": result.findings,
            "evidence": {**state.get("evidence", {}), **result.evidence},
            "attempts": state["attempts"] + 1,
        }

    def verify(state: ReviewState) -> dict:
        passed, failed = verifier.verify(state["findings"], state["evidence"])
        new = [f for f in passed if f not in state["verified"]]
        return {"verified": state["verified"] + new, "rejected": failed}

    def report(state: ReviewState) -> dict:
        return {"answer": build_report(state["verified"]), "unreported": state["rejected"]}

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
