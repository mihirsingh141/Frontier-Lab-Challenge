"""Runs one ingestion: search, fetch with a thread pool (retrying failures), then publish."""

import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed

from src.config import IngestionConfig
from src.ingest.awards.models import AwardResult, AwardsReport
from src.ingest.awards.source import AwardSource
from src.utils.repository import IngestRepository

logger = logging.getLogger(__name__)

BASE_PAUSE_SECONDS = 5


class AwardsIndexer:
    def __init__(
        self,
        source: AwardSource,
        repository: IngestRepository,
        options: IngestionConfig,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._source = source
        self._repository = repository
        self._options = options
        self._sleep = sleep

    def run(self) -> AwardsReport:
        """Load the awards config.yaml describes. An award that keeps failing is left out."""
        run_id = self._repository.create_run(self._options)
        logger.info("Run %s started.", run_id)
        self._load(run_id)
        return self._repository.get_run(run_id)

    def _load(self, run_id: int) -> None:
        try:
            awards = self._source.search(self._options)
            if not awards:
                raise ValueError("The search returned no awards.")
            logger.info("Found %s awards", len(awards))
            # Every found award gets a row now, so failures can be listed later
            self._repository.register_awards(run_id, [a["generated_internal_id"] for a in awards])

            # First pass, then up to retry_rounds more over whatever is still unfinished
            for round_number in range(self._options.award_retry_rounds + 1):
                todo = self._repository.unfinished_award_ids(run_id)
                if not todo:
                    break
                if round_number:
                    # Give a struggling API time to recover; longer each round
                    self._sleep(BASE_PAUSE_SECONDS * 2 ** (round_number - 1))
                    logger.info("Retry round %s: %s awards", round_number, len(todo))
                self._fetch_all(run_id, todo)

            remaining = self._repository.unfinished_award_ids(run_id)
            if len(remaining) == len(awards):
                self._repository.fail(run_id, "no award could be fetched")
                return
            if remaining:
                # Left out, not fatal; they are listed in the summary
                logger.warning(
                    "Publishing without %s awards that still fail after %s retry rounds",
                    len(remaining), self._options.award_retry_rounds,
                )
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

    def _fetch_all(self, run_id: int, award_ids: list[str]) -> None:
        """Workers only call the API; this thread alone writes to the database."""
        pool = ThreadPoolExecutor(max_workers=self._options.workers, thread_name_prefix="ingest")
        try:
            futures = [pool.submit(self._fetch, award_id) for award_id in award_ids]
            for done, future in enumerate(as_completed(futures), 1):
                result = future.result()
                if done % 100 == 0:
                    logger.info("Fetched %s of %s", done, len(award_ids))
                if result.ok:
                    self._repository.save_award(run_id, result)
                    continue
                logger.warning("Award %s failed at %s: %s", result.award_id, result.stage, result.error)
                self._repository.record_failure(run_id, result)
        finally:
            # cancel_futures: on Ctrl-C, don't work through the rest of the queue
            pool.shutdown(wait=True, cancel_futures=True)
