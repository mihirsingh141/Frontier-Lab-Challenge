"""Ingestion without network or database: fakes for the API and storage."""

import httpx
import pytest

from src.ingest.awards.build_awards import main
from src.config import IngestionConfig
from src.ingest.awards.models import AwardsReport
from src.utils.repository import IngestRepository, RunInProgress
from src.ingest.awards.indexer import AwardsIndexer
from src.ingest.awards.source import AwardSource, USAspendingSource
from src.utils.http.json_client import ApiError, JsonApiClient
from src.utils.http.rate_limiter import RateLimiter


def api_client(handler, retries=3, sleeps=None):
    client = httpx.Client(base_url="https://x.test", transport=httpx.MockTransport(handler))
    record = sleeps.append if sleeps is not None else (lambda _: None)
    return JsonApiClient(client, RateLimiter(10_000), retries, sleep=record)


def test_retries_then_succeeds_and_honours_retry_after():
    replies = iter([
        httpx.Response(429, headers={"Retry-After": "7"}),
        httpx.Response(503),
        httpx.Response(200, json={"ok": True}),
    ])
    sleeps = []
    assert api_client(lambda r: next(replies), sleeps=sleeps).request("GET", "/a") == {"ok": True}
    assert sleeps[0] == 7 and 1 <= sleeps[1] <= 2  # server's value, then backoff with jitter


def test_gives_up_after_max_retries():
    with pytest.raises(ApiError, match="after 3 attempts"):
        api_client(lambda r: httpx.Response(500), retries=2).request("GET", "/a")


def test_bad_request_is_not_retried():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(422)

    with pytest.raises(ApiError, match="422"):
        api_client(handler).request("GET", "/a")
    assert len(calls) == 1


def test_rate_limiter_spaces_requests():
    now, slept = [100.0], []
    limiter = RateLimiter(4, clock=lambda: now[0], sleep=slept.append)
    for _ in range(3):
        limiter.wait()
    assert slept == [0.25, 0.5]


def search_handler(bodies):
    def handler(request):
        import json

        body = json.loads(request.content)
        bodies.append(body)
        number = body["page"]
        return httpx.Response(200, json={
            "results": [{"generated_internal_id": f"award-{number}"}],
            "page_metadata": {
                "hasNext": number < 3,
                "last_record_unique_id": number,
                "last_record_sort_value": f"s{number}",
            },
        })

    return handler


def test_search_follows_the_cursor():
    bodies = []
    awards = USAspendingSource(api_client(search_handler(bodies))).search(IngestionConfig())
    assert [a["generated_internal_id"] for a in awards] == ["award-1", "award-2", "award-3"]
    assert "last_record_unique_id" not in bodies[0]
    assert bodies[2]["last_record_unique_id"] == 2


def test_search_asks_for_what_the_config_names():
    bodies = []
    source = USAspendingSource(api_client(search_handler(bodies)))
    source.search(IngestionConfig(agency="Department of Energy", award_type_codes=["C"], start_date="2023-10-01"))
    filters = bodies[0]["filters"]
    assert filters["award_type_codes"] == ["C"] and filters["agencies"][0]["name"] == "Department of Energy"
    assert filters["time_period"][0]["start_date"] == "2023-10-01" and "naics_codes" not in filters


@pytest.mark.parametrize("bad", [
    {"dataset": "Bad Name"},
    {"award_type_codes": ["Z"]},
    {"start_date": "2024-01-01", "end_date": "2023-01-01"},
])
def test_ingestion_config_validation(bad):
    with pytest.raises(ValueError):
        IngestionConfig(**bad)


class FakeSource(AwardSource):
    """`broken` maps award -> how many calls fail before it works (None = never works)."""

    def __init__(self, count=5, broken=None, fail_transactions=False):
        self.count, self.broken, self.fail_transactions = count, dict(broken or {}), fail_transactions
        self.calls = []

    def search(self, options):
        return [{"generated_internal_id": f"a{i}"} for i in range(self.count)]

    def resolve_piid(self, piid):
        return [piid]

    def detail(self, award_id):
        self.calls.append(award_id)
        left = self.broken.get(award_id, 0)
        if left is None or left > 0:
            if left:
                self.broken[award_id] = left - 1
            raise ApiError("detail down")
        return {"id": award_id}

    def transactions(self, award_id):
        if self.fail_transactions:
            raise ApiError("transactions down")
        return []


