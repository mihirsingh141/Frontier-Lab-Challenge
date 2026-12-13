import asyncio
import json
import os
import sys
from datetime import UTC, datetime, timedelta

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from src.config import ToolsConfig
from src.ingest.awards.source import AwardSource
from src.mcp_server.services.award_service import AwardService
from src.mcp_server.errors import ToolInputError
from src.mcp_server.services.sql_service import SqlService
from src.utils.http.json_client import ApiError
from src.utils.repository import CacheEntry, CacheRepository, ReadOnlySqlRepository, SqlRejected, SqlResult

ID = "CONT_AWD_36C77624C0113_3600_-NONE-_-NONE-"


class FakeSource(AwardSource):
    def __init__(self):
        self.down, self.calls = False, 0

    def search(self, scope):
        return []

    def resolve_piid(self, piid):
        return [ID] if piid == "36C77624C0113" else []

    def detail(self, award_id):
        self.calls += 1
        if self.down:
            raise ApiError("down")
        return {"generated_unique_award_id": award_id, "piid": "36C77624C0113",
                "description": "x" * 1000, "total_obligation": 10.0,
                "recipient": {"recipient_name": "ACME"}}

    def transactions(self, award_id):
        return [{"modification_number": str(i), "federal_action_obligation": 1.0} for i in range(300)]


class FakeCache(CacheRepository):
    def __init__(self):
        self.items = {}

    def get(self, key):
        return self.items.get(key)

    def put(self, key, payload):
        self.items[key] = CacheEntry(payload=payload, fetched_at=datetime.now(UTC))


def service(source=None, cache=None):
    return AwardService(source or FakeSource(), cache or FakeCache(), ToolsConfig())


def test_award_is_trimmed_and_carries_a_citation_id():
    result = service().get_award("36C77624C0113")
    assert result["record_id"] == f"usaspending:award:{ID}"
    assert result["vendor_name"] == "ACME" and len(result["description"]) < 400
    assert result["stale"] is False


def test_second_lookup_uses_the_cache():
    source = FakeSource()
    svc = service(source)
    svc.get_award("36C77624C0113"); svc.get_award("36C77624C0113")
    assert source.calls == 1


def test_expired_entry_is_refetched_and_stale_copy_served_when_api_is_down():
    source, cache = FakeSource(), FakeCache()
    svc = service(source, cache)
    svc.get_award(ID)
    old = cache.items[f"award:{ID}"]
    cache.items[f"award:{ID}"] = CacheEntry(payload=old.payload, fetched_at=old.fetched_at - timedelta(days=3))
    source.down = True
    assert svc.get_award(ID)["stale"] is True
    with pytest.raises(ApiError):  # nothing cached at all: the error surfaces
        service(source).get_award(ID)


def test_transactions_are_capped_but_total_is_complete():
    result = service().get_transactions(ID)
    assert result["returned"] == 200 and result["truncated"] and result["total_amount"] == 300.0


@pytest.mark.parametrize("bad", ["", "ab", "1; DROP TABLE x", "../etc/passwd", "NOPE123456"])
def test_bad_identifiers_are_rejected_with_a_message(bad):
    with pytest.raises(ToolInputError):
        service().get_award(bad)


class FakeSql(ReadOnlySqlRepository):
    def run(self, query, max_rows, timeout_seconds):
        if "boom" in query:
            raise SqlRejected('column "boom" does not exist')
        return SqlResult(["n"], [(1,)], False)


def test_sql_service_checks_start_and_wraps_results():
    svc = SqlService(FakeSql(), ToolsConfig())
    result = svc.execute("SELECT 1 AS n;")
    assert result["rows"] == [{"n": 1}] and result["record_id"].startswith("sql:")
    assert result["record_id"] == svc.execute("select   1 as n")["record_id"]
    for bad in ["DELETE FROM agent.awards", "", "x" * 5000]:
        with pytest.raises(ToolInputError):
            svc.execute(bad)
    with pytest.raises(ToolInputError, match="does not exist"):
        svc.execute("SELECT boom")


@pytest.mark.skipif(not os.getenv("TEST_POSTGRES"), reason="needs the database (TEST_POSTGRES=1)")
def test_real_subprocess_lists_and_calls_tools():
    async def go():
        params = StdioServerParameters(command=sys.executable, args=["-m", "src.mcp_server", "--domain", "spending"],
                                       env={**os.environ})
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            tools = {t.name: t for t in (await session.list_tools()).tools}
            assert set(tools) == {"get_award", "get_award_transactions", "execute_sql"}  # only its own domain
            assert all(t.annotations.readOnlyHint for t in tools.values())
            ok = await session.call_tool("execute_sql", {"query": "SELECT count(*) AS n FROM agent.awards"})
            bad = await session.call_tool("execute_sql", {"query": "DELETE FROM agent.awards"})
            return ok, bad
    ok, bad = asyncio.run(go())
    assert not ok.isError and json.loads(ok.content[0].text)["rows"][0]["n"] > 1000
    assert bad.isError


def test_each_server_registers_only_its_own_domains_tools():
    from mcp.server.fastmcp import FastMCP

    from src.mcp_server.server import register_document_tools, register_rules_tools, register_spending_tools

    async def names(register, *services):
        server = FastMCP("test")
        register(server, *services)
        return {t.name for t in await server.list_tools()}

    assert asyncio.run(names(register_spending_tools, None, None)) == {"get_award", "get_award_transactions", "execute_sql"}
    assert asyncio.run(names(register_rules_tools, None)) == {"search_rules", "get_rule"}
    assert asyncio.run(names(register_document_tools, None)) == {"list_documents", "search_documents", "read_document_pages"}


def test_the_client_and_the_server_agree_on_the_domains():
    from src.agents.mcp_tools import SERVERS as client_servers
    from src.agents.subagents import SERVERS_BY_AGENT
    from src.mcp_server.server import SERVERS as server_builders

    assert set(client_servers) == set(server_builders)
    assert {s for servers in SERVERS_BY_AGENT.values() for s in servers} <= set(server_builders)


def test_servers_receive_our_settings_from_the_environment_and_nothing_else(monkeypatch):
    from src.agents.mcp_tools import server_env

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("POSTGRES_HOST", "postgres")
    monkeypatch.setenv("SOMETHING_ELSE", "x")
    env = server_env()
    assert env["OPENAI_API_KEY"] == "test-key" and env["POSTGRES_HOST"] == "postgres"
    assert "SOMETHING_ELSE" not in env
