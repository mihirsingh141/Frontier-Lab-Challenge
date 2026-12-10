"""Terminal logging for the API and the evaluation runner."""

import logging
import sys

# Libraries that log a line per request (the MCP server one per tool call, which the API
# already logs with its timing); their warnings still show
NOISY = (
    "httpx", "httpx2", "httpcore", "openai", "anthropic", "urllib3", "opensearch", "mlflow",
    "mcp.server.lowlevel.server",
)


def configure_logging(level: int = logging.INFO) -> None:
    """Without this, Python drops every INFO line from our own loggers and shows only warnings."""
    logging.basicConfig(
        level=level, stream=sys.stderr,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S",
    )
    for name in NOISY:
        logging.getLogger(name).setLevel(logging.WARNING)
