import pytest

from src.agents.subagents import build_subagents
from src.config import ToolsConfig
from src.mcp_server.services.award_service import AwardService  # noqa: F401  (shared cache still imports)
from src.mcp_server.errors import ToolInputError
from src.mcp_server.services.rules_service import RulesService
from src.ingest.rules.index import HybridRuleIndex, RuleChunk, RuleHit, RuleIndex
from src.utils.store.fusion import reciprocal_rank_fusion
from src.ingest.rules.indexer import RuleIndexer
from src.ingest.rules.parsing import sections_in_part
from src.ingest.rules.source import RuleSource
from src.config import AppConfig, RulesSearchConfig, Settings, load_app_config
from src.utils.chunker import create_chunker
from src.utils.embeddings import BaseEmbedder
from src.utils.store.lexical_store import BaseLexicalStore
from src.utils.store.models import Document, StoreHit, VectorDocument
from src.utils.store.vector_store import BaseVectorStore
from src.utils.http.json_client import ApiError
from tests.test_mcp_server import FakeCache

XML = """<?xml version="1.0" encoding="UTF-8"?>
<DIV8 N="52.243-4" TYPE="SECTION" hierarchy_metadata="{&quot;citation&quot;:&quot;48 CFR 52.243-4&quot;,&quot;alternate_reference&quot;:&quot;FAR 52.243-4&quot;}">
<HEAD>52.243-4 Changes.</HEAD>
<P>As prescribed in 43.205(d), insert the following clause.</P>
<EXTRACT>
<HD1>Changes (JUN 2007)
</HD1>
<P>(a) The Contracting Officer may make <I>changes</I> within the general scope.</P>
<P>(b) Notice is due within 30 days.</P></EXTRACT>
</DIV8>"""


class FakeRules(RuleSource):
    def __init__(self):
        self.xml_calls = 0
        self.down = False

    def latest_date(self):
        return "2026-12-07"

    def search(self, query, rulebook, as_of, limit):
        hit = {"hierarchy": {"section": "52.243-4"}, "headings": {"section": "<strong>Changes</strong>."},
               "full_text_excerpt": "insert the <strong>clause</strong>. <span cla"}
        return {"results": [hit, hit, {"hierarchy": {}, "headings": {}}], "meta": {"total_count": 9}}

    def section_xml(self, section, as_of):
        self.xml_calls += 1
        if self.down:
            raise ApiError("down", 503)
        if section != "52.243-4":
            raise ApiError("not found", 404)
        return XML

    def versions(self, section):
        return [{"date": "2017-01-01", "removed": False}, {"date": "2025-03-01", "removed": False}]

    def parts(self, as_of):
        return ["52", "99"]

    def part_xml(self, part, as_of):
        if part == "99":
            raise ApiError("boom", 500)
        return f"<DIV5 TYPE=\"PART\">{XML.split('?>', 1)[1]}<DIV8 N=\"52.000\" TYPE=\"SECTION\"><HEAD>52.000 [Reserved]</HEAD><P>x</P></DIV8></DIV5>"


class FakeIndex(RuleIndex):
    def __init__(self, fail=False, books=("FAR", "VAAR", "DFARS")):
        self.fail, self.books, self.stored, self.queries = fail, list(books), [], []

    def replace_all(self, chunks):
        self.stored = list(chunks)

    def search(self, query, rulebook, limit, mode="hybrid"):
        if self.fail:
            raise RuntimeError("index down")
        self.queries.append((query, rulebook))
        def hit(section, chunk, text):
            return RuleHit(section, f"FAR {section}", "FAR", "Changes.", text, 1.0, chunk)

        return [hit("52.243-4", 2, "later part"), hit("43.201", 0, "general"), hit("52.243-4", 0, "x" * 1000)]

    def count(self):
        return len(self.stored)

    def rulebooks(self):
        return self.books


