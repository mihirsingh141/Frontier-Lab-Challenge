"""The document MCP tools with a fake library or fake stores: no network, no OpenSearch."""

import pytest

from src.config import ToolsConfig
from src.ingest.documents.index import (
    DocumentFile, DocumentHit, DocumentLibrary, DocumentPage, HybridDocumentLibrary,
)
from src.mcp_server.errors import ToolInputError
from src.mcp_server.services.document_service import DocumentService
from src.utils.store.lexical_store import BaseLexicalStore
from src.utils.store.models import StoreHit
from src.utils.store.vector_store import BaseVectorStore


def doc_file(name, pages=3, extracted=True, doc_type="specification"):
    return DocumentFile("S1", name, doc_type, "decisions", "n1", "2024-05-31", pages, extracted)


class FakeLibrary(DocumentLibrary):
    def __init__(self, pages=None, fail_hybrid=False):
        self.file_list = [doc_file("spec.pdf"), doc_file("drawing.pdf", 0, False, "drawing")]
        self.page_text = pages or {1: "one", 2: "two", 3: "three"}
        self.fail_hybrid, self.search_calls = fail_hybrid, []

    def solicitations(self):
        return ["S1"]

    def files(self, solicitation_number):
        return self.file_list if solicitation_number == "S1" else []

    def file(self, solicitation_number, file_name):
        return next((f for f in self.files(solicitation_number) if f.file_name == file_name), None)

    def search(self, query, solicitation_number, doc_type, limit, mode="hybrid"):
        self.search_calls.append((query, solicitation_number, doc_type, limit, mode))
        if mode == "hybrid" and self.fail_hybrid:
            raise RuntimeError("embeddings down")
        return [DocumentHit("doc:S1:spec.pdf:p2:c0", "S1", "spec.pdf", "specification", 2, "x" * 900, 0.03)]

    def pages(self, solicitation_number, file_name, first, last):
        return [DocumentPage(n, self.page_text[n]) for n in range(first, last + 1) if n in self.page_text]


def service(library=None, **config):
    return DocumentService(library or FakeLibrary(), ToolsConfig(**config))


# ---- list_documents

def test_list_documents_shows_each_file_with_its_type_pages_and_readability():
    result = service().list_documents(" s1 ")  # trimmed and upper-cased
    assert result["solicitation_number"] == "S1"
    assert [(f["file_name"], f["pages"], f["text_extracted"]) for f in result["files"]] == [
        ("spec.pdf", 3, True), ("drawing.pdf", 0, False)]
    assert "record_id" not in result  # a file list is not something to cite


def test_a_package_that_is_not_indexed_names_the_ones_that_are():
    with pytest.raises(ToolInputError, match="No documents are indexed for S9.*S1"):
        service().list_documents("S9")


@pytest.mark.parametrize("bad", ["", "36C-261", "x" * 30, "S1; DROP"])
def test_solicitation_numbers_are_checked(bad):
    with pytest.raises(ToolInputError, match="letters and digits"):
        service().list_documents(bad)


# ---- search_documents

def test_search_returns_short_uncitable_excerpts_with_filters_passed_through():
    library = FakeLibrary()
    result = service(library, document_excerpt_chars=100).search("site  conditions", "s1", "amendment")
    assert library.search_calls[0] == ("site conditions", "S1", "amendment", 8, "hybrid")
    hit = result["results"][0]
    assert (hit["file_name"], hit["page"]) == ("spec.pdf", 2) and len(hit["excerpt"]) == 101  # cut, plus "…"
    assert "record_id" not in result and "record_id" not in hit
    assert result["search_mode"].startswith("hybrid")


def test_search_falls_back_to_keywords_when_the_semantic_half_fails():
    library = FakeLibrary(fail_hybrid=True)
    result = service(library).search("site conditions")
    assert result["search_mode"] == "keyword only (fallback)" and result["results"]
    assert library.search_calls[-1][-1] == "keyword"


@pytest.mark.parametrize("query, doc_type, message", [
    ("a", None, "2 to 300"), ("site", "contract", "doc_type must be one of"),
])
def test_search_checks_its_inputs(query, doc_type, message):
    with pytest.raises(ToolInputError, match=message):
        service().search(query, None, doc_type)


# ---- read_document_pages

