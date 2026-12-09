"""Award lookups: read-through cache in front of the live API."""

import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from src.config import ToolsConfig
from src.ingest.awards.source import AwardSource
from src.mcp_server.cached import ReadThroughCache
from src.mcp_server.errors import ToolInputError
from src.mcp_server.shaping import trim_award, trim_transactions
from src.utils.repository import CacheRepository

# USAspending's own ID, e.g. CONT_AWD_36C77624C0113_3600_-NONE-_-NONE-
INTERNAL_ID = re.compile(r"^CONT_AWD_[A-Za-z0-9_\-]{6,120}$")
# A contract number as printed on the contract, e.g. 36C77624C0113
CONTRACT_NUMBER = re.compile(r"^[A-Za-z0-9\-]{6,30}$")


class AwardService:
    def __init__(
        self,
        source: AwardSource,
        cache: CacheRepository,
        config: ToolsConfig,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._source = source
        self._config = config
        self._cache = ReadThroughCache(cache, timedelta(hours=config.cache_ttl_hours), clock)

    def get_award(self, award_id: str) -> dict:
        internal_id = self._resolve(award_id)
        detail, as_of, stale = self._cache.get(f"award:{internal_id}", lambda: self._source.detail(internal_id))
        return self._wrap(
            "award", internal_id, as_of, stale, trim_award(detail, self._config.text_max_chars)
        )

    def get_transactions(self, award_id: str) -> dict:
        internal_id = self._resolve(award_id)
        rows, as_of, stale = self._cache.get(
            f"transactions:{internal_id}", lambda: self._source.transactions(internal_id)
        )
        body = trim_transactions(rows, self._config.text_max_chars, self._config.max_transactions)
        return self._wrap("transactions", internal_id, as_of, stale, body)

    def _wrap(self, kind: str, internal_id: str, as_of: datetime, stale: bool, body: dict) -> dict:
        return {
            # What a claim must cite, and what the verifier checks
            "record_id": f"usaspending:{kind}:{internal_id}",
            "source": "USAspending API",
            "source_url": f"https://www.usaspending.gov/award/{internal_id}",
            "data_as_of": as_of.isoformat(),
            "stale": stale,
            **body,
        }

    def _resolve(self, identifier: str) -> str:
        identifier = identifier.strip()
        if INTERNAL_ID.match(identifier):
            return identifier
        if not CONTRACT_NUMBER.match(identifier):
            raise ToolInputError(
                "award_id must be a contract number like 36C77624C0113 "
                "or a USAspending ID starting with CONT_AWD_."
            )
        matches, _, _ = self._cache.get(
            f"resolve:{identifier.upper()}", lambda: self._source.resolve_piid(identifier)
        )
        if not matches:
            raise ToolInputError(
                f"No contract found with number {identifier}. Only contract awards (types A to D) "
                "can be looked up; parent vehicles (IDVs) and grants are not available."
            )
        if len(matches) > 1:
            listed = ", ".join(matches)
            raise ToolInputError(f"{identifier} matches several awards; use one of: {listed}")
        return matches[0]
