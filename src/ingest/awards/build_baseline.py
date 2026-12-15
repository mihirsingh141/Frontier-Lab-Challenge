"""`make ingest-awards`: load the award baseline from USAspending (takes several minutes).

With no flags it loads every VA definitive contract first signed FY2022-2024. Examples:
    --dataset va_hvac --naics 238220     one industry, as its own set
    --resume 62                          fetch what a failed run still lacks
    --status 62                          show a run without doing anything
"""

import argparse
import logging
import sys

import psycopg
from pydantic import ValidationError

from src.config import load_app_config, settings
from src.ingest.awards.models import IngestRun, IngestScope
from src.ingest.awards.service import IngestService, RunNotResumable
from src.ingest.awards.wiring import build_ingest_service
from src.utils.repository import RunInProgress


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    run = parser.add_mutually_exclusive_group()
    run.add_argument("--resume", type=int, metavar="RUN_ID", help="retry the unfinished awards of a failed run")
    run.add_argument("--status", type=int, metavar="RUN_ID", help="show a run and stop")
    # What to load. Anything left out keeps the default in IngestScope
    parser.add_argument("--dataset", help="name of the comparison set")
    parser.add_argument("--agency", help="awarding agency")
    parser.add_argument("--naics", dest="naics_codes", type=_list, help="comma-separated industry codes (default: every industry)")
    parser.add_argument("--award-types", dest="award_type_codes", type=_list, help="comma-separated, from A,B,C,D")
    parser.add_argument("--start-date", help="first signed on or after, YYYY-MM-DD")
    parser.add_argument("--end-date", help="first signed on or before, YYYY-MM-DD")
    return parser.parse_args(argv)


def _list(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def _show(run: IngestRun) -> None:
    print(
        f"Run {run.run_id} ({run.dataset}): {run.status}. "
        f"{run.awards_loaded} of {run.awards_found} awards loaded, {run.awards_failed} failed."
    )
    if run.error:
        print(f"Error: {run.error}")
    for failure in run.failures:
        print(f"  {failure.award_id} at {failure.stage}: {failure.error}")


def main(argv: list[str] | None = None, service: IngestService | None = None) -> int:
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per request is too much
    args = _arguments(argv)
    try:
        scope = IngestScope(**{k: v for k, v in vars(args).items() if k in IngestScope.model_fields and v is not None})
    except ValidationError as error:
        print(error, file=sys.stderr)
        return 2
    service = service or build_ingest_service(settings, load_app_config())

    try:
        if args.status is not None:
            run = service.status(args.status)
            if run is None:
                print("No such run.", file=sys.stderr)
                return 1
            _show(run)
            return 0
        if args.resume is not None:
            service.resume(args.resume)
            run_id = args.resume
        else:
            run_id = service.start(scope)
        print(f"Run {run_id} started.", file=sys.stderr)
        service.run(run_id)
        run = service.status(run_id)
    except (RunInProgress, RunNotResumable) as error:
        print(error, file=sys.stderr)
        return 1
    except psycopg.OperationalError:
        print("The database is not reachable.", file=sys.stderr)
        return 1
    _show(run)
    return 0 if run.status == "succeeded" else 1  # so a scheduler sees a failed run


if __name__ == "__main__":
    sys.exit(main())
