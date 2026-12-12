"""Evidence capture and the toolbox. The subprocess test needs the database (TEST_POSTGRES=1)."""

import asyncio
import os
from types import SimpleNamespace

import pytest

from src.agents.evidence import EvidenceRecorder, current_recorder
from src.agents.mcp_tools import McpToolbox, record_evidence


def result(text, error=False):
    return SimpleNamespace(isError=error, content=[SimpleNamespace(type="text", text=text)])


def call(text, error=False):
    async def handler(request):
        return result(text, error)
    return asyncio.run(record_evidence(None, handler))


def test_records_only_successful_results_that_have_a_record_id():
    recorder = EvidenceRecorder()
    token = current_recorder.set(recorder)
    try:
        call('{"record_id": "sql:1", "rows": []}')
        call("Error executing tool: nope", error=True)
        call('{"no_id": true}')
        call("not json")
    finally:
        current_recorder.reset(token)
    assert list(recorder.records) == ["sql:1"]


def test_no_recorder_running_means_nothing_is_stored_and_nothing_breaks():
    assert call('{"record_id": "sql:1"}').isError is False


@pytest.mark.skipif(not os.getenv("TEST_POSTGRES"), reason="needs the database (TEST_POSTGRES=1)")
def test_toolbox_tools_record_evidence_through_one_subprocess():
    async def go():
        recorder = EvidenceRecorder()
        token = current_recorder.set(recorder)
        try:
            async with McpToolbox() as box:
                assert {s: {t.name for t in ts} for s, ts in box.tools.items()} == {
                    "spending": {"get_award", "get_award_transactions", "execute_sql"},
                    "rules": {"search_rules", "get_rule"},
                    "documents": {"list_documents", "search_documents", "read_document_pages"},
                }
                tools = {t.name: t for t in box.tools["spending"]}
                await tools["execute_sql"].ainvoke({"query": "SELECT count(*) AS n FROM agent.awards"})
                await tools["execute_sql"].ainvoke({"query": "DELETE FROM agent.awards"})
        finally:
            current_recorder.reset(token)
        return recorder.records
    records = asyncio.run(go())
    assert len(records) == 1 and next(iter(records)).startswith("sql:")
