"""Runs one ingestion: search, fetch with a thread pool (retrying failures), then publish."""

import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed

from src.ingest.awards.models import AwardResult, IngestRun, IngestScope
from src.ingest.awards.source import AwardSource
from src.utils.repository import IngestRepository

logger = logging.getLogger(__name__)

# If this many awards fail in one pass, the API is probably down: stop instead of retrying
MAX_FAILURES_PER_PASS = 25
BASE_PAUSE_SECONDS = 5


class RunNotResumable(Exception):
    pass


class IngestService:
    def __init__(
        self,
        source: AwardSource,
        repository: IngestRepository,
        workers: int = 10,
        retry_rounds: int = 3,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._source = source
        self._repository = repository
        self._workers = workers
        self._retry_rounds = retry_rounds
        self._sleep = sleep

    def start(self, scope: IngestScope) -> int:
        """Record a new run and return at once; call run() to do the work."""
        return self._repository.create_run(scope)

    def resume(self, run_id: int) -> None:
        run = self._repository.get_run(run_id)
        if run is None or run.status != "failed":
            raise RunNotResumable("Only a failed run can be resumed.")
        self._repository.restart_run(run_id)

    def status(self, run_id: int) -> IngestRun | None:
        return self._repository.get_run(run_id)

    def run(self, run_id: int) -> None:
        try:
            scope = self._repository.get_run(run_id).scope
            awards = self._source.search(scope)
            if not awards:
                raise ValueError("No awards match this scope.")
            logger.info("Found %s awards", len(awards))
            # Every found award gets a row now, so failures can be listed later
            self._repository.register_awards(run_id, [a["generated_internal_id"] for a in awards])

            # First pass, then up to retry_rounds more over whatever is still unfinished
            for round_number in range(self._retry_rounds + 1):
                todo = self._repository.unfinished_award_ids(run_id)
                if not todo:
                    break
                if round_number:
                    # Give a struggling API time to recover; longer each round
                    self._sleep(BASE_PAUSE_SECONDS * 2 ** (round_number - 1))
                    logger.info("Retry round %s: %s awards", round_number, len(todo))
                failed = self._fetch_all(run_id, todo)
                if failed >= MAX_FAILURES_PER_PASS:
                    self._repository.fail(run_id, f"stopped early: {failed} failures in one pass")
                    return

            remaining = self._repository.unfinished_award_ids(run_id)
            if remaining:
                # Never publish a partial comparison set
                message = f"{len(remaining)} awards still failing after {self._retry_rounds} retry rounds"
                self._repository.fail(run_id, message)
                return
            self._repository.publish(run_id)
        except KeyboardInterrupt:
            # Otherwise the run looks alive and blocks the next one until it is judged stale
            self._repository.fail(run_id, "interrupted")
            raise
        except Exception as error:
            logger.exception("Ingestion %s failed", run_id)
            self._repository.fail(run_id, f"{type(error).__name__}: {error}")

    def _fetch(self, award_id: str) -> AwardResult:
        """Runs in a worker thread. Never raises: the outcome is the return value."""
        worker = threading.current_thread().name
        started = time.monotonic()

        def elapsed() -> int:
            return int((time.monotonic() - started) * 1000)

        stage = "detail"
        try:
            detail = self._source.detail(award_id)
            stage = "transactions"
            transactions = self._source.transactions(award_id)
        except Exception as error:
            return AwardResult(
                award_id=award_id, stage=stage, error=str(error), worker=worker, duration_ms=elapsed()
            )
        return AwardResult(
            award_id=award_id, detail=detail, transactions=transactions,
            worker=worker, duration_ms=elapsed(),
        )

    def _fetch_all(self, run_id: int, award_ids: list[str]) -> int:
        """Workers only call the API; this thread alone writes to the database."""
        failed = 0
        pool = ThreadPoolExecutor(max_workers=self._workers, thread_name_prefix="ingest")
        try:
            futures = [pool.submit(self._fetch, award_id) for award_id in award_ids]
            for done, future in enumerate(as_completed(futures), 1):
                result = future.result()
                if done % 100 == 0:
                    logger.info("Fetched %s of %s", done, len(award_ids))
                if result.ok:
                    self._repository.save_award(run_id, result)
                    continue
                failed += 1
                logger.warning("Award %s failed at %s: %s", result.award_id, result.stage, result.error)
                self._repository.record_failure(run_id, result)
                if failed >= MAX_FAILURES_PER_PASS:
                    break
        finally:
            # cancel_futures: on early stop, don't work through the rest of the queue
            pool.shutdown(wait=True, cancel_futures=True)
        return failed
