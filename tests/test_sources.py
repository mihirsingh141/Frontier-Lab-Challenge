"""Readable sources: built by code from what the tools returned, never from the model."""

import json

from src.agents.sources import describe, number_sources
from src.models import Citation, Finding

AWARD_ID = "CONT_AWD_36C24424C0031_3600_-NONE-_-NONE-"


def finding(*record_ids):
    return Finding(claim="c", citations=[Citation(source="s", record_id=r) for r in record_ids])


def test_award_record_names_the_contract_and_vendor_and_keeps_its_link():
    record = {"piid": "36C24424C0031", "vendor_name": "RBVETCO, LLC",
              "source_url": f"https://www.usaspending.gov/award/{AWARD_ID}"}
    source = describe(1, f"usaspending:award:{AWARD_ID}", json.dumps(record))
    assert (source.kind, source.label) == ("award", "Award 36C24424C0031 · RBVETCO, LLC")
    assert source.url.startswith("https://www.usaspending.gov/award/")


def test_modification_history_reads_the_contract_number_from_the_id():
    source = describe(2, f"usaspending:transactions:{AWARD_ID}", json.dumps({"transaction_count": 9}))
    assert source.label == "Modification history of contract 36C24424C0031"
    assert source.detail == "USAspending transaction history, 9 actions"


def test_query_rule_and_document_records():
    query = describe(1, "sql:ab12", json.dumps({"query": "SELECT avg(growth) FROM agent.award_growth"}))
    assert (query.kind, query.detail) == ("query", "SELECT avg(growth) FROM agent.award_growth")
    assert query.label == "Query on the VA construction award baseline"
    rule = describe(2, "ecfr:52.243-4:2024-07-18", json.dumps({
        "citation": "FAR 52.243-4", "heading": "Changes.", "as_of": "2024-07-18",
        "source_url": "https://www.ecfr.gov/on/2024-07-18/title-48/section-52.243-4"}))
    assert (rule.label, rule.detail) == ("FAR 52.243-4 Changes.", "eCFR, as in force on 2024-07-18")
    doc = describe(3, "doc:36C26124R0053:SOW.pdf:p3-5", json.dumps({
        "solicitation_number": "36C26124R0053", "file_name": "SOW.pdf", "doc_type": "specification",
        "pages": [{"page": 3}, {"page": 4}, {"page": 5}]}))
    assert doc.label == "SOW.pdf, pages 3–5"
    assert doc.detail == "Solicitation 36C26124R0053 bid document (specification), from SAM.gov"


def test_links_to_other_sites_are_dropped_and_unknown_records_still_show():
    record = {"vendor_name": "X", "source_url": "https://evil.example/phish"}
    assert describe(1, f"usaspending:award:{AWARD_ID}", json.dumps(record)).url == ""
    unknown = describe(1, "something:else", "not json")
    assert (unknown.kind, unknown.label) == ("other", "something:else")


def test_sources_are_numbered_once_in_order_of_first_citation():
    sources = number_sources([finding("b", "a"), finding("a"), finding("c")], {})
    assert [(s.number, s.record_id) for s in sources] == [(1, "b"), (2, "a"), (3, "c")]


def test_query_label_names_the_contracts_it_returned():
    rows = [{"piid": f"36C0000000{i}", "total": i} for i in range(7)]
    label = describe(1, "sql:x", json.dumps({"query": "SELECT ...", "rows": rows})).label
    assert label == ("Query on the VA construction award baseline: 36C00000000, 36C00000001, "
                     "36C00000002, 36C00000003, 36C00000004 and 2 more")
    counted = describe(1, "sql:y", json.dumps({"rows": [{"n": 1319}]})).label
    assert counted == "Query on the VA construction award baseline (1 row)"
