"""Starts the MCP server as a subprocess and hands its tools to the agents."""

import sys
from contextlib import AsyncExitStack
from pathlib import Path

from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.interceptors import MCPToolCallRequest
from langchain_mcp_adapters.tools import load_mcp_tools

from src.agents.evidence import current_recorder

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


class McpToolbox:
    """Keeps one server subprocess alive for the life of the app (use as `async with`)."""

    SERVER = "contract-review"

    def __init__(self) -> None:
        self._stack = AsyncExitStack()
        self.tools: list[BaseTool] = []

    async def __aenter__(self) -> "McpToolbox":
        client = MultiServerMCPClient({
            self.SERVER: {
                "transport": "stdio",
                "command": sys.executable,
                "args": ["-m", "src.mcp_server"],
                "cwd": str(PROJECT_ROOT),  # so the server finds config/ and .env
            }
        })
        # One session = one subprocess, reused by every call (a session per call would
        # restart the server each time)
        session = await self._stack.enter_async_context(client.session(self.SERVER))
        self.tools = await load_mcp_tools(
            session, server_name=self.SERVER, tool_interceptors=[record_evidence]
        )
        return self

    async def __aexit__(self, *exc_info) -> None:
        await self._stack.aclose()
