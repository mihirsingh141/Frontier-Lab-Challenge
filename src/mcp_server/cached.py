"""Read-through cache shared by the tools that call live APIs."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from src.utils.http.json_client import ApiError
from src.utils.repository import CacheRepository

logger = logging.getLogger(__name__)


class ReadThroughCache:
    def __init__(
        self,
        cache: CacheRepository,
        ttl: timedelta,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._cache, self._ttl, self._clock = cache, ttl, clock

    def get(self, key: str, fetch: Callable[[], dict | list]) -> tuple[dict | list, datetime, bool]:
        """Returns (data, when it was fetched, whether it is older than the allowed age)."""
        entry = self._cache.get(key)
        now = self._clock()
        if entry and now - entry.fetched_at < self._ttl:
            return entry.payload, entry.fetched_at, False
        try:
            data = fetch()
        except ApiError as error:
            if entry is None:
                raise
            # Better an old answer, clearly labelled, than none
            logger.warning("API failed (%s); serving cached %s", error, key)
            return entry.payload, entry.fetched_at, True
        self._cache.put(key, data)
        return data, now, False
