import logging
import re
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import unquote_plus

import httpx

from src.config import AppConfig, Settings
from src.errors import ConfigError
from src.ingest.documents.models import FetchedFile, SourceFile
from src.ingest.documents.sources.base import DocumentSource, register_document_source
from src.utils.http.json_client import ApiError, JsonApiClient
from src.utils.http.rate_limiter import RateLimiter

logger = logging.getLogger(__name__)

# The API only accepts a posted-date window of up to a year
WINDOW_DAYS = 364
NAME_IN_HEADER = re.compile(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', re.IGNORECASE)


@register_document_source("sam_api")
class SamApiSource(DocumentSource):
    """Downloads a bid package through the official SAM.gov Opportunities API and saves it in the
    documents folder, where the folder source can read it again without a second download.

    Known limit (checked by hand in December 2026): the API appears to return only notices that are
    still active, so most older solicitations are not found. The SAM.gov website shows more.
    """

    def __init__(self, settings: Settings, config: AppConfig, transport: httpx.BaseTransport | None = None) -> None:
        super().__init__(settings, config)  # `transport` is for tests: they answer requests without a network
        if settings.sam_api_key is None:
            raise ConfigError("documents.source 'sam_api' needs SAM_API_KEY in .env.")
        limiter = RateLimiter(self.options.requests_per_second)  # shared by searches and downloads
        retries = config.ingestion.max_retries
        # The key rides as a client-level parameter, so request paths (which get logged) never contain it
        self._search = JsonApiClient(
            httpx.Client(
                base_url=self.options.sam_base_url, timeout=60, transport=transport,
                params={"api_key": settings.sam_api_key.get_secret_value()},
            ),
            limiter, retries,
        )
        self._download = JsonApiClient(httpx.Client(timeout=120, follow_redirects=True, transport=transport), limiter, retries)
        self._root = Path(self.options.folder)

    def files(self, solicitation_number: str, awarded_on: date | None) -> list[SourceFile]:
        if awarded_on is None:
            return []  # without a date there is no year to search
        window = {
            "solnum": solicitation_number, "limit": 10,
            "postedFrom": (awarded_on - timedelta(days=WINDOW_DAYS)).strftime("%m/%d/%Y"),
            "postedTo": awarded_on.strftime("%m/%d/%Y"),
        }
        try:
            notices = self._search.request("GET", "/search", params=window).get("opportunitiesData") or []
        except ApiError as error:
            logger.warning("%s: search failed (%s)", solicitation_number, error)
            return []
        return [
            SourceFile(solicitation_number, name=None, notice_id=n.get("noticeId", ""),
                       posted_date=n.get("postedDate", ""), uri=link)
            for n in notices
            for link in n.get("resourceLinks") or []
        ]

    def fetch(self, file: SourceFile) -> FetchedFile:
        data, disposition = self._download.request_file("GET", file.uri)
        match = NAME_IN_HEADER.search(disposition or "")
        # SAM.gov sends names URL-encoded, with + for spaces (checked on real downloads)
        name = Path(unquote_plus(match.group(1))).name if match else f"{file.uri.rstrip('/').split('/')[-2]}.bin"
        folder = self._root / file.solicitation_number
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)  # the folder source reads it from here next time
        return FetchedFile(name, data)
