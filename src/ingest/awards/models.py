from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

NaicsCode = Annotated[str, Field(pattern=r"^\d{6}$")]


class AwardSolicitation(BaseModel):
    """An award and the solicitation (public bid request) it came from."""

    award_id: str
    solicitation_number: str
    awarded_on: date | None  # lets a source narrow its search to the year before the award


class IngestScope(BaseModel):
    """What to pull. Validated tightly because it drives thousands of API calls."""

    model_config = ConfigDict(extra="forbid")

    # Name of the comparison set; a newer successful run of the same name replaces it
    dataset: str = Field(default="va", pattern=r"^[a-z][a-z0-9_]{1,40}$")
    agency: str = Field(default="Department of Veterans Affairs", min_length=3, max_length=100)
    # Industry codes to narrow to; None means every industry
    naics_codes: list[NaicsCode] | None = Field(default=None, min_length=1, max_length=10)
    # Contract types only: A BPA call, B purchase order, C delivery order, D definitive
    award_type_codes: list[Literal["A", "B", "C", "D"]] = Field(default=["D"], min_length=1)
    # Awards first signed in this range
    start_date: date = date(2021, 10, 1)
    end_date: date = date(2024, 9, 30)

    @model_validator(mode="before")
    @classmethod
    def drop_removed_fields(cls, data: object) -> object:
        # Runs stored before the cap was removed still carry it, and must stay readable
        if isinstance(data, dict):
            return {key: value for key, value in data.items() if key != "max_awards"}
        return data

    @model_validator(mode="after")
    def check_dates(self) -> "IngestScope":
        if self.start_date < date(2007, 10, 1):
            raise ValueError("USAspending search starts at 2007-10-01")
        if self.end_date < self.start_date:
            raise ValueError("end_date is before start_date")
        return self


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


class IngestRun(BaseModel):
    run_id: int
    dataset: str
    status: Literal["running", "succeeded", "failed"]
    scope: IngestScope
    awards_found: int = 0
    awards_loaded: int = 0
    awards_failed: int = 0
    error: str | None = None
    failures: list[AwardFailure] = []  # first few, for the status endpoint
