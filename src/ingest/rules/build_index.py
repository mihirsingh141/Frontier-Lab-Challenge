"""`make index-rules`: rebuild the rules search index (takes several minutes)."""

import logging
import sys

import httpx

from src.config import load_app_config, settings
from src.ingest.rules.index import HybridRuleIndex
from src.ingest.rules.indexer import RuleIndexer
from src.ingest.rules.source import EcfrSource
from src.utils.chunker import create_chunker
from src.utils.embeddings import create_embedder
from src.utils.http.json_client import JsonApiClient
from src.utils.http.rate_limiter import RateLimiter
from src.utils.store.lexical_store import create_lexical_store
from src.utils.store.vector_store import create_vector_store


def main() -> None:
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(message)s")
    for noisy in ("httpx", "opensearch", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)  # one line per request is too much
    config = load_app_config()
    # Whole parts are large XML files, so allow a longer timeout than the tools use
    api = JsonApiClient(
        httpx.Client(base_url=config.tools.ecfr_base_url, timeout=120),
        RateLimiter(config.rules_search.fetch_requests_per_second),  # shared by all download threads
        config.ingestion.max_retries,
    )
    embedder = create_embedder(settings, config)
    index = HybridRuleIndex(
        create_lexical_store(settings, config), create_vector_store(settings, config), embedder, config.rules_search
    )
    indexer = RuleIndexer(EcfrSource(api), create_chunker(settings, config), embedder, index, config.rules_search)
    print(f"Indexed {indexer.run()} chunks.")


if __name__ == "__main__":
    main()