def test_read_pages_returns_full_text_and_a_citable_record_id_for_the_range():
    result = service().read_pages("S1", "spec.pdf", 1, 2)
    assert result["record_id"] == "doc:S1:spec.pdf:p1-2"
    assert result["pages"] == [{"page": 1, "text": "one"}, {"page": 2, "text": "two"}]
    assert (result["total_pages"], result["truncated"]) == (3, False)
    assert service().read_pages("S1", "spec.pdf", 3)["record_id"] == "doc:S1:spec.pdf:p3"


def test_read_pages_past_the_end_stops_at_the_last_page():
    assert [p["page"] for p in service().read_pages("S1", "spec.pdf", 2, 6)["pages"]] == [2, 3]


def test_read_pages_stops_at_the_text_budget_and_says_so():
    library = FakeLibrary(pages={1: "a" * 8, 2: "b" * 8, 3: "c" * 8})
    result = service(library, document_max_chars=12).read_pages("S1", "spec.pdf", 1, 3)
    assert [p["page"] for p in result["pages"]] == [1, 2] and result["pages"][1]["text"] == "bbbb…"
    assert result["truncated"] and result["record_id"] == "doc:S1:spec.pdf:p1-2"


@pytest.mark.parametrize("file_name, first, last, message", [
    ("spec.pdf", 1, 9, "at most 5 pages"),
    ("spec.pdf", 0, None, "1 or more"),
    ("spec.pdf", 3, 2, "1 or more"),
    ("spec.pdf", 4, None, "has 3 pages"),
    ("missing.pdf", 1, None, "No file named"),
    ("drawing.pdf", 1, None, "no readable text"),
])
def test_read_pages_refuses_bad_requests_with_a_useful_message(file_name, first, last, message):
    with pytest.raises(ToolInputError, match=message):
        service().read_pages("S1", file_name, first, last)


# ---- HybridDocumentLibrary over fake stores

def chunk_hit(file_name, page, part, text, doc_type="specification", extracted=1):
    meta = {"solicitation_number": "S1", "file_name": file_name, "doc_type": doc_type, "page": page,
            "chunk": part, "text_extracted": extracted, "posted_date": "2024-05-31", "notice_id": "n1",
            "classified_by": "rules"}
    return StoreHit(f"doc:S1:{file_name}:p{page}:c{part}", 1.0, file_name, text, meta)


class MemoryLexical(BaseLexicalStore):
    """Filters and sorts like the real store, over a list in memory."""

    def __init__(self, hits):
        self.hits, self.search_filters = hits, []

    def _match(self, filters):
        return [h for h in self.hits if all(h.metadata.get(k) == v for k, v in (filters or {}).items())]

    def replace_all(self, documents): ...

    def count(self):
        return len(self.hits)

    def search(self, query, limit, filters=None):
        self.search_filters.append(filters)
        return self._match(filters)[:limit]

    def values(self, field, filters=None):
        return sorted({str(h.metadata[field]) for h in self._match(filters)})

    def fetch(self, filters, limit, sort=None):
        found = self._match(filters)
        if sort:
            found.sort(key=lambda h: h.metadata[sort.lstrip("-")], reverse=sort.startswith("-"))
        return found[:limit]


class NoVector(BaseVectorStore):
    def __init__(self):
        self.calls = 0

    def replace_all(self, documents): ...

    def count(self):
        return 0

    def search(self, vector, limit, filters=None):
        self.calls += 1
        return []


class Embedder:
    def embed_query(self, text):
        return [1.0]


def library_over(hits):
    lexical, vector = MemoryLexical(hits), NoVector()
    return HybridDocumentLibrary(lexical, vector, Embedder(), 60), lexical, vector


def test_library_rebuilds_pages_from_chunks_in_order():
    library, _, _ = library_over([chunk_hit("spec.pdf", 2, 1, "end"), chunk_hit("spec.pdf", 2, 0, "start"),
                                  chunk_hit("spec.pdf", 1, 0, "first")])
    assert [(p.number, p.text) for p in library.pages("S1", "spec.pdf", 1, 2)] == [(1, "first"), (2, "start\nend")]
    assert library.file("S1", "spec.pdf").pages == 2
    assert library.file("S1", "nope.pdf") is None


def test_library_search_never_returns_placeholders_and_keyword_mode_skips_vectors():
    library, lexical, vector = library_over([chunk_hit("spec.pdf", 1, 0, "text")])
    library.search("site", "S1", "specification", 5, mode="keyword")
    assert lexical.search_filters[-1] == {"text_extracted": 1, "solicitation_number": "S1", "doc_type": "specification"}
    assert vector.calls == 0
    library.search("site", None, None, 5)
    assert vector.calls == 1
