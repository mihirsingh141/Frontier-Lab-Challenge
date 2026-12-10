import logging
from contextlib import AbstractContextManager, nullcontext

import httpx
import mlflow

from src.utils.tracing.base import BaseTracer, register_tracer

logger = logging.getLogger(__name__)


@register_tracer("mlflow")
class MlflowTracer(BaseTracer):
    """MLflow Tracing. LangChain autologging records each graph run as one trace, with a
    span per agent step, model call (tokens, latency) and tool call (inputs, outputs)."""

    def __init__(self, settings, config) -> None:
        super().__init__(settings, config)
        self._on = False

    def start(self) -> None:
        uri = self.settings.mlflow_tracking_uri or self.config.tracing.tracking_uri
        try:
            # Checked first, with a short timeout: MLflow's own client retries for minutes
            httpx.get(f"{uri.rstrip('/')}/health", timeout=3).raise_for_status()
            mlflow.set_tracking_uri(uri)
            mlflow.set_experiment(self.config.tracing.experiment)
            # run_tracer_inline: keeps spans in one trace when the graph runs async
            mlflow.langchain.autolog(run_tracer_inline=True, silent=True)
        except Exception as error:
            logger.warning("Tracing is off: MLflow at %s is not reachable (%s)", uri, error)
            return
        self._on = True
        logger.info("Tracing to MLflow at %s, experiment %r", uri, self.config.tracing.experiment)

    def conversation(self, conversation_id: str) -> AbstractContextManager:
        if not self._on:
            return nullcontext()
        # Sets the trace's session (metadata mlflow.trace.session), which the MLflow UI
        # groups by. LangGraph's thread_id is also recorded; this makes it explicit.
        return mlflow.tracing.context(session_id=conversation_id)