class FakeEmbedder(BaseEmbedder):
    def __init__(self):
        pass

    def embed_documents(self, texts):
        return [[float(len(t))] for t in texts]

    def embed_query(self, text):
        return [1.0]


class FakeLexical(BaseLexicalStore):
    def __init__(self, hits=(), books=("FAR",)):
        self.hits, self.books, self.docs, self.calls = list(hits), books, [], []

    def replace_all(self, documents):
        self.docs = list(documents)

    def search(self, query, limit, filters=None):
        self.calls.append((query, limit, filters))
        return self.hits

    def count(self):
        return len(self.docs)

    def values(self, field, filters=None):
        return list(self.books)

    def fetch(self, filters, limit, sort=None):
        return []


class FakeVector(BaseVectorStore):
    def __init__(self, hits=()):
        self.hits, self.docs, self.calls = list(hits), [], []

    def replace_all(self, documents):
        self.docs = list(documents)

    def search(self, vector, limit, filters=None):
        self.calls.append((vector, limit, filters))
        return self.hits

    def count(self):
        return len(self.docs)


def store_hit(section, score, chunk=0):
    meta = {"section": section, "citation": f"FAR {section}", "rulebook": "FAR", "chunk": chunk}
    return StoreHit(f"{section}#{chunk}", score, f"{section} heading", "text", meta)


def service(source=None, index=None, **config):
    return RulesService(source or FakeRules(), index or FakeIndex(), FakeCache(), ToolsConfig(**config))


def test_section_text_is_one_line_per_paragraph_without_repeats():
    result = service().get_rule("FAR 52.243-4", "2024-07-18")
    assert result["record_id"] == "ecfr:52.243-4:2024-07-18"
    assert result["citation"] == "FAR 52.243-4" and result["heading"] == "52.243-4 Changes."
    assert result["text"].splitlines() == [
        "As prescribed in 43.205(d), insert the following clause.",
        "Changes (JUN 2007)",
        "(a) The Contracting Officer may make changes within the general scope.",
        "(b) Notice is due within 30 days.",
    ]
    assert result["version_effective_from"] == "2017-01-01"  # the 2025 version came later


def test_future_dates_are_moved_back_to_what_ecfr_has():
    assert service().get_rule("52.243-4", "2030-01-01")["as_of"] == "2026-12-07"
    assert service().get_rule("52.243-4")["as_of"] == "2026-12-07"


def test_long_sections_are_cut_and_flagged():
    result = service(rule_max_chars=50).get_rule("52.243-4")
    assert result["truncated"] and len(result["text"]) <= 51


@pytest.mark.parametrize("section", ["", "hello", "52", "99.1", "5000.1", "52.243-4; DROP", "../x"])
def test_bad_sections_are_rejected(section):
    with pytest.raises(ToolInputError):
        service().get_rule(section)


@pytest.mark.parametrize("as_of", ["yesterday", "2024-13-01", "1900-01-01"])
def test_bad_dates_are_rejected(as_of):
    with pytest.raises(ToolInputError):
        service().get_rule("52.243-4", as_of)


def test_unknown_section_gives_a_helpful_message_but_outages_surface_as_errors():
    with pytest.raises(ToolInputError, match="not found as of"):
        service().get_rule("52.999-9")
    source = FakeRules()
    source.down = True
    with pytest.raises(ApiError):
        service(source).get_rule("52.243-4")


def test_second_read_uses_the_cache():
    source = FakeRules()
    svc = service(source)
    svc.get_rule("52.243-4", "2024-07-18"); svc.get_rule("52.243-4", "2024-07-18")
    assert source.xml_calls == 1


def test_hybrid_search_shapes_results_and_cannot_be_cited():
    index = FakeIndex()
    result = service(index=index, rule_excerpt_chars=300).search("changes clause", "far")
    assert "record_id" not in result and result["search_mode"].startswith("hybrid")
    assert index.queries == [("changes clause", "FAR")]  # rulebook matched case-insensitively
    first, second = result["results"]
    assert (first["citation"], second["citation"]) == ("FAR 52.243-4", "FAR 43.201")  # best chunk's order
    # both kept, in reading order, each cut to the limit
    assert first["excerpts"][1] == "later part" and len(first["excerpts"][0]) == 301


