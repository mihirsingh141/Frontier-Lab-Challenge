"""The document search index: a keyword store and a vector store holding the same chunks."""

from abc import ABC, abstractmethod
from collections.abc import Iterable
from itertools import tee

from src.ingest.documents.models import DocumentChunk
from src.utils.store.lexical_store import BaseLexicalStore
from src.utils.store.models import Document, VectorDocument
from src.utils.store.vector_store import BaseVectorStore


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
