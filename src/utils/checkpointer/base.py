from abc import ABC, abstractmethod
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from langgraph.checkpoint.base import BaseCheckpointSaver

from src.config import AppConfig, Settings
from src.errors import ConfigError

_REGISTRY: dict[str, type["BaseCheckpointerProvider"]] = {}


class BaseCheckpointerProvider(ABC):
    def __init__(self, settings: Settings, config: AppConfig) -> None:
        self.settings = settings
        self.config = config

    @abstractmethod
    def open(self) -> AbstractAsyncContextManager[BaseCheckpointSaver]:
        """Yield a ready checkpointer; release its connections on exit."""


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
    name = settings.checkpointer
    if name not in _REGISTRY:
        raise ConfigError(f"Unknown CHECKPOINTER '{name}'. Choose from: {', '.join(_REGISTRY)}.")
    return _REGISTRY[name](settings, config)
