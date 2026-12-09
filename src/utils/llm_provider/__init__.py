"""Chat models behind one interface, chosen by config."""

from importlib import import_module
from pkgutil import iter_modules

from src.utils.llm_provider.base import (
    BaseChatLLMModel,
    create_chat_model,
    register_provider,
    registered_providers,
)

# A decorator only runs when its module is imported, so import every *_model.py here.
# A new provider file is then picked up without editing any list.
for module in iter_modules(__path__):
    if module.name.endswith("_model"):
        import_module(f"{__name__}.{module.name}")

__all__ = ["BaseChatLLMModel", "create_chat_model", "register_provider", "registered_providers"]
