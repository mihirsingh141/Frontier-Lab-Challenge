from abc import ABC, abstractmethod

from src.models import Finding, Rejection


class Verifier(ABC):
    @abstractmethod
    def verify(
        self, findings: list[Finding], evidence: dict[str, str]
    ) -> tuple[list[Finding], list[Rejection]]:
        """Split findings into (verified, rejected)."""


class CitationVerifier(Verifier):
    """Code check only: every cited record must have been fetched in this run.

    It does NOT yet check that the record supports the claim's wording or numbers.
    """

    def verify(
        self, findings: list[Finding], evidence: dict[str, str]
    ) -> tuple[list[Finding], list[Rejection]]:
        verified, rejected = [], []
        for finding in findings:
            unknown = [c.record_id for c in finding.citations if c.record_id not in evidence]
            if unknown:
                reason = f"cited records never retrieved: {', '.join(unknown)}"
                rejected.append(Rejection(finding=finding, reason=reason))
            else:
                verified.append(finding)
        return verified, rejected
