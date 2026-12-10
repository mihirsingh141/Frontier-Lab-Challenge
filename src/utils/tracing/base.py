from abc import ABC, abstractmethod
from collections.abc import Callable
from contextlib import AbstractContextManager

from src.config import AppConfig, Settings
from src.errors import ConfigError

_REGISTRY: dict[str, type["BaseTracer"]] = {}


class BaseTracer(ABC):
    """Records agent runs (model calls, tool calls, timings, tokens) somewhere to inspect.

    Tracing is for looking, never for answering: neither method may stop a review.
    """

    def __init__(self, settings: Settings, config: AppConfig) -> None:
        self.settings = settings
        self.config = config

    @abstractmethod
    def start(self) -> None:
        """Called once at startup. If the backend is unreachable, log it and carry on."""

    @abstractmethod
    def conversation(self, conversation_id: str) -> AbstractContextManager:
        """Everything traced inside this block belongs to that conversation."""


def register_tracer(name: str) -> Callable:
    def decorator(cls: type[BaseTracer]) -> type[BaseTracer]:
        if name in _REGISTRY:
            raise ValueError(f"Tracer '{name}' is registered twice.")
        _REGISTRY[name] = cls
        return cls

    return decorator


def registered_tracers() -> list[str]:
    return sorted(_REGISTRY)


def create_tracer(settings: Settings, config: AppConfig) -> BaseTracer:
    name = config.tracing.backend
    if name not in _REGISTRY:
        raise ConfigError(f"Unknown tracing.backend '{name}'. Choose from: {', '.join(registered_tracers())}.")
    return _REGISTRY[name](settings, config)
