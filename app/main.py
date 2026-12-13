from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.routers import conversations, health, ingestion, models, reviews
from src.agents.mcp_tools import McpToolbox
from src.config import load_app_config, settings
from src.errors import ConfigError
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
        yield


app = FastAPI(title="VA Contract Review Assistant", lifespan=lifespan)
app.include_router(health.router)
app.include_router(reviews.router)
app.include_router(conversations.router)
app.include_router(models.router)
app.include_router(ingestion.router)


@app.exception_handler(ConfigError)
def config_error(_: Request, error: ConfigError) -> JSONResponse:
    # These messages are written to be safe to show, e.g. "OPENAI_API_KEY is not set"
    return JSONResponse(status_code=503, content={"detail": str(error)})


def main() -> None:
    configure_logging()
    uvicorn.run(app, host=settings.api_host, port=settings.api_port)


if __name__ == "__main__":
    main()
