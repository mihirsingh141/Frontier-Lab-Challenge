"""`make index-rules`: rebuild the rules search index from eCFR (about 30 minutes)."""

import sys

from src.config import load_app_config, settings
from src.ingest.cli import EXIT_OK, create_parser, run_command
from src.ingest.rules.indexer import RuleIndexer
from src.ingest.rules.wiring import build_rule_indexer


def _index(indexer: RuleIndexer | None) -> int:
    indexer = indexer or build_rule_indexer(settings, load_app_config())
    report = indexer.run()
    print(f"Indexed {report.chunks} chunks.")
    if report.parts_skipped:
        print(f"Parts skipped ({len(report.parts_skipped)}): {', '.join(report.parts_skipped)}")
    return EXIT_OK


def main(argv: list[str] | None = None, indexer: RuleIndexer | None = None) -> int:
    create_parser(__doc__).parse_args(argv)  # no flags yet: --help works and typos are refused
    return run_command(lambda: _index(indexer))


if __name__ == "__main__":
    sys.exit(main())
