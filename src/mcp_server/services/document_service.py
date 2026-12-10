"""Solicitation documents (bid packages from SAM.gov): list a package, search it, read pages.

Search results only help find text, like search_rules: a claim cites the record_id of
read_document_pages, whose full page text the verifier can check the claim against.
"""

import logging
import re

from src.config import ToolsConfig
from src.ingest.documents.classifiers.base import DOC_TYPES
from src.ingest.documents.index import DocumentFile, DocumentHit, DocumentLibrary
from src.mcp_server.errors import ToolInputError
from src.mcp_server.shaping import cut

# Solicitation numbers are letters and digits, e.g. 36C26124R0053
SOLICITATION = re.compile(r"^[A-Z0-9]{2,20}$")
SOURCE = "SAM.gov contract opportunity attachments (indexed)"

logger = logging.getLogger(__name__)


class DocumentService:
    def __init__(self, library: DocumentLibrary, config: ToolsConfig) -> None:
        self._library, self._config = library, config

    def list_documents(self, solicitation_number: str) -> dict:
        number = self._check_solicitation(solicitation_number)
        files = self._library.files(number)
        if not files:
            raise ToolInputError(self._not_indexed(number))
        return {
            "source": SOURCE,
            "solicitation_number": number,
            "files": [self._file(f) for f in files],
            "note": "Files with text_extracted false (scanned drawings, photos) are listed but "
                    "cannot be searched or read. Read pages with read_document_pages.",
        }

    def search(self, query: str, solicitation_number: str | None = None, doc_type: str | None = None) -> dict:
        query = " ".join(query.split())
        if not 2 <= len(query) <= 300:
            raise ToolInputError("query must be 2 to 300 characters.")
        number = self._check_solicitation(solicitation_number) if solicitation_number else None
        if doc_type and doc_type not in DOC_TYPES:
            raise ToolInputError(f"doc_type must be one of: {', '.join(DOC_TYPES)} (or omit it).")
        limit = self._config.document_search_results
        try:
            hits, mode = self._library.search(query, number, doc_type, limit), "hybrid (keyword + semantic)"
        except Exception as error:  # embeddings or the vector store failed: degrade, don't fail
            logger.warning("Hybrid document search failed (%s); using keyword search", error)
            hits, mode = self._library.search(query, number, doc_type, limit, mode="keyword"), "keyword only (fallback)"
        if not hits and number and number not in self._library.solicitations():
            raise ToolInputError(self._not_indexed(number))
        return {
            "source": SOURCE,
            "search_mode": mode,
            "solicitation_number": number or "all",
            "doc_type": doc_type or "all",
            "results": [self._hit(h) for h in hits],
            # No record_id on purpose: an excerpt cannot be cited, only the pages it came from
            "note": "Excerpts only help find text. Read the page with read_document_pages before relying on it.",
        }

    def read_pages(self, solicitation_number: str, file_name: str, first_page: int, last_page: int | None = None) -> dict:
        number = self._check_solicitation(solicitation_number)
        last_page = first_page if last_page is None else last_page
        most = self._config.document_max_pages
        if first_page < 1 or last_page < first_page:
            raise ToolInputError("first_page must be 1 or more, and last_page must not be before it.")
        if last_page - first_page + 1 > most:
            raise ToolInputError(f"Read at most {most} pages at a time.")
        found = self._library.file(number, file_name)
        if found is None:
            raise ToolInputError(
                f"No file named '{file_name}' is indexed for {number}. Use list_documents for exact names."
            )
        if not found.text_extracted:
            raise ToolInputError(
                f"'{file_name}' has no readable text (a scan, drawing or photo), so it cannot be read."
            )
        if first_page > found.pages:
            raise ToolInputError(f"'{file_name}' has {found.pages} pages.")
        last_page = min(last_page, found.pages)
        pages = self._library.pages(number, file_name, first_page, last_page)
        # Whole pages until the text budget runs out; the page that crosses it is cut
        budget, shown, cut_short = self._config.document_max_chars, [], False
        for page in pages:
            if budget <= 0:
                cut_short = True
                break
            if len(page.text) > budget:
                shown.append({"page": page.number, "text": cut(page.text, budget)})
                cut_short = True
                break
            shown.append({"page": page.number, "text": page.text})
            budget -= len(page.text)
        first, last = shown[0]["page"], shown[-1]["page"]  # pages 1..total always exist
        span = f"p{first}" if first == last else f"p{first}-{last}"
        return {
            "record_id": f"doc:{number}:{file_name}:{span}",
            "source": SOURCE,
            "solicitation_number": number,
            "file_name": file_name,
            "doc_type": found.doc_type,
            "posted_date": found.posted_date,
            "total_pages": found.pages,
            "pages": shown,
            "truncated": cut_short,  # the text budget ran out: read the rest in a later call
        }

    def _check_solicitation(self, value: str) -> str:
        number = value.strip().upper()
        if not SOLICITATION.match(number):
            raise ToolInputError("solicitation_number must be letters and digits, like 36C26124R0053.")
        return number

    def _not_indexed(self, number: str) -> str:
        indexed = self._library.solicitations()
        return (
            f"No documents are indexed for {number}. Documents are indexed for: "
            f"{', '.join(indexed) or 'none'}. Documents are filed by solicitation number, not "
            "contract number: if you were given a contract number, report in gaps that you need "
            "its solicitation number. Do not guess which package belongs to a contract."
        )

    @staticmethod
    def _file(f: DocumentFile) -> dict:
        return {
            "file_name": f.file_name, "doc_type": f.doc_type, "posted_date": f.posted_date,
            "pages": f.pages, "text_extracted": f.text_extracted,
        }

    def _hit(self, hit: DocumentHit) -> dict:
        return {
            "solicitation_number": hit.solicitation_number, "file_name": hit.file_name,
            "doc_type": hit.doc_type, "page": hit.page,
            "excerpt": cut(hit.text, self._config.document_excerpt_chars),
        }
