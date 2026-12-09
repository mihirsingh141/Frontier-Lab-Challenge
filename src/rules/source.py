"""Extract: how to read acquisition regulations (FAR, VAAR) from the eCFR API."""

from abc import ABC, abstractmethod
from urllib.parse import urlencode

from src.utils.http.json_client import JsonApiClient

TITLE = "48"  # Federal Acquisition Regulations System
# eCFR chapter within title 48
CHAPTERS = {"FAR": "1", "VAAR": "8"}


class RuleSource(ABC):
    @abstractmethod
    def latest_date(self) -> str:
        """Newest date the regulations are available for (YYYY-MM-DD)."""

    @abstractmethod
    def search(self, query: str, rulebook: str, as_of: str, limit: int) -> dict:
        """Raw search response: {'results': [...], 'meta': {...}}."""

    @abstractmethod
    def section_xml(self, section: str, as_of: str) -> str:
        """XML of one section as it read on a date."""

    @abstractmethod
    def versions(self, section: str) -> list[dict]:
        """Dated versions of one section."""


class EcfrSource(RuleSource):
    def __init__(self, api: JsonApiClient) -> None:
        self._api = api

    def latest_date(self) -> str:
        titles = self._api.request("GET", "/versioner/v1/titles.json")["titles"]
        return next(t["up_to_date_as_of"] for t in titles if str(t["number"]) == TITLE)

    def search(self, query: str, rulebook: str, as_of: str, limit: int) -> dict:
        params = {
            "query": query,
            "hierarchy[title]": TITLE,
            "hierarchy[chapter]": CHAPTERS[rulebook],
            "date": as_of,
            "per_page": limit,
            "page": 1,
        }
        return self._api.request("GET", f"/search/v1/results?{urlencode(params)}")

    def section_xml(self, section: str, as_of: str) -> str:
        part = section.split(".")[0]
        query = urlencode({"part": part, "section": section})
        return self._api.request_text("GET", f"/versioner/v1/full/{as_of}/title-{TITLE}.xml?{query}")

    def versions(self, section: str) -> list[dict]:
        part = section.split(".")[0]
        query = urlencode({"part": part, "section": section})
        return self._api.request("GET", f"/versioner/v1/versions/title-{TITLE}.json?{query}")["content_versions"]
