from abc import ABC, abstractmethod
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass

from langgraph.checkpoint.base import BaseCheckpointSaver

from src.config import AppConfig, Settings
from src.errors import ConfigError
from src.utils.checkpointer.conversation_store import ConversationStore


@dataclass
class ChatStorage:
    """Both halves of chat history, from one backend: what the agent remembers
    (checkpointer) and what the user saw (conversations)."""

    checkpointer: BaseCheckpointSaver
    conversations: ConversationStore

_REGISTRY: dict[str, type["BaseCheckpointerProvider"]] = {}


class BaseCheckpointerProvider(ABC):
    def __init__(self, settings: Settings, config: AppConfig) -> None:
        self.settings = settings
        self.config = config

    @abstractmethod
    def open(self) -> AbstractAsyncContextManager[ChatStorage]:
        """Yield ready chat storage; release its connections on exit."""


def register_checkpointer(name: str) -> Callable:
    def decorator(cls: type[BaseCheckpointerProvider]) -> type[BaseCheckpointerProvider]:
        if name in _REGISTRY:
            raise ValueError(f"Checkpointer '{name}' is registered twice.")
        _REGISTRY[name] = cls
        return cls

    return decorator


def create_checkpointer_provider(
    settings: Settings, config: AppConfig
) -> BaseCheckpointerProvider:
    name = config.checkpointer
    if name not in _REGISTRY:
        raise ConfigError(f"Unknown checkpointer '{name}' in config.yaml. Choose from: {', '.join(_REGISTRY)}.")
    return _REGISTRY[name](settings, config)
