from abc import ABC, abstractmethod

from src.models import Finding, Rejection


class Verifier(ABC):
    @abstractmethod
    def verify(
        self, findings: list[Finding], evidence: dict[str, str]
    ) -> tuple[list[Finding], list[Rejection]]:
        """Split findings into (verified, rejected)."""


class CitationVerifier(Verifier):
    """Code check only: every finding cites at least one record, and every record it cites
    was really returned by a tool in this conversation (evidence holds only successful tool
    results that carry a record_id; errors are never recorded).

    It does NOT check that the record supports the claim: its wording, names or numbers.
    That is the job of the verifier agent still to come.
    """

    def verify(
        self, findings: list[Finding], evidence: dict[str, str]
    ) -> tuple[list[Finding], list[Rejection]]:
        verified, rejected = [], []
        for finding in findings:
            unknown = [c.record_id for c in finding.citations if c.record_id not in evidence]
            if not finding.citations:
                rejected.append(Rejection(finding=finding, reason="no citation"))
            elif unknown:
                reason = f"cited records never retrieved: {', '.join(unknown)}"
                rejected.append(Rejection(finding=finding, reason=reason))
            else:
                verified.append(finding)
        return verified, rejected
