"""Text-to-vector models behind one interface, chosen by embeddings.provider in config."""

from importlib import import_module
from pkgutil import iter_modules

from src.utils.embeddings.base import BaseEmbedder, create_embedder, register_embedder, registered_embedders

# Import every *_embedder.py so its @register_embedder runs (same pattern as llm_provider)
for module in iter_modules(__path__):
    if module.name.endswith("_embedder"):
        import_module(f"{__name__}.{module.name}")

__all__ = ["BaseEmbedder", "create_embedder", "register_embedder", "registered_embedders"]
