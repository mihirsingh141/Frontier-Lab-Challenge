"""`make ingest-awards`: load the award baseline from USAspending (about 30 minutes).

What is loaded (agency, contract types, dates) is set under `ingestion` in config.yaml.
"""

import logging
import sys

from src.config import load_app_config, settings
from src.ingest.awards.indexer import AwardsIndexer
from src.ingest.awards.models import AwardsReport
from src.ingest.awards.wiring import build_awards_indexer
from src.ingest.cli import EXIT_FAILED, EXIT_OK, create_parser, run_command
from src.utils.repository import RunInProgress

logger = logging.getLogger(__name__)


def _show(report: AwardsReport) -> None:
    print(
        f"Run {report.run_id} ({report.dataset}): {report.status}. "
        f"{report.awards_loaded} of {report.awards_found} awards loaded, {report.awards_failed} failed."
    )
    if report.error:
        print(f"Error: {report.error}")
    for failure in report.failures:
        print(f"  {failure.award_id} at {failure.stage}: {failure.error}")


def _load(indexer: AwardsIndexer | None) -> int:
    indexer = indexer or build_awards_indexer(settings, load_app_config())
    try:
        report = indexer.run()
    except RunInProgress as error:
        logger.error("%s", error)
        return EXIT_FAILED
    _show(report)
    return EXIT_OK if report.status == "succeeded" else EXIT_FAILED  # so a scheduler sees a failed run


def main(argv: list[str] | None = None, indexer: AwardsIndexer | None = None) -> int:
    create_parser(__doc__).parse_args(argv)  # no flags: --help works and typos are refused
    return run_command(lambda: _load(indexer))


if __name__ == "__main__":
    sys.exit(main())
