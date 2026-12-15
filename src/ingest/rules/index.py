"""Rule search: a keyword store and a vector store, combined here with reciprocal rank fusion.

Each store only knows its own kind of search and can be swapped through config. The fusion
lives in this file, so it is the same whichever backends are chosen.
"""

from abc import ABC, abstractmethod
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import tee

from src.config import RulesSearchConfig
from src.utils.embeddings import BaseEmbedder
from src.utils.store.lexical_store import BaseLexicalStore
from src.utils.store.fusion import reciprocal_rank_fusion
from src.utils.store.models import Document, VectorDocument
from src.utils.store.vector_store import BaseVectorStore

# Each store returns more chunks than we keep, so one ranked moderately by both can still win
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
    text: str  # of the matching chunk
    score: float
    chunk: int = 0  # position within the section


class RuleIndex(ABC):
    @abstractmethod
    def replace_all(self, chunks: Iterable[RuleChunk]) -> None:
        """Rebuild the index from scratch."""

    @abstractmethod
    def search(self, query: str, rulebook: str | None, limit: int, mode: str = "hybrid") -> list[RuleHit]:
        """The best chunks of the `limit` best sections, best first; a section can have several.
        mode: 'hybrid' (default), 'keyword' or 'vector'."""

    @abstractmethod
    def count(self) -> int: ...

    @abstractmethod
    def rulebooks(self) -> list[str]:
        """Rulebooks present in the index, e.g. FAR, VAAR, DFARS."""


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
        hits: list[RuleHit] = []
        taken: Counter[str] = Counter()  # chunks kept per section
        for hit, score in ranked:
            section = str(hit.metadata["section"])
            # Capped so one long section cannot crowd the others out of the results
            full = taken[section] >= self._options.chunks_per_section
            if full or (section not in taken and len(taken) >= limit):
                continue
            taken[section] += 1
            hits.append(RuleHit(
                section=section, citation=str(hit.metadata["citation"]),
                rulebook=str(hit.metadata["rulebook"]), heading=hit.title, text=hit.text,
                score=score, chunk=int(hit.metadata["chunk"]),
            ))
        return hits