class FakeRepository(IngestRepository):
    def __init__(self):
        self.status = {}  # award -> pending / done / failed
        self.attempts, self.errors, self.workers = {}, {}, {}
        self.published, self.failure, self.running, self.run_status = False, None, False, "running"

    def create_run(self, options):
        if self.running:
            raise RunInProgress("Another ingestion is already running.")
        self.running = True
        return 1

    def get_run(self, run_id):
        status = "failed" if self.failure else self.run_status
        return AwardsReport(run_id=1, dataset="va", status=status)

    def register_awards(self, run_id, award_ids):
        for award_id in award_ids:
            self.status.setdefault(award_id, "pending")

    def unfinished_award_ids(self, run_id):
        return sorted(a for a, s in self.status.items() if s != "done")

    def save_award(self, run_id, result):
        self.status[result.award_id] = "done"
        self.attempts[result.award_id] = self.attempts.get(result.award_id, 0) + 1
        self.workers[result.award_id] = result.worker

    def record_failure(self, run_id, result):
        self.status[result.award_id] = "failed"
        self.attempts[result.award_id] = self.attempts.get(result.award_id, 0) + 1
        self.errors[result.award_id] = (result.stage, result.error)

    def publish(self, run_id):
        self.published, self.run_status = True, "succeeded"

    def fail(self, run_id, error):
        self.failure = error


def make_indexer(source, repository, rounds=3):
    pauses = []
    indexer = AwardsIndexer(source, repository, IngestionConfig(workers=3, award_retry_rounds=rounds), sleep=pauses.append)
    return indexer, pauses


def test_complete_run_is_published_and_records_the_worker():
    repository = FakeRepository()
    indexer, pauses = make_indexer(FakeSource(), repository)
    indexer.run()

    assert repository.published and set(repository.status.values()) == {"done"}
    assert all(w.startswith("ingest") for w in repository.workers.values())
    assert pauses == []  # nothing failed, so no retry rounds


def test_failed_award_is_retried_in_later_rounds_until_it_works():
    source, repository = FakeSource(broken={"a2": 2}), FakeRepository()  # fails twice, then works
    indexer, pauses = make_indexer(source, repository)
    indexer.run()

    assert repository.published
    assert repository.attempts["a2"] == 3  # first pass plus two retry rounds
    assert pauses == [5, 10]  # pause grows each round


def test_award_that_never_works_is_retried_three_rounds_then_left_out():
    source, repository = FakeSource(broken={"a2": None}), FakeRepository()
    indexer, pauses = make_indexer(source, repository)
    indexer.run()

    assert repository.published and repository.status["a2"] != "done"
    assert repository.attempts["a2"] == 4  # first pass plus three retry rounds
    assert repository.attempts["a1"] == 1  # healthy awards are not fetched again
    assert repository.failure is None
    assert pauses == [5, 10, 20]


def test_failure_records_which_call_failed_and_why():
    repository = FakeRepository()
    indexer, _ = make_indexer(FakeSource(count=1, fail_transactions=True), repository, rounds=0)
    indexer.run()

    assert repository.errors["a0"] == ("transactions", "transactions down")


def test_nothing_is_published_when_no_award_can_be_fetched():
    repository = FakeRepository()
    indexer, _ = make_indexer(FakeSource(broken={f"a{i}": None for i in range(5)}), repository)
    indexer.run()

    assert not repository.published and repository.failure == "no award could be fetched"


def test_many_failures_do_not_stop_the_run():
    source = FakeSource(count=60, broken={f"a{i}": None for i in range(40)})
    repository = FakeRepository()
    indexer, _ = make_indexer(source, repository)
    indexer.run()

    assert repository.published and len(repository.unfinished_award_ids(1)) == 40


def test_command_loads_and_publishes():
    repository = FakeRepository()
    indexer, _ = make_indexer(FakeSource(), repository)
    assert main([], indexer) == 0
    assert repository.published


def test_command_refuses_a_second_run():
    repository = FakeRepository()
    repository.running = True
    indexer, _ = make_indexer(FakeSource(), repository)
    assert main([], indexer) == 1
    assert not repository.published


def test_command_exits_1_for_a_failed_run():
    repository = FakeRepository()
    indexer, _ = make_indexer(FakeSource(broken={f"a{i}": None for i in range(5)}), repository, rounds=0)
    assert main([], indexer) == 1 and not repository.published


def test_interrupting_a_run_marks_it_failed_so_it_does_not_block_the_next():
    class Interrupted(FakeSource):
        def search(self, options):
            raise KeyboardInterrupt

    repository = FakeRepository()
    indexer, _ = make_indexer(Interrupted(), repository)
    with pytest.raises(KeyboardInterrupt):
        indexer.run()
    assert repository.failure == "interrupted"
