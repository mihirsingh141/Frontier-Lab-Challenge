"""Where agent runs are traced, chosen by tracing.backend in config.yaml."""

from importlib import import_module
from pkgutil import iter_modules

from src.utils.tracing.base import BaseTracer, create_tracer, register_tracer, registered_tracers

# Import every *_tracer.py so its decorator runs (same pattern as llm_provider)
for module in iter_modules(__path__):
    if module.name.endswith("_tracer"):
        import_module(f"{__name__}.{module.name}")

__all__ = ["BaseTracer", "create_tracer", "register_tracer", "registered_tracers"]
