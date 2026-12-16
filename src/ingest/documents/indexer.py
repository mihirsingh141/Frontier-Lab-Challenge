"""Reads the bid packages of the first N awards and builds the document search index."""

import logging
from array import array
from collections.abc import Iterator
from dataclasses import dataclass, field

from src.config import DocumentsConfig
from src.ingest.awards.models import AwardSolicitation
from src.ingest.documents.classifiers import CachedClassifier, FileSample
from src.ingest.documents.extractors import extractor_for
from src.ingest.documents.index import DocumentIndex
from src.ingest.documents.models import DocumentChunk, Page, SourceFile
from src.ingest.documents.rendering import render_first_page
from src.ingest.documents.sources import DocumentSource
from src.utils.chunker import BaseChunker
from src.utils.embeddings import BaseEmbedder
from src.utils.repository import SolicitationRepository

logger = logging.getLogger(__name__)


@dataclass
class DocumentReport:
    awards_read: int = 0
    solicitations_without_files: list[str] = field(default_factory=list)
    solicitations_failed: list[str] = field(default_factory=list)
    files_indexed: int = 0
    files_without_text: list[str] = field(default_factory=list)  # kept as placeholders
    files_failed: list[str] = field(default_factory=list)
    chunks: int = 0


class DocumentIndexer:
    def __init__(
        self,
        awards: SolicitationRepository,
        source: DocumentSource,
        classifier: CachedClassifier,
        chunker: BaseChunker,
        embedder: BaseEmbedder,
        index: DocumentIndex,
        options: DocumentsConfig,
    ) -> None:
        self._awards, self._source, self._classifier, self._chunker = awards, source, classifier, chunker
        self._embedder, self._index, self._options = embedder, index, options

    def run(self) -> DocumentReport:
        report = DocumentReport()
        awards = self._awards.solicitations(self._options.max_awards, self._options.solicitations or None)
        report.awards_read = len(awards)
        self._index.replace_all(self._chunks(awards, report))
        report.chunks = self._index.count()
        return report

    def _chunks(self, awards: list[AwardSolicitation], report: DocumentReport) -> Iterator[DocumentChunk]:
        for award in awards:
            try:
                files = self._source.files(award.solicitation_number, award.awarded_on)
            except Exception as error:
                logger.warning("Skipping %s: its files could not be listed: %s", award.solicitation_number, error)
                report.solicitations_failed.append(award.solicitation_number)
                continue
            if not files:
                logger.info("%s: no files found", award.solicitation_number)
                report.solicitations_without_files.append(award.solicitation_number)
                continue
            logger.info("%s: %d files", award.solicitation_number, len(files))
            for file in files:
                try:
                    yield from self._file_chunks(file, report)
                except Exception as error:  # one bad file must not lose the run
                    label = f"{award.solicitation_number}/{file.name or file.uri}"
                    logger.warning("Skipping %s: %s", label, error)
                    report.files_failed.append(label)

    def _file_chunks(self, file: SourceFile, report: DocumentReport) -> Iterator[DocumentChunk]:
        fetched = self._source.fetch(file)
        label = f"{file.solicitation_number}/{fetched.name}"
        pages = self._read_pages(fetched.name, fetched.data)
        # Labelled from the content: the first pages' text, or a picture of page 1 for scans and drawings
        opening = "\n".join(p.text for p in (pages or [])[:2])
        picture = render_first_page(fetched.data) if not opening and fetched.name.lower().endswith(".pdf") else None
        kind = self._classifier.classify(FileSample(fetched.name, opening, picture), fetched.data)
        doc_type = kind.doc_type
        if pages is None:
            logger.info("%s: placeholder only (unsupported, too large or no text)", label)
            report.files_without_text.append(label)
            pieces = [(0, 0, self._placeholder(fetched.name, doc_type))]
            extracted = False
        else:
            pieces = [
                (page.number, i, piece)
                for page in pages
                for i, piece in enumerate(self._chunker.split(page.text))
            ]
            extracted = True
        # The file name and type are embedded with the text: they carry meaning
        vectors = self._embedder.embed_documents([f"{fetched.name} ({doc_type})\n{text}" for _, _, text in pieces])
        report.files_indexed += 1
        for (page, position, text), vector in zip(pieces, vectors, strict=True):
            yield DocumentChunk(
                solicitation_number=file.solicitation_number, notice_id=file.notice_id,
                posted_date=file.posted_date, file_name=fetched.name, doc_type=doc_type, classified_by=kind.method,
                page=page, chunk=position, text=text, text_extracted=extracted,
                embedding=array("f", vector),
            )

    def _read_pages(self, name: str, data: bytes) -> list[Page] | None:
        """Pages with text, or None when the file should only be listed (too big, unsupported, scanned)."""
        extractor = extractor_for(name)
        if extractor is None or len(data) > self._options.max_file_mb * 1024 * 1024:
            return None
        pages = extractor.extract(data)
        characters = sum(len(p.text) for p in pages)
        if not characters:
            return None  # nothing to search
        if extractor.may_be_scanned and characters / len(pages) < self._options.min_chars_per_page:
            return None  # a scan or drawing, not text
        return [p for p in pages if p.text]

    @staticmethod
    def _placeholder(name: str, doc_type: str) -> str:
        return f"{name} is a {doc_type} file. Its text was not extracted (image-only, too large or an unsupported type)."
