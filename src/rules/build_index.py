"""`make index-rules`: rebuild the rules search index (takes several minutes)."""

import logging
import sys

import httpx

from src.config import load_app_config, settings
from src.rules.index import OpenSearchRuleIndex
from src.rules.indexer import RuleIndexer
from src.rules.source import EcfrSource
from src.utils.embeddings import OpenAIEmbedder
from src.utils.http.json_client import JsonApiClient
from src.utils.http.rate_limiter import RateLimiter


def main() -> None:
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(message)s")
    for noisy in ("httpx", "opensearch", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)  # one line per request is too much
    config = load_app_config()
    # Whole parts are large XML files, so allow a longer timeout than the tools use
    api = JsonApiClient(
        httpx.Client(base_url=config.tools.ecfr_base_url, timeout=120),
        RateLimiter(config.search.fetch_requests_per_second),  # shared by all download threads
        config.ingestion.max_retries,
    )
    indexer = RuleIndexer(
        EcfrSource(api), OpenAIEmbedder(settings, config), OpenSearchRuleIndex(settings, config), config.search
    )
    print(f"Indexed {indexer.run()} chunks.")


if __name__ == "__main__":
    main()
