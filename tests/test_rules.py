import pytest

from src.agents.subagents import build_subagents
from src.config import ToolsConfig
from src.mcp_server.award_service import AwardService  # noqa: F401  (shared cache still imports)
from src.mcp_server.errors import ToolInputError
from src.mcp_server.rules_service import RulesService
from src.rules.source import RuleSource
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


def service(source=None, **config):
    return RulesService(source or FakeRules(), FakeCache(), ToolsConfig(**config))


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


def test_search_cleans_dedupes_and_is_not_citable():
    result = service().search("changes clause", "far")
    assert "record_id" not in result
    assert result["total_matches"] == 9
    assert result["results"] == [{
        "section": "52.243-4", "citation": "FAR 52.243-4", "heading": "Changes.",
        "excerpt": "insert the clause.",
    }]
    with pytest.raises(ToolInputError):
        service().search("x")
    with pytest.raises(ToolInputError):
        service().search("changes", "DFARS")


def test_each_analyst_gets_only_its_own_tools():
    from types import SimpleNamespace
    tools = [SimpleNamespace(name=n) for n in
             ["get_award", "get_award_transactions", "execute_sql", "search_rules", "get_rule"]]
    agents = {a["name"]: a for a in build_subagents(model=None, tools=tools, use_skills=True)}
    assert {t.name for t in agents["spending-analyst"]["tools"]} == {"get_award", "get_award_transactions", "execute_sql"}
    assert {t.name for t in agents["rules-analyst"]["tools"]} == {"search_rules", "get_rule"}
    assert agents["document-analyst"]["tools"] == []
    assert agents["rules-analyst"]["skills"] == ["/rules/"]
