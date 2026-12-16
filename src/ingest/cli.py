"""What the three ingestion commands share, so they behave the same in a terminal.

Exit codes: 0 done, 1 the load failed or a service it needs is unreachable, 2 bad input or
configuration, 130 stopped with Ctrl-C. Progress and problems are logged to stderr; only the
final summary is printed to stdout.
"""

import argparse
import logging
from collections.abc import Callable

import psycopg
from opensearchpy.exceptions import ConnectionError as SearchUnreachable
from pydantic import ValidationError

from src.errors import ConfigError, NothingToIndex
from src.utils.http.json_client import ApiError
from src.utils.logging_setup import configure_logging

EXIT_OK, EXIT_FAILED, EXIT_BAD_INPUT, EXIT_STOPPED = 0, 1, 2, 130

logger = logging.getLogger(__name__)


def create_parser(description: str) -> argparse.ArgumentParser:
    return argparse.ArgumentParser(description=description, formatter_class=argparse.RawTextHelpFormatter)


def comma_list(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def run_command(command: Callable[[], int]) -> int:
    """Run a command's work, turning the failures we expect into a message and an exit code."""
    configure_logging()
    try:
        return command()
    except (ConfigError, ValidationError) as error:
        logger.error("%s", error)
        return EXIT_BAD_INPUT
    except NothingToIndex as error:
        logger.error("%s", error)
    except psycopg.OperationalError:
        logger.error("The database is not reachable.")
    except SearchUnreachable:
        logger.error("OpenSearch is not reachable.")
    except ApiError as error:
        logger.error("%s", error)
    except KeyboardInterrupt:
        logger.error("Stopped.")
        return EXIT_STOPPED
    return EXIT_FAILED
