"""The document search index: a keyword store and a vector store holding the same chunks.

Writing (DocumentIndex, used by ingestion) and reading (DocumentLibrary, used by the MCP
tools) are separate classes, so the MCP server is never handed anything that can write.
"""

from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import tee

from src.ingest.documents.models import DocumentChunk
from src.utils.embeddings import BaseEmbedder
from src.utils.store.fusion import reciprocal_rank_fusion
from src.utils.store.lexical_store import BaseLexicalStore
from src.utils.store.models import Document, StoreHit, VectorDocument
from src.utils.store.vector_store import BaseVectorStore

# Fetch more chunks than needed from each store before fusing them, as the rules search does
OVERFETCH = 5
MAX_CHUNKS_PER_PAGE = 200  # a page is a few thousand characters; this is far above that


class DocumentIndex(ABC):
    @abstractmethod
    def replace_all(self, chunks: Iterable[DocumentChunk]) -> None:
        """Rebuild the index from scratch."""

    @abstractmethod
    def count(self) -> int: ...


class HybridDocumentIndex(DocumentIndex):
    def __init__(self, lexical: BaseLexicalStore, vector: BaseVectorStore) -> None:
        self._lexical, self._vector = lexical, vector

    def replace_all(self, chunks: Iterable[DocumentChunk]) -> None:
        # Chunks arrive as a stream (embedding is slow), so both stores share one pass
        for_lexical, for_vector = tee(chunks)
        self._lexical.replace_all(self._document(c) for c in for_lexical)
        self._vector.replace_all(self._vector_document(c) for c in for_vector)

    def count(self) -> int:
        return self._lexical.count()

    @staticmethod
    def _metadata(chunk: DocumentChunk) -> dict[str, str | int]:
        # Exact-match fields: what a search can be filtered by (solicitation, document type, file)
        return {
            "solicitation_number": chunk.solicitation_number, "notice_id": chunk.notice_id,
            "posted_date": chunk.posted_date, "file_name": chunk.file_name, "doc_type": chunk.doc_type,
            "classified_by": chunk.classified_by,
            "page": chunk.page, "chunk": chunk.chunk, "text_extracted": int(chunk.text_extracted),
        }

    def _document(self, chunk: DocumentChunk) -> Document:
        return Document(chunk.record_id, chunk.file_name, chunk.text, self._metadata(chunk))

    def _vector_document(self, chunk: DocumentChunk) -> VectorDocument:
        return VectorDocument(chunk.record_id, chunk.file_name, chunk.text, self._metadata(chunk), list(chunk.embedding))


@dataclass
class DocumentFile:
    """One file in a bid package, as the index knows it."""

    solicitation_number: str
    file_name: str
    doc_type: str
    classified_by: str
    notice_id: str
    posted_date: str
    pages: int  # 0 for a placeholder (no text could be read)
    text_extracted: bool


@dataclass
class DocumentHit:
    record_id: str  # of the chunk
    solicitation_number: str
    file_name: str
    doc_type: str
    page: int
    text: str
    score: float


@dataclass
class DocumentPage:
    number: int
    text: str


class DocumentLibrary(ABC):
    """Read-only access to indexed bid documents."""

    @abstractmethod
    def solicitations(self) -> list[str]:
        """Solicitation numbers that have documents indexed."""

    @abstractmethod
    def files(self, solicitation_number: str) -> list[DocumentFile]: ...

    @abstractmethod
    def file(self, solicitation_number: str, file_name: str) -> DocumentFile | None: ...

    @abstractmethod
    def search(
        self, query: str, solicitation_number: str | None, doc_type: str | None, limit: int, mode: str = "hybrid"
    ) -> list[DocumentHit]:
        """mode: 'hybrid' (default) or 'keyword'. Placeholders (no text) are never returned."""

    @abstractmethod
    def pages(self, solicitation_number: str, file_name: str, first: int, last: int) -> list[DocumentPage]:
        """The text of pages first..last (inclusive) that exist, in order."""


class HybridDocumentLibrary(DocumentLibrary):
    def __init__(
        self, lexical: BaseLexicalStore, vector: BaseVectorStore, embedder: BaseEmbedder, rrf_k: int
    ) -> None:
        self._lexical, self._vector, self._embedder, self._rrf_k = lexical, vector, embedder, rrf_k

    def solicitations(self) -> list[str]:
        return self._lexical.values("solicitation_number")

    def files(self, solicitation_number: str) -> list[DocumentFile]:
        # One small query per file: packages hold tens of files, and it needs nothing
        # backend-specific (a single grouped query would tie this class to OpenSearch)
        names = self._lexical.values("file_name", {"solicitation_number": solicitation_number})
        found = (self.file(solicitation_number, name) for name in names)
        return sorted((f for f in found if f), key=lambda f: (f.posted_date, f.file_name))

    def file(self, solicitation_number: str, file_name: str) -> DocumentFile | None:
        # The chunk on the highest page says both the file's details and its page count
        last = self._lexical.fetch(
            {"solicitation_number": solicitation_number, "file_name": file_name}, 1, sort="-page"
        )
        if not last:
            return None
        meta = last[0].metadata
        return DocumentFile(
            solicitation_number=solicitation_number, file_name=file_name,
            doc_type=str(meta["doc_type"]), classified_by=str(meta.get("classified_by", "")),
            notice_id=str(meta.get("notice_id", "")), posted_date=str(meta.get("posted_date", "")),
            pages=int(meta["page"]), text_extracted=bool(meta["text_extracted"]),
        )

    def search(
        self, query: str, solicitation_number: str | None, doc_type: str | None, limit: int, mode: str = "hybrid"
    ) -> list[DocumentHit]:
        filters: dict[str, str | int] = {"text_extracted": 1}
        if solicitation_number:
            filters["solicitation_number"] = solicitation_number
        if doc_type:
            filters["doc_type"] = doc_type
        fetch = limit * OVERFETCH
        keyword = self._lexical.search(query, fetch, filters)
        vector = (
            self._vector.search(self._embedder.embed_query(query), fetch, filters) if mode == "hybrid" else []
        )
        ranked = reciprocal_rank_fusion([keyword, vector], self._rrf_k)
        return [self._hit(hit, score) for hit, score in ranked[:limit]]

    @staticmethod
    def _hit(hit: StoreHit, score: float) -> DocumentHit:
        meta = hit.metadata
        return DocumentHit(
            record_id=hit.id, solicitation_number=str(meta["solicitation_number"]),
            file_name=str(meta["file_name"]), doc_type=str(meta["doc_type"]),
            page=int(meta["page"]), text=hit.text, score=score,
        )

    def pages(self, solicitation_number: str, file_name: str, first: int, last: int) -> list[DocumentPage]:
        # Rebuilt from the chunks: they do not overlap, so joining them in order gives the page.
        # Reading the index (not the files) means the MCP server needs no access to the disk.
        result = []
        for number in range(first, last + 1):
            chunks = self._lexical.fetch(
                {"solicitation_number": solicitation_number, "file_name": file_name, "page": number},
                MAX_CHUNKS_PER_PAGE, sort="chunk",
            )
            if chunks:
                result.append(DocumentPage(number, "\n".join(c.text for c in chunks)))
        return result
