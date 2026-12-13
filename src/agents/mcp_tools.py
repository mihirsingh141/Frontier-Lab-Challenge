"""Starts the MCP server as a subprocess and hands its tools to the agents."""

import os
import sys
from contextlib import AsyncExitStack
from pathlib import Path

from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.interceptors import MCPToolCallRequest
from langchain_mcp_adapters.tools import load_mcp_tools

from src.agents.evidence import current_recorder
from src.config import Settings

PROJECT_ROOT = Path(__file__).resolve().parents[2]


async def record_evidence(request: MCPToolCallRequest, handler):
    """Runs around every tool call. The agent cannot skip it or alter what it records."""
    result = await handler(request)
    recorder = current_recorder.get()
    if recorder is not None and not getattr(result, "isError", False):
        for block in getattr(result, "content", []):
            if getattr(block, "type", None) == "text":
                recorder.record(block.text)
    return result


SERVERS = ("spending", "rules", "documents")  # python -m src.mcp_server --domain <name>
ToolsByServer = dict[str, list[BaseTool]]


def server_env() -> dict[str, str]:
    """The app's own settings that are set as environment variables. A server subprocess gets
    only HOME, PATH and the like by default, so without this it would see keys and hostnames
    from .env but not from the environment (which is how Docker passes them). Only our
    settings are passed, not the whole environment."""
    ours = {name.upper() for name in Settings.model_fields}
    return {name: value for name, value in os.environ.items() if name.upper() in ours}


class McpToolbox:
    """Starts one MCP server subprocess per domain and keeps each session open for the life
    of the app (use as `async with`). The tools it holds keep a reference to their session,
    so an agent given a tool can call it; the agent never touches the connection."""

    def __init__(self, servers: tuple[str, ...] = SERVERS, interceptors: tuple = ()) -> None:
        # interceptors: extra wrappers around every tool call (the evaluation uses one to plant
        # text in a tool result). They run inside record_evidence, so the evidence holds
        # exactly what the agent was shown.
        self._interceptors = [record_evidence, *interceptors]
        self._servers = servers
        self._stack = AsyncExitStack()
        self.tools: ToolsByServer = {}  # server name -> its tools
        self._client = MultiServerMCPClient({
            name: {
                "transport": "stdio",
                "command": sys.executable,
                "args": ["-m", "src.mcp_server", "--domain", name],
                "cwd": str(PROJECT_ROOT),  # so the server finds config/ and .env
                "env": server_env(),
            }
            for name in servers
        })

    async def __aenter__(self) -> "McpToolbox":
        try:
            # One at a time: a server may set up the database as it starts, and two doing
            # that together could collide. One session per server = one subprocess, reused by
            # every call (a session per call would restart the server each time).
            for name in self._servers:
                session = await self._stack.enter_async_context(self._client.session(name))
                self.tools[name] = await load_mcp_tools(
                    session, server_name=name, tool_interceptors=self._interceptors
                )
        except BaseException:
            await self._stack.aclose()  # do not leave the servers already started running
            raise
        return self

    async def __aexit__(self, *exc_info) -> None:
        await self._stack.aclose()
