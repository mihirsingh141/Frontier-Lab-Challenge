"""Extract: how to read awards from a data source."""

from abc import ABC, abstractmethod

from src.ingest.awards.models import IngestScope
from src.utils.http.json_client import JsonApiClient

PAGE_SIZE = 100  # the API rejects anything larger


class ScopeTooLarge(Exception):
    pass


class AwardSource(ABC):
    @abstractmethod
    def search(self, scope: IngestScope) -> list[dict]:
        """All matching awards. Each has 'generated_internal_id'."""

    @abstractmethod
    def resolve_piid(self, piid: str) -> list[str]:
        """Internal award IDs for a contract number (usually one)."""

    @abstractmethod
    def detail(self, award_id: str) -> dict: ...

    @abstractmethod
    def transactions(self, award_id: str) -> list[dict]: ...


class USAspendingSource(AwardSource):
    def __init__(self, api: JsonApiClient) -> None:
        self._api = api

    def search(self, scope: IngestScope) -> list[dict]:
        body = {
            "filters": {
                "award_type_codes": scope.award_type_codes,
                "agencies": [{"type": "awarding", "tier": "toptier", "name": scope.agency}],
                "naics_codes": scope.naics_codes,
                "time_period": [{
                    "start_date": scope.start_date.isoformat(),
                    "end_date": scope.end_date.isoformat(),
                    "date_type": "new_awards_only",
                }],
            },
            "fields": ["Award ID", "Recipient Name", "Award Amount"],
            # A stable sort field keeps the cursor from skipping or repeating rows
            "sort": "Award ID",
            "order": "asc",
            "limit": PAGE_SIZE,
        }
        awards: dict[str, dict] = {}
        cursor: dict = {}
        page = 1
        while True:
            result = self._api.request(
                "POST", "/search/spending_by_award/", {**body, "page": page, **cursor}
            )
            for award in result["results"]:
                awards[award["generated_internal_id"]] = award
            if len(awards) > scope.max_awards:
                raise ScopeTooLarge(
                    f"More than max_awards={scope.max_awards} match. Narrow the scope or raise it."
                )
            meta = result["page_metadata"]
            if not meta["hasNext"]:
                return list(awards.values())
            # Cursor: "give me what comes after this record"
            cursor = {
                "last_record_unique_id": meta["last_record_unique_id"],
                "last_record_sort_value": meta["last_record_sort_value"],
            }
            page += 1

    def resolve_piid(self, piid: str) -> list[str]:
        result = self._api.request("POST", "/search/spending_by_award/", {
            "filters": {"award_ids": [piid], "award_type_codes": ["A", "B", "C", "D"]},
            "fields": ["Award ID"], "limit": 5, "page": 1,
        })
        return [row["generated_internal_id"] for row in result["results"]]

    def detail(self, award_id: str) -> dict:
        return self._api.request("GET", f"/awards/{award_id}/")

    def transactions(self, award_id: str) -> list[dict]:
        # This endpoint has no cursor, only page numbers
        rows, page = [], 1
        while True:
            result = self._api.request("POST", "/transactions/", {
                "award_id": award_id, "limit": PAGE_SIZE, "page": page,
                "sort": "action_date", "order": "asc",
            })
            rows += result["results"]
            if not result["page_metadata"]["hasNext"]:
                return rows
            page += 1
