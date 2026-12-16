"""`make index-documents`: rebuild the document index for the first few awards (documents.max_awards).

Flags override config.yaml for one run. Example:
    --max-awards 3 --source sam_api --solicitations 36C26124R0053,36C10D23R0006
"""

import argparse
import sys

from src.config import AppConfig, load_app_config, settings
from src.ingest.cli import EXIT_OK, comma_list, create_parser, run_command
from src.ingest.documents.indexer import DocumentIndexer, DocumentReport
from src.ingest.documents.wiring import build_document_indexer


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = create_parser(__doc__)
    parser.add_argument("--max-awards", type=int, help="how many awards to read from the database")
    parser.add_argument("--source", help="where files come from: folder or sam_api")
    parser.add_argument("--solicitations", type=comma_list, help="comma-separated solicitation numbers to index")
    return parser.parse_args(argv)


def _configured(args: argparse.Namespace) -> AppConfig:
    """config.yaml with this run's flags on top."""
    config = load_app_config()
    overrides = {k: v for k, v in vars(args).items() if v is not None}
    # Re-validated, so a bad value fails the same way it would in config.yaml
    return config.model_validate({**config.model_dump(), "documents": {**config.documents.model_dump(), **overrides}})


def _show(report: DocumentReport) -> None:
    print(f"Read {report.awards_read} awards; indexed {report.files_indexed} files, {report.chunks} chunks.")
    for label, items in (
        ("Solicitations with no files", report.solicitations_without_files),
        ("Solicitations that failed", report.solicitations_failed),
        ("Files kept as placeholders (no text)", report.files_without_text),
        ("Files that failed", report.files_failed),
    ):
        if items:
            print(f"{label} ({len(items)}): {', '.join(items)}")


def _index(args: argparse.Namespace, indexer: DocumentIndexer | None) -> int:
    indexer = indexer or build_document_indexer(settings, _configured(args))
    _show(indexer.run())
    return EXIT_OK


def main(argv: list[str] | None = None, indexer: DocumentIndexer | None = None) -> int:
    args = _arguments(argv)
    return run_command(lambda: _index(args, indexer))


if __name__ == "__main__":
    sys.exit(main())
