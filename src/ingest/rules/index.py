"""Rule search: a keyword store and a vector store, combined here with reciprocal rank fusion.

Each store only knows its own kind of search and can be swapped through config. The fusion
lives in this file, so it is the same whichever backends are chosen.
"""

from abc import ABC, abstractmethod
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import tee

from src.config import RulesSearchConfig
from src.utils.embeddings import BaseEmbedder
from src.utils.store.lexical_store import BaseLexicalStore
from src.utils.store.models import Document, StoreHit, VectorDocument
from src.utils.store.vector_store import BaseVectorStore

# Fetch more chunks than needed: several can belong to one section, and we return sections
OVERFETCH = 5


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
    # Held compactly (array of 32-bit floats): both stores read the stream, so up to the whole
    # index is in memory at once, and Python float lists are about 8 times larger
    embedding: Sequence[float]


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
    def search(self, query: str, rulebook: str | None, limit: int, mode: str = "hybrid") -> list[RuleHit]:
        """mode: 'hybrid' (default), 'keyword' or 'vector'. One hit per section."""

    @abstractmethod
    def count(self) -> int: ...

    @abstractmethod
    def rulebooks(self) -> list[str]:
        """Rulebooks present in the index, e.g. FAR, VAAR, DFARS."""


def reciprocal_rank_fusion(ranked_lists: list[list[StoreHit]], k: int) -> list[tuple[StoreHit, float]]:
    """Combine ranked lists by position only: a result scores 1 / (k + rank) in each list it
    appears in (rank 1 = best), and the scores add up.

    Raw scores are ignored on purpose: BM25 and vector similarity are on different scales,
    and a result that both lists rank well beats one that only a single list loves. No weights.
    """
    scores: dict[str, float] = {}
    hits: dict[str, StoreHit] = {}
    for results in ranked_lists:
        for rank, hit in enumerate(results, start=1):
            scores[hit.id] = scores.get(hit.id, 0.0) + 1.0 / (k + rank)
            hits.setdefault(hit.id, hit)
    return sorted(((hits[i], s) for i, s in scores.items()), key=lambda pair: pair[1], reverse=True)


class HybridRuleIndex(RuleIndex):
    def __init__(
        self,
        lexical: BaseLexicalStore,
        vector: BaseVectorStore,
        embedder: BaseEmbedder,
        options: RulesSearchConfig,
    ) -> None:
        self._lexical, self._vector, self._embedder, self._options = lexical, vector, embedder, options

    def replace_all(self, chunks: Iterable[RuleChunk]) -> None:
        # Chunks arrive as a stream (embedding them is slow), so both stores share one pass.
        # tee buffers what the first store has read until the second catches up.
        for_lexical, for_vector = tee(chunks)
        self._lexical.replace_all(self._document(c) for c in for_lexical)
        self._vector.replace_all(self._vector_document(c) for c in for_vector)

    @staticmethod
    def _metadata(chunk: RuleChunk) -> dict[str, str | int]:
        return {"section": chunk.section, "citation": chunk.citation, "rulebook": chunk.rulebook,
                "part": chunk.part, "chunk": chunk.chunk}

    def _document(self, chunk: RuleChunk) -> Document:
        return Document(f"{chunk.section}#{chunk.chunk}", chunk.heading, chunk.text, self._metadata(chunk))

    def _vector_document(self, chunk: RuleChunk) -> VectorDocument:
        return VectorDocument(
            f"{chunk.section}#{chunk.chunk}", chunk.heading, chunk.text, self._metadata(chunk), list(chunk.embedding)
        )

    def count(self) -> int:
        return self._lexical.count()

    def rulebooks(self) -> list[str]:
        return self._lexical.values("rulebook")

    def search(self, query: str, rulebook: str | None, limit: int, mode: str = "hybrid") -> list[RuleHit]:
        filters = {"rulebook": rulebook} if rulebook else None
        fetch = limit * OVERFETCH
        keyword = self._lexical.search(query, fetch, filters) if mode in ("hybrid", "keyword") else []
        vector = (
            self._vector.search(self._embedder.embed_query(query), fetch, filters)
            if mode in ("hybrid", "vector") else []
        )
        ranked = reciprocal_rank_fusion([keyword, vector], self._options.rrf_k)
        hits, seen = [], set()
        for hit, score in ranked:
            section = hit.metadata["section"]
            if section in seen:
                continue  # keep the best-scoring chunk of each section
            seen.add(section)
            hits.append(RuleHit(
                section=str(section), citation=str(hit.metadata["citation"]),
                rulebook=str(hit.metadata["rulebook"]), heading=hit.title, excerpt=hit.text, score=score,
            ))
        return hits[:limit]
