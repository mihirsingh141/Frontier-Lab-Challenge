"""The real repository and SQL. Needs Postgres running: TEST_POSTGRES=1."""

import os

import psycopg
import pytest

from src.config import load_app_config, settings
from src.ingest.awards.models import IngestScope
from src.ingest.awards.service import IngestService
from src.ingest.awards.source import AwardSource
from src.utils.http.json_client import ApiError
from src.utils.repository import create_backend
from src.utils.repository.postgres_database import postgres_conninfo

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_POSTGRES"), reason="set TEST_POSTGRES=1 with a database running"
)


class FlakySource(AwardSource):
    """a1 fails once at the transactions step, a2 never works."""

    def __init__(self):
        self.a1_failed = False

    def search(self, scope):
        return [{"generated_internal_id": f"a{i}"} for i in range(3)]

    def resolve_piid(self, piid):
        return [piid]

    def detail(self, award_id):
        if award_id == "a2":
            raise ApiError("always down")
        return {"piid": award_id, "date_signed": "2024-01-01"}

    def transactions(self, award_id):
        if award_id == "a1" and not self.a1_failed:
            self.a1_failed = True
            raise ApiError("blip")
        return [{"id": f"{award_id}-0", "modification_number": "0", "action_date": "2024-01-01",
                 "action_type_description": None, "federal_action_obligation": 100.0}]


def test_status_table_failures_and_publish():
    config = load_app_config()
    conninfo = postgres_conninfo(settings, config)
    repository = create_backend(settings, config).ingest()
    dataset = f"itest_{os.urandom(3).hex()}"
    service = IngestService(FlakySource(), repository, workers=2, retry_rounds=1, sleep=lambda _: None)
    run_id = service.start(IngestScope(dataset=dataset))
    try:
        service.run(run_id)
        run = service.status(run_id)

        # a0 done first time, a1 done on the retry round, a2 still failing
        assert (run.status, run.awards_found, run.awards_loaded, run.awards_failed) == ("failed", 3, 2, 1)
        failure = run.failures[0]
        assert (failure.award_id, failure.stage, failure.attempts) == ("a2", "detail", 2)
        assert "always down" in failure.error

        with psycopg.connect(conninfo) as db:
            attempts = dict(db.execute(
                "SELECT award_id, attempts FROM meta.ingest_awards WHERE run_id = %s", (run_id,)
            ).fetchall())
            assert attempts == {"a0": 1, "a1": 2, "a2": 2}
            assert db.execute("SELECT count(*) FROM analytics.awards WHERE run_id = %s", (run_id,)).fetchone()[0] == 0
    finally:
        with psycopg.connect(conninfo) as db:
            for table in ("analytics.transactions", "analytics.awards", "raw.awards", "meta.ingest_awards"):
                db.execute(f"DELETE FROM {table} WHERE run_id = %s", (run_id,))
            db.execute("DELETE FROM meta.ingest_runs WHERE run_id = %s", (run_id,))


class OneAwardSource(AwardSource):
    """One award, under the given solicitation."""

    def __init__(self, solicitation: str):
        self.solicitation = solicitation

    def search(self, scope):
        return [{"generated_internal_id": f"award-{self.solicitation}"}]

    def resolve_piid(self, piid):
        return [piid]

    def detail(self, award_id):
        return {"piid": award_id, "date_signed": "2024-01-01",
                "latest_transaction_contract_data": {"solicitation_identifier": self.solicitation}}

    def transactions(self, award_id):
        return []


def test_solicitations_come_from_the_latest_run_of_every_dataset():
    config = load_app_config()
    backend = create_backend(settings, config)
    repository = backend.ingest()
    tag = os.urandom(3).hex().upper()
    numbers, runs = [f"ITEST{tag}A", f"ITEST{tag}B"], []
    try:
        for index, number in enumerate(numbers):
            service = IngestService(OneAwardSource(number), repository, workers=1, sleep=lambda _: None)
            runs.append(service.start(IngestScope(dataset=f"itest_{tag.lower()}_{index}")))
            service.run(runs[-1])
        found = backend.solicitations().solicitations(limit=10, only=numbers)
        assert [s.solicitation_number for s in found] == numbers  # not only the newer dataset's
    finally:
        with psycopg.connect(postgres_conninfo(settings, config)) as db:
            for run_id in runs:
                for table in ("analytics.transactions", "analytics.awards", "raw.awards",
                              "meta.ingest_awards", "meta.ingest_runs"):
                    db.execute(f"DELETE FROM {table} WHERE run_id = %s", (run_id,))
