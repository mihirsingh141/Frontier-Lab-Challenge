from src.agents.verifier import CitationVerifier
from src.models import Citation, Finding

EVIDENCE = {"usaspending:award:X": '{"record_id": "usaspending:award:X", "total_obligation": 9969539.16}'}


def finding(claim, *records):
    return Finding(claim=claim, citations=[Citation(source="test", record_id=r) for r in records])


def test_a_finding_citing_a_returned_record_passes_whatever_its_numbers():
    # Numbers and wording are not checked yet: that is for the verifier agent
    passed, rejected = CitationVerifier().verify([finding("Obligated $12 million", "usaspending:award:X")], EVIDENCE)
    assert passed and not rejected


def test_unknown_or_missing_citations_are_rejected():
    findings = [
        finding("made up source", "usaspending:award:Y"),
        finding("half made up", "usaspending:award:X", "sql:never-run"),
        finding("no source at all"),
    ]
    passed, rejected = CitationVerifier().verify(findings, EVIDENCE)
    assert passed == []
    assert [r.reason for r in rejected] == [
        "cited records never retrieved: usaspending:award:Y",
        "cited records never retrieved: sql:never-run",
        "no citation",
    ]
