"""Builds the rules search index from all of Title 48 (FAR and every agency supplement)."""

import logging
from array import array
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

from src.config import RulesSearchConfig
from src.ingest.rules.index import RuleChunk, RuleIndex
from src.ingest.rules.parsing import sections_in_part
from src.ingest.rules.source import RuleSource
from src.utils.chunker import BaseChunker
from src.utils.embeddings import BaseEmbedder

logger = logging.getLogger(__name__)


class RuleIndexer:
    def __init__(
        self, source: RuleSource, chunker: BaseChunker, embedder: BaseEmbedder, index: RuleIndex, options: RulesSearchConfig
    ) -> None:
        self._source, self._chunker, self._embedder, self._index, self._options = source, chunker, embedder, index, options

    def run(self) -> int:
        """Rebuild the index from the newest rules. Returns how many chunks were indexed."""
        as_of = self._source.latest_date()
        parts = self._source.parts(as_of)
        logger.info("Indexing %d parts as of %s", len(parts), as_of)
        self._index.replace_all(self._chunks(parts, as_of))
        return self._index.count()

    def _fetch(self, part: str, as_of: str) -> tuple[str, str | Exception]:
        try:
            return part, self._source.part_xml(part, as_of)
        except Exception as error:  # reported by the caller; one bad part must not lose the run
            return part, error

    def _chunks(self, parts: list[str], as_of: str) -> Iterator[RuleChunk]:
        # Downloads are slow (seconds each) but independent, so they run in parallel.
        # map() hands results back in order; embedding and indexing stay in this thread.
        with ThreadPoolExecutor(self._options.fetch_workers, thread_name_prefix="rules") as pool:
            fetched = pool.map(lambda part: self._fetch(part, as_of), parts)
            for number, (part, xml) in enumerate(fetched, 1):
                if isinstance(xml, Exception):
                    logger.warning("Skipping part %s: %s", part, xml)
                    continue
                try:
                    sections = sections_in_part(xml)
                except Exception as error:
                    logger.warning("Skipping part %s: unreadable XML (%s)", part, error)
                    continue
                yield from self._embed(part, sections, number, len(parts))

    def _embed(self, part: str, sections: list, number: int, total: int) -> Iterator[RuleChunk]:
        pieces = [
            (s, i, piece)
            for s in sections
            for i, piece in enumerate(self._chunker.split(s.text))
        ]
        if not pieces:
            return
        # The heading and citation are embedded with the text: they carry meaning
        vectors = self._embedder.embed_documents(
            [f"{s.citation} {s.heading}\n{piece}" for s, _, piece in pieces]
        )
        for (section, position, piece), vector in zip(pieces, vectors, strict=True):
            yield RuleChunk(
                section=section.number, citation=section.citation, rulebook=section.rulebook,
                part=part, heading=section.heading, text=piece, chunk=position, embedding=array("f", vector),
            )
        logger.info("part %s done (%d/%d): %d chunks", part, number, total, len(pieces))
