"""Builds the real rules indexer from configuration."""

import httpx

from src.config import AppConfig, Settings
from src.ingest.rules.index import HybridRuleIndex
from src.ingest.rules.indexer import RuleIndexer
from src.ingest.rules.source import EcfrSource
from src.utils.chunker import create_chunker
from src.utils.embeddings import create_embedder
from src.utils.http.json_client import JsonApiClient
from src.utils.http.rate_limiter import RateLimiter
from src.utils.store.lexical_store import create_lexical_store
from src.utils.store.vector_store import create_vector_store

# Whole parts are large XML files, so allow longer than the tools do
DOWNLOAD_TIMEOUT_SECONDS = 120


def build_rule_indexer(settings: Settings, config: AppConfig) -> RuleIndexer:
    # One limiter shared by every download thread
    api = JsonApiClient(
        httpx.Client(base_url=config.tools.ecfr_base_url, timeout=DOWNLOAD_TIMEOUT_SECONDS),
        RateLimiter(config.rules_search.fetch_requests_per_second),
        config.ingestion.max_retries,
    )
    embedder = create_embedder(settings, config)
    index = HybridRuleIndex(
        create_lexical_store(settings, config), create_vector_store(settings, config), embedder, config.rules_search
    )
    return RuleIndexer(EcfrSource(api), create_chunker(settings, config), embedder, index, config.rules_search)
