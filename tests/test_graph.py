import asyncio

import pytest

from src.agents.graph import build_report, build_review_graph
from src.agents.orchestrator import Orchestrator
from src.agents.verifier import CitationVerifier, CompositeVerifier, FigureVerifier
from src.models import Citation, Finding, InvestigationResult, Source
from src.review_service import ReviewService
from src.utils.checkpointer.memory_checkpointer import build_memory_saver


def finding(claim: str, record_id: str) -> Finding:
    return Finding(claim=claim, citations=[Citation(source="test", record_id=record_id)])


class FakeOrchestrator(Orchestrator):
    def __init__(self) -> None:
        self.calls = []

    async def investigate(self, question, rejected):
        self.calls.append(rejected)
        return InvestigationResult(
            findings=[finding("supported", "r1"), finding("made up", "missing")],
            evidence={"r1": "record text"},
        )


def test_unsupported_claim_is_dropped_after_one_retry():
    orchestrator = FakeOrchestrator()
    service = ReviewService(build_review_graph(orchestrator, CitationVerifier(), build_memory_saver()))

    result = asyncio.run(service.review("question", "c1"))

    assert len(orchestrator.calls) == 2  # one retry, then stop
    assert orchestrator.calls[1][0].finding.claim == "made up"
    assert [f.claim for f in result.findings] == ["supported"]  # no duplicate on retry
    assert "made up" not in result.answer
    assert len(result.rejected) == 1


class RecordingOrchestrator(Orchestrator):
    """Retrieves r1 on its first call only, and records what it was sent."""

    def __init__(self) -> None:
        self.seen = []  # (question, rejected claims) per call

    async def investigate(self, question, rejected):
        self.seen.append((question, [r.finding.claim for r in rejected]))
        evidence = {"r1": "record text"} if len(self.seen) == 1 else {}
        claims = [finding(f"claim {len(self.seen)}", "r1"), finding("bad", "missing")]
        return InvestigationResult(findings=claims, evidence=evidence)


def chat():
    orchestrator = RecordingOrchestrator()
    graph = build_review_graph(orchestrator, CitationVerifier(), build_memory_saver())
    service = ReviewService(graph)
    return orchestrator, lambda q, c="c1": asyncio.run(service.review(q, c))


def test_agent_hears_about_rejections_including_the_last_ones():
    orchestrator, ask = chat()
    ask("first")
    ask("second")

    assert orchestrator.seen[0] == ("first", [])
    assert orchestrator.seen[1] == (None, ["bad"])  # retry
    assert orchestrator.seen[2] == ("second", ["bad"])  # the retry's rejection, next turn


def test_follow_up_can_cite_earlier_evidence():
    _, ask = chat()
    ask("first")
    second = ask("second")

    # r1 was fetched in turn one; turn one's claims are not repeated
    assert [f.claim for f in second.findings] == ["claim 3", "claim 4"]


def test_conversations_are_isolated():
    orchestrator, ask = chat()
    ask("first", "alice")
    other = ask("second", "bob")

    assert orchestrator.seen[2] == ("second", [])
    assert other.findings == []  # bob cannot cite alice's evidence


def test_report_shows_reply_then_verified_claims():
    claim = Finding(claim="Obligated 5", citations=[Citation(source="s", record_id="r1")])
    sources = [Source(number=1, record_id="r1", kind="other", label="r1")]
    assert build_report("Here is what I found.", [claim], sources) == "Here is what I found.\n\n- Obligated 5 [1]"
    assert build_report("Hello! Which contract?", [], []) == "Hello! Which contract?"
    assert build_report("", [], []) == "No supported findings."


def test_reply_with_unsupported_figures_is_dropped_but_claims_stay():
    record = '{"record_id": "r1", "amount": 5}'
    claim = Finding(claim="Obligated 5", citations=[Citation(source="s", record_id="r1")])
    verifier = CompositeVerifier([CitationVerifier(), FigureVerifier()])
    assert verifier.verify_reply("I found 5 things", [claim], {"r1": record}) == "I found 5 things"
    assert verifier.verify_reply("Obligation was 99", [claim], {"r1": record}) == ""
    assert verifier.verify_reply("Hi, 3 questions?", [], {}) == ""  # no evidence, no figures
    assert verifier.verify_reply("Hi! How can I help?", [], {}) == "Hi! How can I help?"


def test_a_retry_keeps_the_first_reply():
    class Replies(FakeOrchestrator):
        async def investigate(self, question, rejected):
            result = await super().investigate(question, rejected)
            result.reply = "Corrected claims:" if rejected else "Here is the ranking."
            return result

    service = ReviewService(build_review_graph(Replies(), CitationVerifier(), build_memory_saver()))
    answer = asyncio.run(service.review("question", "c1")).answer
    assert answer.startswith("Here is the ranking.") and "Corrected" not in answer


def test_a_claim_without_citations_is_rejected_not_an_error():
    finding_without_source = Finding(claim="no documents were found")
    verified, rejected = CitationVerifier().verify([finding_without_source], {})
    assert verified == [] and rejected[0].reason == "no citation"


def test_a_stopped_turn_is_saved_and_the_agent_is_told_next_turn():
    from src.utils.checkpointer.conversation_store import MemoryConversationStore

    class Slow(FakeOrchestrator):
        async def investigate(self, question, rejected):
            self.calls.append(question)
            if question == "slow":
                await asyncio.sleep(10)
            return InvestigationResult(findings=[], evidence={})

    async def scenario():
        orchestrator, store = Slow(), MemoryConversationStore()
        graph = build_review_graph(orchestrator, CitationVerifier(), build_memory_saver())
        service = ReviewService(graph, store)
        await service.review("first", "c1")
        run = asyncio.create_task(service.review("slow", "c1"))
        await asyncio.sleep(0.1)
        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run
        await service.review("instead, this", "c1")
        return orchestrator.calls, await store.turns("c1")

    calls, turns = asyncio.run(scenario())
    assert "stopped your answer to 'slow'" in calls[2] and calls[2].endswith("instead, this")
    assert [t.answer for t in turns][1] == "Stopped before the answer was finished."
    assert len(turns) == 3
