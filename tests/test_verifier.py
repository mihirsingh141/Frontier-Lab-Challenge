import asyncio

from src.agents.verifier import RECORD_CHARS, CitationVerifier, EvidenceVerifier, Verdict, material
from src.models import Citation, Finding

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
        assert schema is Verdict
        return self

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
