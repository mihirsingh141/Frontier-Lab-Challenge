"""Builds the real document indexer from configuration."""

from pathlib import Path

from src.config import AppConfig, Settings
from src.ingest.documents.classifiers import CachedClassifier, create_classifier
from src.ingest.documents.index import HybridDocumentIndex
from src.ingest.documents.indexer import DocumentIndexer
from src.ingest.documents.sources import create_document_source
from src.utils.chunker import create_chunker
from src.utils.embeddings import create_embedder
from src.utils.repository import create_backend
from src.utils.store.lexical_store import create_lexical_store
from src.utils.store.vector_store import create_vector_store


def build_document_indexer(settings: Settings, config: AppConfig) -> DocumentIndexer:
    options = config.documents
    index = HybridDocumentIndex(
        create_lexical_store(settings, config, options.lexical_index),
        create_vector_store(settings, config, options.vector_index),
    )
    return DocumentIndexer(
        create_backend(settings, config).solicitations(),
        create_document_source(settings, config),
        # Model labels are kept next to the files, so a rerun does not pay for them again
        CachedClassifier(create_classifier(settings, config), Path(options.folder) / ".classifications.json"),
        create_chunker(settings, config),
        create_embedder(settings, config),
        index,
        options,
    )
