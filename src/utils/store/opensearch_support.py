"""What the OpenSearch lexical and vector stores share: a client, filters and a safe rebuild."""

import time
from collections.abc import Iterable

from opensearchpy import OpenSearch, helpers

from src.config import Settings
from src.errors import NothingToIndex
from src.utils.store.models import StoreHit


def build_client(settings: Settings, host: str, port: int) -> OpenSearch:
    return OpenSearch(
        hosts=[{"host": settings.opensearch_host or host, "port": port}],  # Compose sets the override
        timeout=30,
        max_retries=2,
        retry_on_timeout=True,
    )


def metadata_filters(filters: dict[str, str | int] | None) -> list[dict]:
    return [{"term": {f"metadata.{key}": value}} for key, value in (filters or {}).items()]


# Metadata strings are exact-match keywords, so they can be filtered and counted
METADATA_MAPPING = {
    "dynamic_templates": [{
        "metadata_strings": {
            "path_match": "metadata.*",
            "match_mapping_type": "string",
            "mapping": {"type": "keyword"},
        }
    }],
}


def to_hit(hit: dict) -> StoreHit:
    source = hit["_source"]
    return StoreHit(
        id=hit["_id"], score=hit["_score"], title=source["title"],
        text=source["text"], metadata=source["metadata"],
    )


def replace_index(client: OpenSearch, alias: str, body: dict, actions: Iterable[dict]) -> None:
    """Rebuild behind an alias: build under a new name, then switch the alias in one step,
    so searches keep working on the old index until the new one is complete."""
    fresh = f"{alias}-{int(time.time())}"
    client.indices.create(index=fresh, body=body)
    try:
        written, _ = helpers.bulk(client, ({**action, "_index": fresh} for action in actions), chunk_size=200)
        if not written:
            # For example every item failed: keep what is being searched now
            raise NothingToIndex("Nothing to index; the current index was kept.")
    except Exception:
        client.indices.delete(index=fresh)  # leave nothing half-built behind
        raise
    client.indices.refresh(index=fresh)
    old = list(client.indices.get_alias(name=alias)) if client.indices.exists_alias(name=alias) else []
    client.indices.update_aliases(body={"actions": (
        [{"add": {"index": fresh, "alias": alias}}] + [{"remove": {"index": i, "alias": alias}} for i in old]
    )})
    for index in old:
        client.indices.delete(index=index)
