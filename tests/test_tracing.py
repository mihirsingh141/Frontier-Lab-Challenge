"""Tracing must never stop a review: a missing MLflow server means untraced, not broken."""

from contextlib import nullcontext

import pytest

from src.config import Settings, load_app_config
from src.errors import ConfigError
from src.utils.tracing import create_tracer, registered_tracers


def config_with(**tracing):
    config = load_app_config()
    return config.model_copy(update={"tracing": config.tracing.model_copy(update=tracing)})


def test_backends_are_registered_and_an_unknown_one_is_named():
    assert {"mlflow", "none"} <= set(registered_tracers())
    with pytest.raises(ConfigError, match="Unknown tracing.backend 'nope'"):
        create_tracer(Settings(_env_file=None), config_with(backend="nope"))


def test_unreachable_mlflow_leaves_tracing_off_without_failing():
    # Port 9 (discard) has nothing listening: the health check fails at once
    tracer = create_tracer(Settings(_env_file=None), config_with(backend="mlflow", tracking_uri="http://127.0.0.1:9"))
    tracer.start()
    assert isinstance(tracer.conversation("c1"), nullcontext)


def test_no_tracer_does_nothing():
    tracer = create_tracer(Settings(_env_file=None), config_with(backend="none"))
    tracer.start()
    with tracer.conversation("c1"):
        pass
