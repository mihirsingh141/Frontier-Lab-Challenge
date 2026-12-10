import logging
import random
import time
from collections.abc import Callable

import httpx

from src.utils.http.rate_limiter import RateLimiter

logger = logging.getLogger(__name__)

# Worth trying again. Other 4xx mean the request itself is wrong.
RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_BACKOFF_SECONDS = 30


class ApiError(Exception):
    """A request failed for good. `status` is the HTTP status when there was one."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class JsonApiClient:
    """Rate-limited JSON requests with exponential backoff and jitter. Thread-safe."""

    def __init__(
        self,
        client: httpx.Client,
        limiter: RateLimiter,
        max_retries: int = 5,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = client
        self._limiter = limiter
        self._max_retries = max_retries
        self._sleep = sleep

    def request(self, method: str, path: str, body: dict | None = None, params: dict | None = None) -> dict:
        # `params` are merged with any the httpx client already carries (for example an API key)
        return self._call(method, path, body, lambda response: response.json(), params)

    def request_text(self, method: str, path: str) -> str:
        return self._call(method, path, None, lambda response: response.text)

    def request_file(self, method: str, path: str) -> tuple[bytes, str | None]:
        """A download: its bytes and the file name from the Content-Disposition header, if any."""
        return self._call(method, path, None, lambda r: (r.content, r.headers.get("content-disposition")))

    def _call(self, method: str, path: str, body: dict | None, parse: Callable, params: dict | None = None):
        for attempt in range(self._max_retries + 1):
            self._limiter.wait()  # retries are rate-limited too
            retry_after = None
            try:
                response = self._client.request(method, path, json=body, params=params)
                if response.status_code not in RETRY_STATUSES:
                    response.raise_for_status()
                    return parse(response)
                problem = f"HTTP {response.status_code}"
                retry_after = response.headers.get("Retry-After")
            except httpx.HTTPStatusError as error:
                status = error.response.status_code
                raise ApiError(f"{method} {path}: HTTP {status}", status) from error
            except (httpx.TransportError, ValueError) as error:
                # Timeouts, dropped connections, truncated JSON
                problem = type(error).__name__

            if attempt == self._max_retries:
                raise ApiError(f"{method} {path}: {problem} after {attempt + 1} attempts")
            delay = self._delay(attempt, retry_after)
            logger.warning("%s %s: %s, retrying in %.1fs", method, path, problem, delay)
            self._sleep(delay)

    @staticmethod
    def _delay(attempt: int, retry_after: str | None) -> float:
        if retry_after and retry_after.isdigit():
            return min(int(retry_after), MAX_BACKOFF_SECONDS)  # the server knows best
        # Random jitter stops all workers retrying at the same instant
        return random.uniform(0.5, 1) * min(2**attempt, MAX_BACKOFF_SECONDS)