def test_search_input_is_validated():
    with pytest.raises(ToolInputError):
        service().search("x")
    with pytest.raises(ToolInputError, match="rulebook must be one of"):
        service().search("changes", "NOPE")


def test_search_falls_back_to_ecfr_keyword_search_when_the_index_is_down():
    result = service(index=FakeIndex(fail=True)).search("changes clause", "FAR")
    assert result["search_mode"].startswith("keyword only")
    assert result["results"] == [{
        "section": "52.243-4", "citation": "FAR 52.243-4", "rulebook": "FAR", "heading": "Changes.",
        "excerpts": ["insert the clause."],
    }]


def test_other_agencies_sections_are_accepted():
    for section in ["DFARS 252.236-7000", "252.236-7000", "552.236-1"]:
        with pytest.raises(ToolInputError, match="not found"):  # fake source only knows 52.243-4
            service().get_rule(section)


def chunker_of(chunk_chars: int):
    raw = load_app_config().model_dump()
    raw["chunking"]["chunk_chars"] = chunk_chars
    return create_chunker(Settings(_env_file=None), AppConfig.model_validate(raw))


def test_chunking_keeps_paragraphs_together_and_bounds_size():
    text = "\n".join(f"paragraph {i} " + "x" * 40 for i in range(10))
    chunks = chunker_of(150).split(text)
    assert "\n".join(chunks) == text and all(len(c) <= 150 for c in chunks)
    assert all(len(c) <= 200 for c in chunker_of(100).split("y" * 1000))  # a lone huge paragraph is cut near the limit


def test_part_xml_gives_real_sections_only():
    sections = sections_in_part(FakeRules().part_xml("52", "2026-12-07"))
    assert [s.number for s in sections] == ["52.243-4"]  # the [Reserved] section is skipped
    assert sections[0].rulebook == "FAR" and sections[0].heading == "52.243-4 Changes."


def test_indexer_embeds_heading_with_text_and_survives_a_bad_part():
    index = FakeIndex()
    report = RuleIndexer(FakeRules(), chunker_of(2000), FakeEmbedder(), index, RulesSearchConfig()).run()
    assert report.chunks == len(index.stored) == 1
    assert report.parts_skipped == ["99"]  # failed and was skipped
    chunk = index.stored[0]
    assert (chunk.citation, chunk.rulebook, chunk.part) == ("FAR 52.243-4", "FAR", "52")
    # the vector was made from "citation heading\ntext", so it is longer than the text alone
    assert chunk.embedding[0] > len(chunk.text)


def test_each_analyst_gets_only_its_own_tools():
    from types import SimpleNamespace
    def named(*names):
        return [SimpleNamespace(name=n) for n in names]

    tools = {
        "spending": named("get_award", "get_award_transactions", "execute_sql"),
        "rules": named("search_rules", "get_rule"),
        "documents": named("list_documents", "search_documents", "read_document_pages"),
    }
    agents = {a["name"]: a for a in build_subagents(model=None, tools=tools, use_skills=True)}
    assert {t.name for t in agents["spending-analyst"]["tools"]} == {"get_award", "get_award_transactions", "execute_sql"}
    assert {t.name for t in agents["rules-analyst"]["tools"]} == {"search_rules", "get_rule"}
    assert {t.name for t in agents["document-analyst"]["tools"]} == {
        "list_documents", "search_documents", "read_document_pages"}
    assert agents["rules-analyst"]["skills"] == ["/rules/"]
    assert agents["document-analyst"]["skills"] == ["/documents/"]
    from src.models import AnalystReport
    assert all(a["response_format"] is AnalystReport for a in agents.values())


