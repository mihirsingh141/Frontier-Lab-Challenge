"""The document index on real OpenSearch with scratch indices. Needs TEST_OPENSEARCH=1."""

import os
from array import array

import pytest

from src.config import AppConfig, Settings, load_app_config
from src.ingest.documents.index import HybridDocumentIndex, HybridDocumentLibrary
from src.ingest.documents.models import DocumentChunk
from src.utils.store.lexical_store import create_lexical_store
from src.utils.store.vector_store import create_vector_store

pytestmark = pytest.mark.skipif(not os.getenv("TEST_OPENSEARCH"), reason="set TEST_OPENSEARCH=1")


def chunk(solicitation, file_name, doc_type, text, vector, extracted=True, page=1, part=0):
    return DocumentChunk(solicitation, "n1", "2023-08-15", file_name, doc_type, "rules", page, part, text, extracted, array("f", vector))


def test_solicitation_and_type_filters_work_in_both_stores_on_scratch_indices():
    tag = os.urandom(3).hex()
    raw = load_app_config().model_dump()
    raw["embeddings"]["dimensions"] = 3
    config = AppConfig.model_validate(raw)
    lexical = create_lexical_store(Settings(_env_file=None), config, f"docs-lex-test-{tag}")
    vector = create_vector_store(Settings(_env_file=None), config, f"docs-vec-test-{tag}")
    try:
        HybridDocumentIndex(lexical, vector).replace_all([
            chunk("S1", "spec.pdf", "specification", "Notify the officer of differing site conditions.", [1, 0, 0]),
            chunk("S1", "amend 0001.docx", "amendment", "Offers are now due June 8.", [0, 1, 0]),
            chunk("S2", "spec.pdf", "specification", "Notify the officer before disturbing site conditions.", [1, 0.1, 0]),
            chunk("S2", "drawing.pdf", "drawing", "drawing.pdf is a drawing file. Its text was not extracted.", [0, 0, 1], False),
        ])
        assert lexical.count() == vector.count() == 4
        assert {h.metadata["solicitation_number"] for h in lexical.search("site conditions", 10)} == {"S1", "S2"}
        only_s1 = lexical.search("site conditions", 10, {"solicitation_number": "S1"})
        assert [h.id for h in only_s1] == ["doc:S1:spec.pdf:p1:c0"]
        near = vector.search([1, 0, 0], 10, {"solicitation_number": "S2", "doc_type": "specification"})
        assert [h.id for h in near] == ["doc:S2:spec.pdf:p1:c0"]
        placeholders = lexical.search("drawing", 10, {"text_extracted": 0})  # numeric metadata filters too
        assert [h.metadata["file_name"] for h in placeholders] == ["drawing.pdf"]
        assert lexical.values("doc_type") == ["amendment", "drawing", "specification"]
    finally:
        for store in (lexical, vector):
            store._client.indices.delete(index=f"{store._alias}*", ignore=[404])


class OneVectorEmbedder:
    def embed_query(self, text):
        return [1.0, 0.0, 0.0]


def test_library_lists_files_reads_pages_and_skips_placeholders_on_scratch_indices():
    tag = os.urandom(3).hex()
    raw = load_app_config().model_dump()
    raw["embeddings"]["dimensions"] = 3
    config = AppConfig.model_validate(raw)
    lexical = create_lexical_store(Settings(_env_file=None), config, f"docs-lex-test-{tag}")
    vector = create_vector_store(Settings(_env_file=None), config, f"docs-vec-test-{tag}")
    try:
        HybridDocumentIndex(lexical, vector).replace_all([
            chunk("S1", "spec.pdf", "specification", "second half", [1, 0, 0], page=2, part=1),
            chunk("S1", "spec.pdf", "specification", "Page two begins", [1, 0, 0], page=2, part=0),
            chunk("S1", "spec.pdf", "specification", "Site conditions on page one", [1, 0, 0], page=1),
            chunk("S1", "drawing.pdf", "drawing", "drawing.pdf: site conditions, no text", [1, 0, 0], False, page=0),
            chunk("S2", "other.pdf", "other", "site conditions elsewhere", [1, 0, 0]),
        ])
        library = HybridDocumentLibrary(lexical, vector, OneVectorEmbedder(), 60)
        assert library.solicitations() == ["S1", "S2"]
        files = {f.file_name: f for f in library.files("S1")}
        assert (files["spec.pdf"].pages, files["spec.pdf"].text_extracted) == (2, True)
        assert (files["drawing.pdf"].pages, files["drawing.pdf"].text_extracted) == (0, False)
        pages = library.pages("S1", "spec.pdf", 1, 3)
        assert [(p.number, p.text) for p in pages] == [(1, "Site conditions on page one"), (2, "Page two begins\nsecond half")]
        hits = library.search("site conditions", "S1", None, 5)
        assert {h.file_name for h in hits} == {"spec.pdf"}  # the placeholder is never a result
    finally:
        for store in (lexical, vector):
            store._client.indices.delete(index=f"{store._alias}*", ignore=[404])
