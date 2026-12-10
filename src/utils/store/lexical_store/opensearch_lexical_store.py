from collections.abc import Iterable

from src.config import AppConfig, Settings
from src.utils.store.lexical_store.base import BaseLexicalStore, register_lexical_store
from src.utils.store.models import Document, StoreHit
from src.utils.store.opensearch_support import (
    METADATA_MAPPING, build_client, metadata_filters, replace_index, to_hit,
)


@register_lexical_store("opensearch")
class OpenSearchLexicalStore(BaseLexicalStore):
    def __init__(self, settings: Settings, config: AppConfig, index: str | None = None) -> None:
        super().__init__(settings, config, index)
        self._client = build_client(settings, self.options.host, self.options.port)
        self._alias = self.index_name

    def replace_all(self, documents: Iterable[Document]) -> None:
        body = {
            # The english analyzer lowercases and stems, so "changes" matches "change"
            "settings": {"analysis": {"analyzer": {"default": {"type": "english"}}}},
            "mappings": {**METADATA_MAPPING, "properties": {
                "title": {"type": "text"}, "text": {"type": "text"},
            }},
        }
        actions = (
            {"_id": d.id, "_source": {"title": d.title, "text": d.text, "metadata": d.metadata}}
            for d in documents
        )
        replace_index(self._client, self._alias, body, actions)

    def search(self, query: str, limit: int, filters: dict[str, str | int] | None = None) -> list[StoreHit]:
        body = {"size": limit, "query": {"bool": {
            "must": [{"multi_match": {"query": query, "fields": ["title^2", "text"]}}],
            "filter": metadata_filters(filters),
        }}}
        return [to_hit(h) for h in self._client.search(index=self._alias, body=body)["hits"]["hits"]]

    def count(self) -> int:
        return self._client.count(index=self._alias)["count"]

    def values(self, field: str, filters: dict[str, str | int] | None = None) -> list[str]:
        response = self._client.search(index=self._alias, body={
            "size": 0, "query": {"bool": {"filter": metadata_filters(filters)}},
            "aggs": {"v": {"terms": {"field": f"metadata.{field}", "size": 500}}},
        })
        return sorted(b["key"] for b in response["aggregations"]["v"]["buckets"])

    def fetch(self, filters: dict[str, str | int], limit: int, sort: str | None = None) -> list[StoreHit]:
        body: dict = {"size": limit, "query": {"bool": {"filter": metadata_filters(filters)}}}
        if sort:
            body["sort"] = [{f"metadata.{sort.lstrip('-')}": "desc" if sort.startswith("-") else "asc"}]
        hits = self._client.search(index=self._alias, body=body)["hits"]["hits"]
        return [to_hit({**h, "_score": h.get("_score") or 0.0}) for h in hits]
