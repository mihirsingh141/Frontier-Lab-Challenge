import pytest

from src.agents.verifier import CitationVerifier, CompositeVerifier, FigureVerifier
from src.models import Citation, Finding

RECORD = '{"record_id": "usaspending:award:X", "total_obligation": 9969539.16, "offers": 3, "date_signed": "2024-01-15", "piid": "36C77624C0113", "growth": 0.213, "columns": ["obligation_at_24_months"]}'
EVIDENCE = {"usaspending:award:X": RECORD, "other": '{"n": 5}'}


def finding(claim, record="usaspending:award:X"):
    return Finding(claim=claim, citations=[Citation(source="usaspending", record_id=record)])


@pytest.mark.parametrize("claim", [
    "Obligated $9,969,539.16 in total",
    "About $10 million was obligated",
    "Received 3 offers on 2024-01-15",
    "Growth was 21.3%",
    "Contract 36C77624C0113 was awarded",   # digits inside an ID are not figures
    "No figures here at all",
    "Growth over 24 months was 21.3%",   # 24 appears in the column name obligation_at_24_months
])
def test_supported_claims_pass(claim):
    passed, rejected = FigureVerifier().verify([finding(claim)], EVIDENCE)
    assert passed and not rejected


@pytest.mark.parametrize("claim", [
    "Obligated $12 million",
    "Received 7 offers",
    "Grew 25.0% over peers",
    "Ranks in the 94th percentile",   # derived figure the model made up
])
def test_unsupported_numbers_are_rejected_with_advice(claim):
    passed, rejected = FigureVerifier().verify([finding(claim)], EVIDENCE)
    assert not passed and "Compute derived figures" in rejected[0].reason


def test_number_must_come_from_the_cited_record_not_just_any_record():
    passed, rejected = FigureVerifier().verify([finding("There were 5 mods")], EVIDENCE)
    assert rejected  # 5 exists only in "other", which is not cited


def test_composite_requires_every_check_and_reports_each_finding_once():
    verifier = CompositeVerifier([CitationVerifier(), FigureVerifier()])
    findings = [finding("Obligated $12 million"), finding("fine", record="never-fetched"), finding("3 offers")]
    passed, rejected = verifier.verify(findings, EVIDENCE)
    assert [f.claim for f in passed] == ["3 offers"] and len(rejected) == 2
