import asyncio

from eval.verifier_eval import load_fixtures, report, run_verifier, summarize
from src.agents.verifier import CitationVerifier, Verifier, VerifyResult
from src.models import Rejection


def test_the_cases_load_and_every_cited_record_exists():
    cases, evidence = load_fixtures()
    assert len(cases) >= 30
    for case, record_ids in cases:
        for record_id in record_ids:
            assert record_id in evidence or case.cites == ["missing"]  # only the missing one is absent
    assert any(not case.planted for case, _ in cases) and any(case.planted for case, _ in cases)


def test_the_citation_check_catches_only_missing_citations_and_rejects_no_correct_claim():
    cases, evidence = load_fixtures()
    outcomes, unchecked = asyncio.run(run_verifier(CitationVerifier(), cases, evidence))
    stats = summarize(outcomes)
    # Deterministic: it sees whether a source exists, never whether it supports the claim
    assert [o.case.id for o in outcomes if o.rejected] == ["cite-none", "cite-missing"]
    assert stats["falsely_rejected"] == 0 and unchecked == 0
    assert stats["caught"] == 2 and stats["right_category"] == 2


def test_scoring_counts_misses_false_rejections_and_wrong_categories():
    cases, evidence = load_fixtures()

    class Scripted(Verifier):
        """Rejects a correct claim, catches one planted error under the wrong category, misses the rest."""

        async def verify(self, findings, evidence):
            result = VerifyResult([], [])
            for finding in findings:
                if finding.claim.startswith("Contract 36C26124C0093 was awarded to SENTINEL"):
                    result.rejected.append(Rejection(finding=finding, reason="x", category="not in the sources"))
                elif finding.claim == "The award received 5 offers.":
                    result.rejected.append(Rejection(finding=finding, reason="x", category="not in the sources"))
                else:
                    result.verified.append(finding)
            return result

    outcomes, _ = asyncio.run(run_verifier(Scripted(), cases, evidence))
    stats = summarize(outcomes)
    assert stats["falsely_rejected"] == 1 and stats["caught"] == 1
    assert [o.case.id for o in stats["wrong_category"]] == ["fig-offers"] and stats["right_category"] == 0
    assert "fig-offers" in report("run", "m", {"scripted": (outcomes, 0)})