def test_rrf_scores_by_position_and_ignores_raw_scores():
    keyword = [store_hit("a", 900.0), store_hit("b", 2.0)]   # raw scores on very different scales
    vector = [store_hit("b", 0.9), store_hit("c", 0.5)]
    ranked = {h.id: round(score, 5) for h, score in reciprocal_rank_fusion([keyword, vector], k=60)}
    assert ranked == {"a#0": round(1 / 61, 5), "b#0": round(1 / 62 + 1 / 61, 5), "c#0": round(1 / 62, 5)}
    # b is ranked by both lists, so it beats a, which only one list loves
    assert [h.id for h, _ in reciprocal_rank_fusion([keyword, vector], k=60)] == ["b#0", "a#0", "c#0"]


def test_rrf_handles_empty_lists_and_single_lists():
    assert reciprocal_rank_fusion([[], []], k=60) == []
    only = reciprocal_rank_fusion([[store_hit("a", 3.0), store_hit("b", 3.0)], []], k=60)
    assert [h.id for h, _ in only] == ["a#0", "b#0"]  # equal raw scores: the list's own order decides


def test_hybrid_index_filters_both_stores_and_keeps_several_chunks_of_a_section():
    lexical = FakeLexical([store_hit("52.1", 5.0, 0), store_hit("52.1", 4.0, 1), store_hit("52.2", 1.0)])
    vector = FakeVector([store_hit("52.2", 0.9)])
    index = HybridRuleIndex(lexical, vector, FakeEmbedder(), RulesSearchConfig())
    hits = index.search("notice", "FAR", 5)
    assert [(h.section, h.chunk) for h in hits] == [("52.2", 0), ("52.1", 0), ("52.1", 1)]
    assert lexical.calls[0][2] == {"rulebook": "FAR"} and vector.calls[0][2] == {"rulebook": "FAR"}
    assert vector.calls[0][0] == [1.0]  # the query was embedded
    assert index.search("notice", None, 5, mode="keyword") and len(vector.calls) == 1  # vector store not touched
    assert [h.section for h in index.search("notice", "FAR", 1)] == ["52.2"]  # the limit counts sections
    assert index.rulebooks() == ["FAR"]


def test_one_section_gets_at_most_three_chunks():
    lexical = FakeLexical([store_hit("52.1", 5.0 - n, n) for n in range(5)] + [store_hit("52.2", 0.1)])
    index = HybridRuleIndex(lexical, FakeVector([]), FakeEmbedder(), RulesSearchConfig())
    hits = index.search("notice", None, 8, mode="keyword")
    assert [(h.section, h.chunk) for h in hits] == [("52.1", 0), ("52.1", 1), ("52.1", 2), ("52.2", 0)]


def test_hybrid_index_writes_the_same_chunks_to_both_stores():
    lexical, vector = FakeLexical(), FakeVector()
    index = HybridRuleIndex(lexical, vector, FakeEmbedder(), RulesSearchConfig())
    index.replace_all([RuleChunk("52.1", "FAR 52.1", "FAR", "52", "Heading", "Body", 0, [0.5, 0.25])])
    assert isinstance(vector.docs[0], VectorDocument) and vector.docs[0].vector == [0.5, 0.25]
    assert lexical.docs[0] == Document("52.1#0", "Heading", "Body", lexical.docs[0].metadata)
    assert lexical.docs[0].metadata["rulebook"] == "FAR" and vector.docs[0].id == lexical.docs[0].id


def test_a_part_that_cannot_be_embedded_is_skipped() -> None:
    class Failing(FakeEmbedder):
        def embed_documents(self, texts):
            raise RuntimeError("embedding service down")

    index = FakeIndex()
    report = RuleIndexer(FakeRules(), chunker_of(2000), Failing(), index, RulesSearchConfig()).run()
    assert report.parts_skipped == ["52", "99"] and index.stored == []
