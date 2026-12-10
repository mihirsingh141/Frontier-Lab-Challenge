"""`make index-documents`: build the document index for the first few awards (see documents.max_awards).

Flags override config.yaml for one run: --max-awards 3 --source sam_api --solicitations A,B
"""

import argparse
import logging
import sys
from pathlib import Path

from src.config import load_app_config, settings
from src.ingest.documents.classifiers import CachedClassifier, create_classifier
from src.ingest.documents.index import HybridDocumentIndex
from src.ingest.documents.indexer import DocumentIndexer
from src.ingest.documents.sources import create_document_source
from src.utils.chunker import create_chunker
from src.utils.embeddings import create_embedder
from src.utils.repository import create_backend
from src.utils.store.lexical_store import create_lexical_store
from src.utils.store.vector_store import create_vector_store


def main() -> None:
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(message)s")
    for noisy in ("httpx", "opensearch", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-awards", type=int, help="how many awards to read from the database")
    parser.add_argument("--source", help="where files come from: folder or sam_api")
    parser.add_argument("--solicitations", help="comma-separated solicitation numbers to index")
    args = parser.parse_args()
    config = load_app_config()
    chosen = [s.strip() for s in args.solicitations.split(",") if s.strip()] if args.solicitations else None
    overrides = {
        k: v for k, v in (("max_awards", args.max_awards), ("source", args.source), ("solicitations", chosen)) if v is not None
    }
    # Re-validated, so a bad value fails the same way it would in config.yaml
    config = config.model_validate({**config.model_dump(), "documents": {**config.documents.model_dump(), **overrides}})
    options = config.documents
    index = HybridDocumentIndex(
        create_lexical_store(settings, config, options.lexical_index),
        create_vector_store(settings, config, options.vector_index),
    )
    indexer = DocumentIndexer(
        create_backend(settings, config).solicitations(),
        create_document_source(settings, config),
        # Model labels are kept next to the files, so a rerun does not pay for them again
        CachedClassifier(create_classifier(settings, config), Path(options.folder) / ".classifications.json"),
        create_chunker(settings, config),
        create_embedder(settings, config),
        index,
        options,
    )
    report = indexer.run()
    print(f"Read {report.awards_read} awards (source: {options.source}); indexed {report.files_indexed} files, {report.chunks} chunks.")
    for label, items in (
        ("Solicitations with no files", report.solicitations_without_files),
        ("Files kept as placeholders (no text)", report.files_without_text),
        ("Files that failed", report.files_failed),
    ):
        if items:
            print(f"{label} ({len(items)}): {', '.join(items)}")


if __name__ == "__main__":
    main()
