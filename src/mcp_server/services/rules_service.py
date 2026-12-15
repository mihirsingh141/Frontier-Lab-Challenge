"""Regulation lookups (FAR, VAAR) from eCFR, with the same cache as award lookups."""

import logging
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from src.config import ToolsConfig
from src.mcp_server.cached import ReadThroughCache
from src.mcp_server.errors import ToolInputError
from src.mcp_server.shaping import clean_html, cut
from src.ingest.rules.index import RuleHit, RuleIndex
from src.ingest.rules.parsing import ParsedSection, parse_section
from src.ingest.rules.source import RuleSource
from src.utils.http.json_client import ApiError
from src.utils.repository import CacheRepository

# 52.243-4, 36.209, 852.236-71, 252.236-7000. A prefix such as "FAR " or "DFARS " is dropped.
SECTION = re.compile(r"^(?:[A-Za-z]{2,6} |48 CFR )?(\d{1,4})\.(\d{1,4})(?:-(\d{1,4}))?$")
SEARCH_RESULTS = 8  # sections
EARLIEST = date(1990, 1, 1)

logger = logging.getLogger(__name__)


class RulesService:
    def __init__(
        self,
        source: RuleSource,
        index: RuleIndex,
        cache: CacheRepository,
        config: ToolsConfig,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._source, self._index = source, index
        self._config = config
        self._cache = ReadThroughCache(cache, timedelta(hours=config.cache_ttl_hours), clock)

    def search(self, query: str, rulebook: str | None = None) -> dict:
        query = " ".join(query.split())
        if not 2 <= len(query) <= 300:
            raise ToolInputError("query must be 2 to 300 characters.")
        rulebook = self._check_rulebook(rulebook)
        try:
            hits = self._index.search(query, rulebook, SEARCH_RESULTS)
            results, mode = self._by_section(hits), "hybrid (keyword + semantic)"
        except Exception as error:  # index down, embeddings failed: degrade, don't fail
            logger.warning("Hybrid search failed (%s); using eCFR keyword search", error)
            results, mode = self._keyword_fallback(query, rulebook), "keyword only (fallback)"
        # No record_id on purpose: a search excerpt cannot be cited, only get_rule text can
        return {
            "source": "eCFR (indexed)",
            "search_mode": mode,
            "rulebook": rulebook or "all",
            "results": results,
            "note": "Searches current rules. Excerpts only help find sections: read one with "
                    "get_rule, using the contract's signing date, before relying on it.",
        }

    def _by_section(self, hits: list[RuleHit]) -> list[dict]:
        """One result per section, with an excerpt of each of its matching chunks."""
        sections: dict[str, list[RuleHit]] = {}  # in order of each section's best chunk
        for hit in hits:
            sections.setdefault(hit.section, []).append(hit)
        return [
            {
                "section": section, "citation": group[0].citation, "rulebook": group[0].rulebook,
                "heading": group[0].heading,
                # In reading order, so neighbouring chunks follow on from each other
                "excerpts": [
                    cut(hit.text, self._config.rule_excerpt_chars)
                    for hit in sorted(group, key=lambda hit: hit.chunk)
                ],
            }
            for section, group in sections.items()
        ]

    def _check_rulebook(self, rulebook: str | None) -> str | None:
        if not rulebook:
            return None
        try:
            known = self._index.rulebooks()
        except Exception:
            return rulebook.upper()  # index unreachable: the fallback search copes
        by_name = {name.upper(): name for name in known}
        if rulebook.upper() not in by_name:
            raise ToolInputError(f"rulebook must be one of: {', '.join(known)} (or omit it to search all).")
        return by_name[rulebook.upper()]

    def _keyword_fallback(self, query: str, rulebook: str | None) -> list[dict]:
        latest = self._latest_date()
        response, _, _ = self._cache.get(
            f"ecfr:search:{rulebook}:{latest}:{query.lower()}",
            lambda: self._source.search(query, rulebook, latest, SEARCH_RESULTS * 2),
        )
        seen, results = set(), []
        for hit in response["results"]:  # a section can appear once per version
            section = (hit.get("hierarchy") or {}).get("section")
            if not section or section in seen:
                continue
            seen.add(section)
            results.append({
                "section": section,
                "citation": f"{rulebook or ''} {section}".strip(),
                "rulebook": rulebook or "",
                "heading": clean_html((hit.get("headings") or {}).get("section")),
                "excerpts": [cut(clean_html(hit.get("full_text_excerpt")), self._config.text_max_chars)],
            })
        return results[:SEARCH_RESULTS]

    def get_rule(self, section: str, as_of: str | None = None) -> dict:
        match = SECTION.match(section.strip())
        if not match:
            raise ToolInputError(
                "section must look like 52.243-4 or 36.209 (FAR), 852.236-71 (VAAR) or 252.236-7000 (DFARS)."
            )
        number = f"{match.group(1)}.{match.group(2)}" + (f"-{match.group(3)}" if match.group(3) else "")
        date_used = self._date(as_of)

        try:
            payload, fetched, stale = self._cache.get(
                f"ecfr:xml:{number}:{date_used}",
                lambda: {"xml": self._source.section_xml(number, date_used)},
            )
        except ApiError as error:
            if error.status == 404:
                raise ToolInputError(
                    f"Section {number} was not found as of {date_used}. It may not exist, "
                    "may have been removed, or may not have existed yet. Try search_rules."
                ) from error
            raise
        parsed = self._parse(payload["xml"])
        heading, text, citation = parsed.heading, parsed.text, parsed.citation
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
        latest = self._latest_date()
        if as_of is None:
            return latest
        try:
            asked = date.fromisoformat(as_of.strip())
        except ValueError as error:
            raise ToolInputError("as_of must be a date like 2024-07-18.") from error
        if asked < EARLIEST:
            raise ToolInputError(f"as_of must be {EARLIEST.isoformat()} or later.")
        return min(asked.isoformat(), latest)

    def _latest_date(self) -> str:
        latest, _, _ = self._cache.get("ecfr:latest-date", lambda: {"date": self._source.latest_date()})
        return latest["date"]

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
    def _parse(xml: str) -> ParsedSection:
        try:
            root = ET.fromstring(xml.strip())
        except ET.ParseError as error:
            raise ApiError("eCFR returned text that is not valid XML") from error
        return parse_section(root)
