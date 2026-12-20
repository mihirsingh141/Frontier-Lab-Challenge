import argparse
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.model_choice import ReviewServices
from app.routers import conversations, health, models, reviews
from app.turn_runner import TurnRunner
from src.agents.mcp_tools import McpToolbox
from src.config import load_app_config, settings
from src.errors import ConfigError
from src.review_service import build_review_service
from src.utils.checkpointer import create_checkpointer_provider
from src.utils.logging_setup import configure_logging
from src.utils.tracing import create_tracer


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    config = load_app_config()
    # Before the agents are built, so autologging sees every model and tool call
    tracer = create_tracer(settings, config)
    tracer.start()
    app.state.tracer = tracer
    # Database connections are opened once and closed on shutdown
    provider = create_checkpointer_provider(settings, config)
    # The MCP server subprocess starts with the app and stops with it
    async with provider.open() as storage, McpToolbox() as toolbox:
        app.state.checkpointer = storage.checkpointer
        app.state.conversations = storage.conversations
        app.state.tools = toolbox.tools
        # Created before any request arrives, so there is exactly one of each
        app.state.turn_runner = TurnRunner()
        # Each model's service is still built on first use, so a missing key doesn't stop
        # the API starting
        app.state.review_services = ReviewServices(
            lambda choice, verification, agent_mode: build_review_service(
                storage.checkpointer, toolbox.tools, storage.conversations, tracer, choice,
                verification, agent_mode,
            ),
            config.models,
            settings,
        )
        yield


app = FastAPI(title="VA Contract Review Assistant", lifespan=lifespan)
app.include_router(health.router)
app.include_router(reviews.router)
app.include_router(conversations.router)
app.include_router(models.router)


@app.exception_handler(ConfigError)
def config_error(_: Request, error: ConfigError) -> JSONResponse:
    # These messages are written to be safe to show, e.g. "OPENAI_API_KEY is not set"
    return JSONResponse(status_code=503, content={"detail": str(error)})


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the API")
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    configure_logging()
    uvicorn.run(app, host=args.host, port=8000)


if __name__ == "__main__":
    main()
