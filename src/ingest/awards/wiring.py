"""Builds the real ingestion service from configuration."""

import httpx

from src.config import AppConfig, Settings
from src.ingest.awards.service import IngestService
from src.ingest.awards.source import USAspendingSource
from src.utils.repository import create_backend
from src.utils.http.json_client import JsonApiClient
from src.utils.http.rate_limiter import RateLimiter


def build_ingest_service(settings: Settings, config: AppConfig) -> IngestService:
    options = config.ingestion
    client = httpx.Client(
        base_url=options.base_url,
        timeout=options.timeout_seconds,
        limits=httpx.Limits(max_connections=options.workers),
    )
    # One limiter shared by every worker thread
    api = JsonApiClient(client, RateLimiter(options.requests_per_second), options.max_retries)
    repository = create_backend(settings, config).ingest()
    source = USAspendingSource(api)
    return IngestService(source, repository, options.workers, options.award_retry_rounds)
