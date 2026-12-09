"""The MCP server: three read-only tools, run as a subprocess by the agent's MCP client.

Tool descriptions are what the model reads to choose a tool, so they say what each
returns and when to prefer it.
"""

import logging
import sys

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from src.config import AppConfig, Settings, load_app_config, settings
from src.ingest.awards.source import USAspendingSource
from src.mcp_server.services.award_service import AwardService
from src.mcp_server.errors import ToolInputError
from src.mcp_server.services.rules_service import RulesService
from src.mcp_server.services.sql_service import SqlService
from src.ingest.rules.index import HybridRuleIndex
from src.ingest.rules.source import EcfrSource
from src.utils.embeddings import create_embedder
from src.utils.http.json_client import ApiError, JsonApiClient
from src.utils.http.rate_limiter import RateLimiter
from src.utils.repository import create_backend
from src.utils.store.lexical_store import create_lexical_store
from src.utils.store.vector_store import create_vector_store

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=True)


def build_server(awards: AwardService, sql: SqlService, rules: RulesService) -> FastMCP:
    """Services are passed in (not built here) so tests can use fakes."""
    server = FastMCP("contract-review")

    def guarded(call):
        # Errors become short messages the model can act on, never stack traces
        try:
            return call()
        except ToolInputError as error:
            raise ValueError(str(error)) from error
        except ApiError as error:
            raise ValueError(f"The data source is unavailable right now ({error}). Try again later.") from error

    @server.tool(annotations=READ_ONLY)
    def get_award(award_id: str) -> dict:
        """Get the key facts of one federal contract award: vendor, dates, obligated amount,
        ceiling (base and all options), competition, offers received, set-aside and awarding office.
        award_id is a contract number such as 36C77624C0113 or a USAspending ID (CONT_AWD_...).
        Data comes from the live USAspending API (cached up to 24h; see data_as_of and stale).
        Cite the returned record_id for any claim from this result."""
        return guarded(lambda: awards.get_award(award_id))

    @server.tool(annotations=READ_ONLY)
    def get_award_transactions(award_id: str) -> dict:
        """Get the modification history of one contract award: each change with date, type and
        dollar amount, plus the total. Use it to see how and when the contract value grew.
        modification_number 0 is the original award. Same award_id forms as get_award.
        Cite the returned record_id for any claim from this result."""
        return guarded(lambda: awards.get_transactions(award_id))

    @server.tool(annotations=READ_ONLY)
    def execute_sql(query: str) -> dict:
        """Run one read-only SELECT against the baseline database of VA construction contracts
        (about 1,300 awards from USAspending) to compare an award with its peers.
        Views: agent.awards, agent.transactions, agent.award_growth, agent.baseline_runs.
        Start with: SELECT table_name, column_name, data_type FROM information_schema.columns
        WHERE table_schema = 'agent' to see the columns. Results are capped at 50 rows; use
        aggregates (percentile_cont, count, avg) rather than listing rows. Growth should be
        compared within a similar size band. Cite the returned record_id for any claim."""
        return guarded(lambda: sql.execute(query))

    @server.tool(annotations=READ_ONLY)
    def search_rules(query: str, rulebook: str | None = None) -> dict:
        """Find sections of the federal acquisition regulations (Title 48) that match a question
        or keywords, using keyword and semantic search together. Describe what you are looking
        for in plain words, for example "contractor notice when site conditions differ".
        rulebook narrows the search to one set of rules: FAR (government-wide), VAAR (Veterans
        Affairs), DFARS (Defense), GSAR (General Services) and so on; omit it to search all.
        Returns section numbers, headings and short excerpts, to find sections only. These
        results cannot be cited: read the section with get_rule first."""
        return guarded(lambda: rules.search(query, rulebook))

    @server.tool(annotations=READ_ONLY)
    def get_rule(section: str, as_of: str | None = None) -> dict:
        """Read the full text of one acquisition regulation section, such as 52.243-4 (FAR
        Changes clause), 852.236-71 (VAAR) or 252.236-7000 (DFARS), as it read on a date. as_of is a date like 2024-07-18, normally the
        contract's signing date; omit for today. Long sections are cut (see truncated).
        Cite the returned record_id for any claim about what the regulation says."""
        return guarded(lambda: rules.get_rule(section, as_of))

    return server


def build_default_server(app_settings: Settings, config: AppConfig) -> FastMCP:
    options = config.ingestion
    api = JsonApiClient(
        httpx.Client(base_url=options.base_url, timeout=options.timeout_seconds),
        RateLimiter(options.requests_per_second),
        options.max_retries,
    )
    backend = create_backend(app_settings, config)
    backend.initialize()
    awards = AwardService(USAspendingSource(api), backend.cache(), config.tools)
    sql = SqlService(backend.read_only_sql(), config.tools)
    ecfr = JsonApiClient(
        httpx.Client(base_url=config.tools.ecfr_base_url, timeout=options.timeout_seconds),
        RateLimiter(options.requests_per_second),
        options.max_retries,
    )
    index = HybridRuleIndex(
        create_lexical_store(app_settings, config), create_vector_store(app_settings, config),
        create_embedder(app_settings, config), config.rules_search,
    )
    rules = RulesService(EcfrSource(ecfr), index, backend.cache(), config.tools)
    return build_server(awards, sql, rules)


def main() -> None:
    # stdout carries the MCP protocol, so logs must go to stderr
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    build_default_server(settings, load_app_config()).run()  # stdio transport
