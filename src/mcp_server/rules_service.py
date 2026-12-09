"""Regulation lookups (FAR, VAAR) from eCFR, with the same cache as award lookups."""

import json
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from src.config import ToolsConfig
from src.mcp_server.cached import ReadThroughCache
from src.mcp_server.errors import ToolInputError
from src.mcp_server.shaping import clean_html, cut
from src.rules.source import CHAPTERS, RuleSource
from src.utils.http.json_client import ApiError
from src.utils.repository import CacheRepository

# 52.243-4, 36.209, 852.236-71. A "FAR " or "VAAR " prefix is accepted and dropped.
SECTION = re.compile(r"^(?:FAR |VAAR |48 CFR )?(\d{1,3})\.(\d{1,4})(?:-(\d{1,4}))?$", re.IGNORECASE)
SEARCH_RESULTS = 8
EARLIEST = date(1990, 1, 1)
INLINE_TAGS = {"I", "B", "E", "SU", "SUB", "SUP", "FR", "FTREF", "AC"}


def rulebook_of(part: int) -> str:
    if 1 <= part <= 99:
        return "FAR"
    if 800 <= part <= 899:
        return "VAAR"
    raise ToolInputError("Only FAR (parts 1-99) and VAAR (parts 800-899) are available.")


class RulesService:
    def __init__(
        self,
        source: RuleSource,
        cache: CacheRepository,
        config: ToolsConfig,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._source = source
        self._config = config
        self._cache = ReadThroughCache(cache, timedelta(hours=config.cache_ttl_hours), clock)

    def search(self, query: str, rulebook: str = "FAR", as_of: str | None = None) -> dict:
        query = " ".join(query.split())
        if not 2 <= len(query) <= 200:
            raise ToolInputError("query must be 2 to 200 characters.")
        rulebook = rulebook.upper()
        if rulebook not in CHAPTERS:
            raise ToolInputError(f"rulebook must be one of: {', '.join(CHAPTERS)}.")
        date_used = self._date(as_of)
        key = f"ecfr:search:{rulebook}:{date_used}:{query.lower()}"
        response, fetched, stale = self._cache.get(
            key, lambda: self._source.search(query, rulebook, date_used, SEARCH_RESULTS * 2)
        )
        seen, results = set(), []
        for hit in response["results"]:  # a section can appear once per version
            section = (hit.get("hierarchy") or {}).get("section")
            if not section or section in seen:
                continue
            seen.add(section)
            results.append({
                "section": section,
                "citation": f"{rulebook} {section}",
                "heading": clean_html((hit.get("headings") or {}).get("section")),
                "excerpt": cut(clean_html(hit.get("full_text_excerpt")), self._config.text_max_chars),
            })
        # No record_id on purpose: a search excerpt cannot be cited, only get_rule text can
        return {
            "source": "eCFR search",
            "rulebook": rulebook,
            "as_of": date_used,
            "total_matches": response["meta"]["total_count"],
            "results": results[:SEARCH_RESULTS],
            "stale": stale,
            "note": "Excerpts only help find sections. Read a section with get_rule before relying on it.",
        }

    def get_rule(self, section: str, as_of: str | None = None) -> dict:
        match = SECTION.match(section.strip())
        if not match:
            raise ToolInputError(
                "section must look like 52.243-4 or 36.209 (FAR) or 852.236-71 (VAAR)."
            )
        number = f"{match.group(1)}.{match.group(2)}" + (f"-{match.group(3)}" if match.group(3) else "")
        rulebook = rulebook_of(int(match.group(1)))
        date_used = self._date(as_of)

        try:
            payload, fetched, stale = self._cache.get(
                f"ecfr:xml:{number}:{date_used}",
                lambda: {"xml": self._source.section_xml(number, date_used)},
            )
        except ApiError as error:
            if error.status == 404:
                raise ToolInputError(
                    f"{rulebook} {number} was not found as of {date_used}. It may not exist, "
                    "may have been removed, or may not have existed yet. Try search_rules."
                ) from error
            raise
        heading, text, citation = self._parse(payload["xml"], rulebook, number)
        limit = self._config.rule_max_chars
        return {
            "record_id": f"ecfr:{number}:{date_used}",
            "source": "eCFR (Electronic Code of Federal Regulations)",
            "source_url": f"https://www.ecfr.gov/on/{date_used}/title-48/section-{number}",
            "data_as_of": fetched.isoformat(),
            "stale": stale,
            "citation": citation,
            "heading": heading,
            "as_of": date_used,
            "version_effective_from": self._effective_from(number, date_used),
            "text": cut(text, limit),
            "truncated": len(text) > limit,
        }

    def _date(self, as_of: str | None) -> str:
        """The date to read the rules as of: the one asked for, never later than eCFR has."""
        latest, _, _ = self._cache.get("ecfr:latest-date", lambda: {"date": self._source.latest_date()})
        latest = latest["date"]
        if as_of is None:
            return latest
        try:
            asked = date.fromisoformat(as_of.strip())
        except ValueError as error:
            raise ToolInputError("as_of must be a date like 2024-07-18.") from error
        if asked < EARLIEST:
            raise ToolInputError(f"as_of must be {EARLIEST.isoformat()} or later.")
        return min(asked.isoformat(), latest)

    def _effective_from(self, number: str, date_used: str) -> str | None:
        """When the wording in force on that date was adopted. Nice to have, so failures are quiet."""
        try:
            versions, _, _ = self._cache.get(
                f"ecfr:versions:{number}", lambda: {"versions": self._source.versions(number)}
            )
        except ApiError:
            return None
        dates = [v["date"] for v in versions["versions"] if not v.get("removed") and v["date"] <= date_used]
        return max(dates) if dates else None

    @staticmethod
    def _collect(element: ET.Element, paragraphs: list[str]) -> None:
        """One line per paragraph. Inline tags (italics etc.) stay inside their paragraph."""
        blocks = [child for child in element if child.tag not in INLINE_TAGS]
        if element.tag == "HEAD":
            return  # returned separately
        if not blocks:
            text = " ".join("".join(element.itertext()).split())
            if text:
                paragraphs.append(text)
            return
        own = " ".join((element.text or "").split())
        if own:
            paragraphs.append(own)
        for child in element:
            RulesService._collect(child, paragraphs)

    @staticmethod
    def _parse(xml: str, rulebook: str, number: str) -> tuple[str, str, str]:
        try:
            root = ET.fromstring(xml.strip())
        except ET.ParseError as error:
            raise ApiError("eCFR returned text that is not valid XML") from error
        heading = " ".join("".join(root.find("HEAD").itertext()).split()) if root.find("HEAD") is not None else ""
        paragraphs: list[str] = []
        for child in root:
            RulesService._collect(child, paragraphs)
        citation = f"{rulebook} {number}"
        try:
            citation = json.loads(root.get("hierarchy_metadata", "{}")).get("alternate_reference") or citation
        except ValueError:
            pass
        return heading, "\n".join(paragraphs), citation
