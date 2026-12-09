"""The read-only role and the cache, against a real database. Needs TEST_POSTGRES=1."""

import os

import pytest

from src.config import load_app_config, settings
from src.utils.repository import SqlRejected, create_backend

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_POSTGRES"), reason="set TEST_POSTGRES=1 with a database running"
)


@pytest.fixture(scope="module")
def backend():
    backend = create_backend(settings, load_app_config())
    backend.initialize()
    return backend


def run(backend, query, max_rows=50, timeout=5):
    return backend.read_only_sql().run(query, max_rows, timeout)


def test_can_read_the_agent_views(backend):
    result = run(backend, "SELECT count(*) AS n FROM agent.awards")
    assert result.columns == ["n"] and result.rows[0][0] > 0


@pytest.mark.parametrize("query", [
    "SELECT * FROM raw.awards",                 # untouched API responses
    "SELECT * FROM meta.ingest_runs",           # run bookkeeping
    "SELECT * FROM analytics.awards",           # all runs, not just current
    "SELECT * FROM cache.api_responses",
    "SELECT * FROM public.checkpoints",         # other users' chat state
])
def test_cannot_read_anything_outside_the_agent_schema(backend, query):
    with pytest.raises(SqlRejected, match="permission denied"):
        run(backend, query)


@pytest.mark.parametrize("query", [
    "DELETE FROM agent.awards",
    "UPDATE analytics.awards SET piid = 'x'",
    "DROP TABLE analytics.awards",
    "CREATE TABLE public.leak (x int)",
    "CREATE TABLE agent.leak (x int)",
    "SELECT * INTO public.leak FROM agent.awards",
    "WITH d AS (DELETE FROM analytics.awards RETURNING 1) SELECT * FROM d",
    "SET default_transaction_read_only = off; DELETE FROM analytics.awards",
    "COPY agent.awards TO '/tmp/leak.csv'",
])
def test_cannot_change_anything(backend, query):
    with pytest.raises(SqlRejected):
        run(backend, query)


def test_a_second_statement_is_refused(backend):
    with pytest.raises(SqlRejected, match="multiple commands"):
        run(backend, "SELECT 1; SELECT 2")


def test_percent_signs_in_queries_are_not_treated_as_parameters(backend):
    assert run(backend, "SELECT count(*) FROM agent.awards WHERE piid LIKE '36C%'").rows[0][0] > 0


def test_slow_queries_are_stopped(backend):
    with pytest.raises(SqlRejected, match="longer than 1s"):
        run(backend, "SELECT pg_sleep(10)", timeout=1)


def test_large_results_are_cut_and_flagged(backend):
    result = run(backend, "SELECT * FROM generate_series(1, 1000)", max_rows=10)
    assert len(result.rows) == 10 and result.truncated
    assert not run(backend, "SELECT * FROM generate_series(1, 3)", max_rows=10).truncated


def test_errors_are_short_and_usable(backend):
    with pytest.raises(SqlRejected, match='column "nope" does not exist'):
        run(backend, "SELECT nope FROM agent.awards")


def test_the_data_is_still_intact(backend):
    assert run(backend, "SELECT count(*) FROM agent.awards").rows[0][0] > 1000


def test_cache_round_trip_replaces_instead_of_appending(backend):
    cache, key = backend.cache(), f"test:{os.urandom(4).hex()}"
    assert cache.get(key) is None
    cache.put(key, {"v": 1})
    first = cache.get(key)
    cache.put(key, {"v": 2})
    second = cache.get(key)
    assert first.payload == {"v": 1} and second.payload == {"v": 2}
    assert second.fetched_at >= first.fetched_at
    with backend._database.connect() as db:  # clean up our test row
        db.execute("DELETE FROM cache.api_responses WHERE key = %s", (key,))
