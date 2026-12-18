import asyncio

from src.agents.verifier import (
    RECORD_CHARS, CitationVerifier, EvidenceVerifier, ReplyVerdict, Verdict, material, reply_material,
)
from src.models import REPLY_REJECTED, Citation, Finding

EVIDENCE = {"usaspending:award:X": '{"record_id": "usaspending:award:X", "total_obligation": 9969539.16}'}


def finding(claim, *records):
    return Finding(claim=claim, citations=[Citation(source="test", record_id=r) for r in records])


def verify(verifier, findings, evidence=EVIDENCE):
    return asyncio.run(verifier.verify(findings, evidence))


def test_a_finding_citing_a_returned_record_passes_the_simple_check_whatever_its_numbers():
    # Numbers and wording are not checked here: that is the deep check
    result = verify(CitationVerifier(), [finding("Obligated $12 million", "usaspending:award:X")])
    assert result.verified and not result.rejected


def test_unknown_or_missing_citations_are_rejected():
    findings = [
        finding("made up source", "usaspending:award:Y"),
        finding("half made up", "usaspending:award:X", "sql:never-run"),
        finding("no source at all"),
    ]
    result = verify(CitationVerifier(), findings)
    assert result.verified == []
    assert [r.reason for r in result.rejected] == [
        "cited records never retrieved: usaspending:award:Y",
        "cited records never retrieved: sql:never-run",
        "no citation",
    ]
    assert [r.category for r in result.rejected] == ["source not retrieved", "source not retrieved", "no citation"]


class FakeModel:
    """Stands in for a chat model: answers from the claim text, and records what it was sent."""

    def __init__(self, fail_on=None):
        self.sent, self.fail_on = [], fail_on

    def with_structured_output(self, schema):
        assert schema in (Verdict, ReplyVerdict)
        return self if schema is Verdict else ReplyJudge(self)

    async def ainvoke(self, messages):
        text = messages[1].content
        self.sent.append(text)
        if self.fail_on and self.fail_on in text:
            raise TimeoutError
        if "$12 million" in text:
            return Verdict(verdict="wrong_figure", reason="The record says $9,969,539.16.")
        return Verdict(verdict="supported", reason="Matches the record.")


def test_the_deep_check_rejects_a_wrong_figure_with_its_category_and_reason():
    model = FakeModel()
    findings = [
        finding("Obligated $9.97 million", "usaspending:award:X"),
        finding("Obligated $12 million", "usaspending:award:X"),
        finding("made up source", "usaspending:award:Y"),
    ]
    result = verify(EvidenceVerifier(model), findings)
    assert [f.claim for f in result.verified] == ["Obligated $9.97 million"]
    assert [(r.finding.claim, r.category) for r in result.rejected] == [
        ("made up source", "source not retrieved"),  # the citation check runs first...
        ("Obligated $12 million", "wrong number or date"),
    ]
    assert result.rejected[1].reason == "wrong number or date: The record says $9,969,539.16."
    assert len(model.sent) == 2  # ...so the model never sees a claim whose records are unknown


def test_a_failed_deep_check_keeps_the_finding_and_marks_it_unchecked():
    result = verify(EvidenceVerifier(FakeModel(fail_on="9.97")), [finding("Obligated $9.97 million", "usaspending:award:X")])
    assert result.verified == result.unchecked and len(result.verified) == 1 and not result.rejected


def test_the_model_sees_only_the_claims_own_records_marked_as_data_and_long_ones_cut():
    evidence = {**EVIDENCE, "doc:1": "y" * (RECORD_CHARS + 10), "doc:2": "other"}
    text = material(finding("Scope is a fence", "doc:1", "doc:1"), evidence)
    assert text.startswith("Claim: Scope is a fence") and "<records>" in text
    assert text.count('<record id="doc:1">') == 1 and "doc:2" not in text
    assert text.rstrip().endswith("[cut]\n</record>\n</records>".rstrip())


class ReplyJudge:
    """The reply check's side of FakeModel: flags a reply that mentions fraud."""

    def __init__(self, model):
        self.model = model

    async def ainvoke(self, messages):
        text = messages[1].content
        self.model.sent.append(text)
        if self.model.fail_on and self.model.fail_on in text:
            raise TimeoutError
        reply = text.split("Reply: ", 1)[1]
        if "fraud" in reply:
            return ReplyVerdict(derived=False, reason="The findings say nothing about fraud.")
        return ReplyVerdict(derived=True, reason="")


VERIFIED = [finding("Obligated $9.97 million", "usaspending:award:X")]


def check_reply(verifier, reply, question="How much was obligated?"):
    return asyncio.run(verifier.check_reply(reply, question, VERIFIED))


def test_the_deep_check_removes_a_reply_with_facts_the_findings_lack():
    verifier = EvidenceVerifier(FakeModel())
    assert check_reply(verifier, "About $10 million was obligated.") is None
    flagged = check_reply(verifier, "This looks like fraud.")
    assert flagged.category == REPLY_REJECTED and flagged.finding.claim == "This looks like fraud."
    assert flagged.reason == "reply adds facts: The findings say nothing about fraud."


def test_the_reply_check_sees_the_question_and_verified_claims_but_no_records():
    text = reply_material("Here it is.", "How much?", VERIFIED)
    assert "Question: How much?" in text and "- Obligated $9.97 million" in text
    assert "<records>" not in text and text.endswith("Reply: Here it is.")


def test_an_empty_reply_needs_no_model_call_and_a_failed_check_keeps_the_reply():
    model = FakeModel(fail_on="Reply: Hi")
    verifier = EvidenceVerifier(model)
    assert check_reply(verifier, "  ") is None and model.sent == []
    assert check_reply(verifier, "Hi") is None and len(model.sent) == 1  # shown unchecked, like a finding


def test_the_simple_check_leaves_the_reply_unchecked():
    assert check_reply(CitationVerifier(), "This looks like fraud.") is None
