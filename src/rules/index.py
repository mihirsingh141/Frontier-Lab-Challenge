"""Where rule text is searched. OpenSearch scores keywords with BM25 and vectors with kNN,
and a search pipeline blends the two, so one index serves both."""

import time
from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass

from opensearchpy import OpenSearch, helpers

from src.config import AppConfig, Settings

PIPELINE = "rules-hybrid"


@dataclass
class RuleChunk:
    """One searchable piece of a section (short sections are one chunk)."""

    section: str
    citation: str  # e.g. "FAR 52.243-4"
    rulebook: str  # e.g. "FAR", "VAAR", "DFARS"
    part: str
    heading: str
    text: str
    chunk: int  # position within the section
    embedding: list[float]


@dataclass
class RuleHit:
    section: str
    citation: str
    rulebook: str
    heading: str
    excerpt: str
    score: float


class RuleIndex(ABC):
    @abstractmethod
    def replace_all(self, chunks: Iterable[RuleChunk]) -> None:
        """Rebuild the index from scratch."""

    @abstractmethod
    def search(
        self, query: str, vector: list[float], rulebook: str | None, limit: int, mode: str = "hybrid"
    ) -> list[RuleHit]:
        """mode: 'hybrid' (default), 'keyword' or 'vector'. One hit per section."""

    @abstractmethod
    def count(self) -> int: ...

    @abstractmethod
    def rulebooks(self) -> list[str]:
        """Rulebooks present in the index, e.g. FAR, VAAR, DFARS."""


class OpenSearchRuleIndex(RuleIndex):
    def __init__(self, settings: Settings, config: AppConfig) -> None:
        options = config.search
        self._options = options
        self._client = OpenSearch(
            hosts=[{"host": settings.opensearch_host or options.host, "port": options.port}],
            timeout=30,
            max_retries=2,
            retry_on_timeout=True,
        )

    def replace_all(self, chunks: Iterable[RuleChunk]) -> None:
        name = self._options.index
        # Index first under a new name and swap at the end, so search never sees a half-built index
        # (a new name each time, so the live index is never touched until the swap)
        fresh = f"{name}-{int(time.time())}"
        self._client.indices.create(index=fresh, body=self._mapping())
        self._put_pipeline()
        try:
            helpers.bulk(
                self._client,
                ({"_index": fresh, "_id": f"{c.section}#{c.chunk}", "_source": c.__dict__} for c in chunks),
                chunk_size=200,
            )
        except Exception:
            self._client.indices.delete(index=fresh)  # leave nothing half-built behind
            raise
        self._client.indices.refresh(index=fresh)
        actions = [{"add": {"index": fresh, "alias": name}}]
        old = list(self._client.indices.get_alias(name=name)) if self._client.indices.exists_alias(name=name) else []
        actions += [{"remove": {"index": index, "alias": name}} for index in old]
        self._client.indices.update_aliases(body={"actions": actions})
        for index in old:
            self._client.indices.delete(index=index)

    def count(self) -> int:
        return self._client.count(index=self._options.index)["count"]

    def rulebooks(self) -> list[str]:
        response = self._client.search(index=self._options.index, body={
            "size": 0, "aggs": {"books": {"terms": {"field": "rulebook", "size": 100}}}
        })
        return sorted(b["key"] for b in response["aggregations"]["books"]["buckets"])

    def search(
        self, query: str, vector: list[float], rulebook: str | None, limit: int, mode: str = "hybrid"
    ) -> list[RuleHit]:
        filters = [{"term": {"rulebook": rulebook}}] if rulebook else []
        keyword = {"bool": {
            "must": [{"multi_match": {"query": query, "fields": ["heading^2", "text", "citation"]}}],
            "filter": filters,
        }}
        # Over-fetch chunks: several can belong to one section, and we return sections
        fetch = limit * 5
        nearest = {"knn": {"embedding": {"vector": vector, "k": fetch, "filter": {"bool": {"filter": filters}}}}}
        if mode == "keyword":
            body, params = {"query": keyword}, {}
        elif mode == "vector":
            body, params = {"query": nearest}, {}
        else:
            body = {"query": {"hybrid": {"queries": [keyword, nearest]}}}
            params = {"search_pipeline": PIPELINE}
        body["size"] = fetch
        body["_source"] = {"excludes": ["embedding"]}
        response = self._client.search(index=self._options.index, body=body, params=params)

        hits, seen = [], set()
        for hit in response["hits"]["hits"]:
            source = hit["_source"]
            if source["section"] in seen:
                continue  # keep the best-scoring chunk of each section
            seen.add(source["section"])
            hits.append(RuleHit(
                section=source["section"], citation=source["citation"], rulebook=source["rulebook"],
                heading=source["heading"], excerpt=source["text"], score=hit["_score"],
            ))
        return hits[:limit]

    def _put_pipeline(self) -> None:
        options = self._options
        self._client.transport.perform_request(
            "PUT", f"/_search/pipeline/{PIPELINE}",
            body={"phase_results_processors": [{"normalization-processor": {
                "normalization": {"technique": "min_max"},
                "combination": {
                    "technique": "arithmetic_mean",
                    # Same order as the queries in search(): keyword first, then vector
                    "parameters": {"weights": [options.keyword_weight, options.vector_weight]},
                },
            }}]},
        )

    def _mapping(self) -> dict:
        return {
            "settings": {"index": {"knn": True}, "analysis": {"analyzer": {"default": {"type": "english"}}}},
            "mappings": {"properties": {
                "section": {"type": "keyword"},
                "citation": {"type": "text", "analyzer": "standard"},
                "rulebook": {"type": "keyword"},
                "part": {"type": "keyword"},
                "heading": {"type": "text"},
                "text": {"type": "text"},
                "chunk": {"type": "integer"},
                "embedding": {
                    "type": "knn_vector",
                    "dimension": self._options.embedding_dimensions,
                    "method": {"name": "hnsw", "space_type": "cosinesimil", "engine": "lucene"},
                },
            }},
        }
