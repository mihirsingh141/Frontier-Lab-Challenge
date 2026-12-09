import pytest

from src.agents.subagents import build_subagents
from src.config import ToolsConfig
from src.mcp_server.award_service import AwardService  # noqa: F401  (shared cache still imports)
from src.mcp_server.errors import ToolInputError
from src.mcp_server.rules_service import RulesService
from src.rules.index import RuleChunk, RuleHit, RuleIndex
from src.rules.indexer import RuleIndexer
from src.rules.parsing import chunk_text, sections_in_part
from src.rules.source import RuleSource
from src.utils.embeddings import Embedder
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

    def search(self, query, vector, rulebook, limit, mode="hybrid"):
        if self.fail:
            raise RuntimeError("index down")
        self.queries.append((query, rulebook))
        return [RuleHit("52.243-4", "FAR 52.243-4", "FAR", "Changes.", "x" * 1000, 1.0)]

    def count(self):
        return len(self.stored)

    def rulebooks(self):
        return self.books


class FakeEmbedder(Embedder):
    def embed_documents(self, texts):
        return [[float(len(t))] for t in texts]

    def embed_query(self, text):
        return [1.0]


def service(source=None, index=None, **config):
    return RulesService(source or FakeRules(), index or FakeIndex(), FakeEmbedder(), FakeCache(), ToolsConfig(**config))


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
    result = service(index=index).search("changes clause", "far")
    assert "record_id" not in result and result["search_mode"].startswith("hybrid")
    assert index.queries == [("changes clause", "FAR")]  # rulebook matched case-insensitively
    assert result["results"][0]["citation"] == "FAR 52.243-4" and len(result["results"][0]["excerpt"]) <= 301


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
        "excerpt": "insert the clause.",
    }]


def test_other_agencies_sections_are_accepted():
    for section in ["DFARS 252.236-7000", "252.236-7000", "552.236-1"]:
        with pytest.raises(ToolInputError, match="not found"):  # fake source only knows 52.243-4
            service().get_rule(section)


def test_chunking_keeps_paragraphs_together_and_bounds_size():
    text = "\n".join(f"paragraph {i} " + "x" * 40 for i in range(10))
    chunks = chunk_text(text, 150)
    assert "\n".join(chunks) == text and all(len(c) <= 150 for c in chunks)
    assert all(len(c) <= 200 for c in chunk_text("y" * 1000, 100))  # a lone huge paragraph is cut near the limit


def test_part_xml_gives_real_sections_only():
    sections = sections_in_part(FakeRules().part_xml("52", "2026-12-07"))
    assert [s.number for s in sections] == ["52.243-4"]  # the [Reserved] section is skipped
    assert sections[0].rulebook == "FAR" and sections[0].heading == "52.243-4 Changes."


def test_indexer_embeds_heading_with_text_and_survives_a_bad_part():
    from src.config import SearchConfig
    index = FakeIndex()
    count = RuleIndexer(FakeRules(), FakeEmbedder(), index, SearchConfig(chunk_chars=2000)).run()
    assert count == len(index.stored) == 1  # part 99 failed and was skipped
    chunk = index.stored[0]
    assert (chunk.citation, chunk.rulebook, chunk.part) == ("FAR 52.243-4", "FAR", "52")
    # the vector was made from "citation heading\ntext", so it is longer than the text alone
    assert chunk.embedding[0] > len(chunk.text)


def test_each_analyst_gets_only_its_own_tools():
    from types import SimpleNamespace
    tools = [SimpleNamespace(name=n) for n in
             ["get_award", "get_award_transactions", "execute_sql", "search_rules", "get_rule"]]
    agents = {a["name"]: a for a in build_subagents(model=None, tools=tools, use_skills=True)}
    assert {t.name for t in agents["spending-analyst"]["tools"]} == {"get_award", "get_award_transactions", "execute_sql"}
    assert {t.name for t in agents["rules-analyst"]["tools"]} == {"search_rules", "get_rule"}
    assert agents["document-analyst"]["tools"] == []
    assert agents["rules-analyst"]["skills"] == ["/rules/"]
