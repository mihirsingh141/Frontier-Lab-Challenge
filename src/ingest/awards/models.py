from datetime import date
from typing import Literal

from pydantic import BaseModel

class AwardSolicitation(BaseModel):
    """An award and the solicitation (public bid request) it came from."""

    award_id: str
    solicitation_number: str
    awarded_on: date | None  # lets a source narrow its search to the year before the award


class AwardFailure(BaseModel):
    award_id: str
    stage: str | None
    error: str | None
    attempts: int


class AwardResult(BaseModel):
    """Outcome of fetching one award. Workers return this instead of raising."""

    award_id: str
    detail: dict | None = None
    transactions: list | None = None
    stage: str | None = None  # where it failed, if it did
    error: str | None = None
    worker: str
    duration_ms: int

    @property
    def ok(self) -> bool:
        return self.error is None


class AwardsReport(BaseModel):
    run_id: int
    dataset: str
    status: Literal["running", "succeeded", "failed"]
    awards_found: int = 0
    awards_loaded: int = 0
    awards_failed: int = 0
    error: str | None = None
    failures: list[AwardFailure] = []  # first few, for the summary
