import re
from abc import ABC, abstractmethod

from src.models import Finding, Rejection


class Verifier(ABC):
    @abstractmethod
    def verify(
        self, findings: list[Finding], evidence: dict[str, str]
    ) -> tuple[list[Finding], list[Rejection]]:
        """Split findings into (verified, rejected)."""

    def verify_reply(self, reply: str, verified: list[Finding], evidence: dict[str, str]) -> str:
        """Return the reply if it is acceptable, else "". Default: accept."""
        return reply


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
            if not finding.citations:
                rejected.append(Rejection(finding=finding, reason="no citation"))
            elif unknown:
                reason = f"cited records never retrieved: {', '.join(unknown)}"
                rejected.append(Rejection(finding=finding, reason=reason))
            else:
                verified.append(finding)
        return verified, rejected


# A number in a claim: optional $, digits with commas/decimals, optional unit or ordinal
NUMBER_IN_CLAIM = re.compile(
    r"(?<![\w.])\$?(\d[\d,]*(?:\.\d+)?)"
    r"(?:\s?(%|percent|million|billion|thousand|[MBK]|st|nd|rd|th))?(?!\w)",
    re.IGNORECASE,
)
# A number in a stored record (JSON text). Digits inside IDs like 36C776... are skipped,
# but a number between underscores counts: the 24 in the column "obligation_at_24_months"
# is part of what the result says.
NUMBER_IN_RECORD = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?(?!\w)|(?<=_)\d+(?=_)")
SCALES = {"thousand": 1e3, "k": 1e3, "million": 1e6, "m": 1e6, "billion": 1e9, "b": 1e9}


class FigureVerifier(Verifier):
    """Every number in a claim must appear in the records the claim cites.

    It reads the stored tool results; it does not re-run anything (tool results are
    deterministic, so the stored copy is the truth). Rounding is allowed: "$10 million"
    matches 9,969,539.16 and "21.3%" matches 0.213. It cannot judge wording, and numbers
    spelled as words ("three") are not checked.
    """

    def verify(
        self, findings: list[Finding], evidence: dict[str, str]
    ) -> tuple[list[Finding], list[Rejection]]:
        verified, rejected = [], []
        for finding in findings:
            cited = " ".join(evidence.get(c.record_id, "") for c in finding.citations)
            available = [float(n) for n in NUMBER_IN_RECORD.findall(cited)]
            missing = [
                match.group(0).strip()
                for match in NUMBER_IN_CLAIM.finditer(finding.claim)
                if not self._found(match, available)
            ]
            if missing:
                reason = (
                    f"figures not found in the cited records: {', '.join(missing)}. "
                    "Compute derived figures (percentages, ranks, counts) in SQL so they "
                    "appear in a tool result, and cite that result."
                )
                rejected.append(Rejection(finding=finding, reason=reason))
            else:
                verified.append(finding)
        return verified, rejected

    def verify_reply(self, reply: str, verified: list[Finding], evidence: dict[str, str]) -> str:
        """The reply may state a figure only if a verified claim's records contain it."""
        cited = " ".join(evidence.get(c.record_id, "") for f in verified for c in f.citations)
        available = [float(n) for n in NUMBER_IN_RECORD.findall(cited)]
        if all(self._found(m, available) for m in NUMBER_IN_CLAIM.finditer(reply)):
            return reply
        return ""  # dropped, not retried: the verified claims still carry the facts

    @staticmethod
    def _found(match: re.Match, available: list[float]) -> bool:
        text, unit = match.group(1), (match.group(2) or "").lower()
        value = float(text.replace(",", ""))
        decimals = len(text.split(".")[1]) if "." in text else 0
        scale = SCALES.get(unit, 1.0)
        target, tolerance = value * scale, 0.5 * 10**-decimals * scale
        # "21.3%" may be stored as the ratio 0.213
        candidates = list(available)
        if unit in ("%", "percent"):
            candidates += [n * 100 for n in available]
        return any(abs(n - target) <= tolerance + 1e-9 for n in candidates)


class CompositeVerifier(Verifier):
    """Runs several checks in order; a finding must pass all of them."""

    def __init__(self, verifiers: list[Verifier]) -> None:
        self._verifiers = verifiers

    def verify(
        self, findings: list[Finding], evidence: dict[str, str]
    ) -> tuple[list[Finding], list[Rejection]]:
        passed, rejected = findings, []
        for verifier in self._verifiers:
            passed, failed = verifier.verify(passed, evidence)
            rejected += failed
        return passed, rejected

    def verify_reply(self, reply: str, verified: list[Finding], evidence: dict[str, str]) -> str:
        for verifier in self._verifiers:
            reply = verifier.verify_reply(reply, verified, evidence)
        return reply
