from collections.abc import Iterable

from src.config import AppConfig, Settings
from src.utils.store.models import StoreHit, VectorDocument
from src.utils.store.opensearch_support import (
    METADATA_MAPPING, build_client, metadata_filters, replace_index, to_hit,
)
from src.utils.store.vector_store.base import BaseVectorStore, register_vector_store


@register_vector_store("opensearch")
class OpenSearchVectorStore(BaseVectorStore):
    def __init__(self, settings: Settings, config: AppConfig, index: str | None = None) -> None:
        super().__init__(settings, config, index)
        self._client = build_client(settings, self.options.host, self.options.port)
        self._alias = self.index_name

    def replace_all(self, documents: Iterable[VectorDocument]) -> None:
        body = {
            "settings": {"index": {"knn": True}},
            "mappings": {**METADATA_MAPPING, "properties": {
                # Text is kept so a hit can be shown without a second lookup
                "title": {"type": "text", "index": False}, "text": {"type": "text", "index": False},
                "embedding": {
                    "type": "knn_vector",
                    "dimension": self.dimensions,
                    "method": {"name": "hnsw", "space_type": self.options.space_type, "engine": "lucene"},
                },
            }},
        }
        actions = (
            {"_id": d.id, "_source": {
                "title": d.title, "text": d.text, "metadata": d.metadata, "embedding": d.vector,
            }}
            for d in documents
        )
        replace_index(self._client, self._alias, body, actions)

    def search(self, vector: list[float], limit: int, filters: dict[str, str | int] | None = None) -> list[StoreHit]:
        # The filter runs inside the nearest-neighbour search, so `limit` real matches come back
        nearest = {"embedding": {"vector": vector, "k": limit, "filter": {"bool": {"filter": metadata_filters(filters)}}}}
        body = {"size": limit, "query": {"knn": nearest}, "_source": {"excludes": ["embedding"]}}
        return [to_hit(h) for h in self._client.search(index=self._alias, body=body)["hits"]["hits"]]

    def count(self) -> int:
        return self._client.count(index=self._alias)["count"]
