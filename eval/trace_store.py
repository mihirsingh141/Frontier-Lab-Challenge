"""Finds a review turn's trace in MLflow. Kept apart from trace_reader so the reader can be
tested on a saved trace without a server."""

import time

import httpx
import mlflow
from mlflow.entities import Trace

SESSION_KEY = "mlflow.trace.session"  # set by MlflowTracer.conversation()


class TraceNotFound(LookupError):
    pass


def connect(tracking_uri: str, experiment: str) -> str:
    mlflow.set_tracking_uri(tracking_uri)
    return mlflow.set_experiment(experiment).experiment_id


def find_turn_traces(experiment_id: str, conversation_id: str, wait_seconds: float = 10) -> list[Trace]:
    """All traces of one conversation, oldest first. Traces are written in the background,
    so this flushes first and retries briefly before giving up."""
    mlflow.flush_trace_async_logging()
    deadline = time.monotonic() + wait_seconds
    while True:
        traces = mlflow.search_traces(
            locations=[experiment_id],
            filter_string=f"metadata.`{SESSION_KEY}` = '{conversation_id}'",
            order_by=["timestamp_ms ASC"],
            return_type="list",
        )
        if traces or time.monotonic() > deadline:
            break
        time.sleep(1)
    if not traces:
        raise TraceNotFound(f"No trace for conversation {conversation_id}. Is tracing on?")
    return traces


def require_mlflow(tracking_uri: str) -> None:
    """Fail fast with a clear message: MLflow's own client retries for minutes."""
    try:
        httpx.get(f"{tracking_uri.rstrip('/')}/health", timeout=3).raise_for_status()
    except httpx.HTTPError as error:
        raise SystemExit(f"MLflow at {tracking_uri} is not reachable ({error}). Run: make up") from error
