import asyncio

import pytest

from src.agents.graph import build_report, build_review_graph
from src.agents.orchestrator import Orchestrator, verifier_feedback
from src.agents.verifier import CitationVerifier
from src.models import REPLY_REJECTED, Citation, Finding, InvestigationResult, Rejection, Source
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
    # Deep check could not run on a finding: it is shown, with a note saying so
    assert build_report("", [claim], sources, unchecked=1).endswith("they passed the citation check only._")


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
    result = asyncio.run(CitationVerifier().verify([finding_without_source], {}))
    assert result.verified == [] and result.rejected[0].reason == "no citation"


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
    assert "Your answer to 'slow' was stopped" in calls[2] and calls[2].endswith("instead, this")
    assert [t.answer for t in turns][1] == "Stopped before the answer was finished."
    assert len(turns) == 3


class StrictReplies(CitationVerifier):
    """Citation check, plus a reply check that rejects any reply naming a dollar figure."""

    def __init__(self):
        self.replies = []

    async def check_reply(self, reply, question, verified):
        self.replies.append((reply, [f.claim for f in verified]))
        if "$" not in reply:
            return None
        return Rejection(finding=Finding(claim=reply), reason=f"{REPLY_REJECTED}: $4 million", category=REPLY_REJECTED)


class ReplyWriter(Orchestrator):
    """Every claim checks out; the reply comes from a list, one per attempt."""

    def __init__(self, replies):
        self.replies, self.calls = replies, []

    async def investigate(self, question, rejected):
        self.calls.append(rejected)
        reply = self.replies[len(self.calls) - 1]
        return InvestigationResult(reply=reply, findings=[finding("supported", "r1")], evidence={"r1": "text"})


def review(orchestrator, verifier):
    return asyncio.run(ReviewService(build_review_graph(orchestrator, verifier, build_memory_saver())).review("q", "c1"))


def test_a_rejected_reply_is_sent_back_and_its_rewrite_is_shown():
    orchestrator, verifier = ReplyWriter(["The award grew by $4 million.", "Here is what I found."]), StrictReplies()
    result = review(orchestrator, verifier)
    # The agent is told why, as a retry, though every claim passed
    [told] = orchestrator.calls[1]
    assert told.category == REPLY_REJECTED and told.finding.claim == "The award grew by $4 million."
    assert [r for r, _ in verifier.replies] == ["The award grew by $4 million.", "Here is what I found."]
    assert result.answer.startswith("Here is what I found.") and "removed" not in result.answer
    assert result.rejected == []  # the reply is not counted as a rejected claim


def test_a_reply_still_wrong_after_the_retry_is_removed():
    orchestrator = ReplyWriter(["Grew by $4 million.", "Still $4 million."])
    result = review(orchestrator, StrictReplies())
    assert len(orchestrator.calls) == 2  # one retry only
    assert "$4 million" not in result.answer
    assert result.answer.startswith("- supported [1]") and "summary text was removed" in result.answer


def test_a_reply_that_passes_is_checked_once_and_shown():
    orchestrator, verifier = FakeOrchestrator(), StrictReplies()
    result = review(orchestrator, verifier)
    assert len(orchestrator.calls) == 2  # the retry is for the unsupported claim
    assert len(verifier.replies) == 1  # a reply that passed is not checked again


def test_the_feedback_asks_for_a_new_reply_only_when_the_reply_was_rejected():
    claim = Rejection(finding=Finding(claim="made up"), reason="no citation", category="no citation")
    reply = Rejection(finding=Finding(claim="Grew $4M."), reason="reply adds facts: x", category=REPLY_REJECTED)
    assert "with an empty reply" in verifier_feedback([claim], retrying=True)
    both = verifier_feedback([claim, reply], retrying=True)
    assert "- made up (no citation)" in both and "Your reply was rejected" in both
    assert "Rewrite the reply" in both and "empty reply" not in both
