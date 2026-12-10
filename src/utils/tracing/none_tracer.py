from contextlib import AbstractContextManager, nullcontext

from src.utils.tracing.base import BaseTracer, register_tracer


@register_tracer("none")
class NoTracer(BaseTracer):
    """Tracing switched off: for tests and runs without an MLflow server."""

    def start(self) -> None:
        pass

    def conversation(self, conversation_id: str) -> AbstractContextManager:
        return nullcontext()
