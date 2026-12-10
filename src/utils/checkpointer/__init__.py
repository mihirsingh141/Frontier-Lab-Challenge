"""Where conversation state is saved, chosen by `checkpointer` in config.yaml."""

from importlib import import_module
from pkgutil import iter_modules

from src.utils.checkpointer.base import (
    BaseCheckpointerProvider,
    ChatStorage,
    create_checkpointer_provider,
    register_checkpointer,
)

# Import every *_checkpointer.py so its decorator runs (same pattern as llm_provider)
for module in iter_modules(__path__):
    if module.name.endswith("_checkpointer"):
        import_module(f"{__name__}.{module.name}")

__all__ = ["BaseCheckpointerProvider", "ChatStorage", "create_checkpointer_provider", "register_checkpointer"]
