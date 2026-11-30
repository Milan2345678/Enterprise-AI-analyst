"""MCP client over an in-process memory transport with no network listener."""

import asyncio
import json
from datetime import timedelta
from typing import Any

from mcp.shared.memory import create_connected_server_and_client_session
from mcp.types import CallToolResult

from app.mcp_server.server import mcp


class MCPToolCallError(RuntimeError):
    """Safe failure when the local MCP server rejects or cannot run a tool."""


async def _list_tools() -> list[str]:
    async with create_connected_server_and_client_session(
        mcp,
        read_timeout_seconds=timedelta(seconds=10),
    ) as session:
        result = await session.list_tools()
        return [tool.name for tool in result.tools]


async def _list_resources() -> list[str]:
    async with create_connected_server_and_client_session(
        mcp,
        read_timeout_seconds=timedelta(seconds=10),
    ) as session:
        result = await session.list_resources()
        return [str(resource.uri) for resource in result.resources]


async def _get_prompt(name: str) -> bool:
    async with create_connected_server_and_client_session(
        mcp,
        read_timeout_seconds=timedelta(seconds=10),
    ) as session:
        result = await session.get_prompt(name)
        return bool(result.messages)


async def _call_tool(name: str, arguments: dict[str, Any]) -> Any:
    async with create_connected_server_and_client_session(
        mcp,
        read_timeout_seconds=timedelta(seconds=30),
    ) as session:
        result: CallToolResult = await session.call_tool(
            name,
            json.loads(json.dumps(arguments, default=str)),
        )
    if result.isError:
        raise MCPToolCallError("The local analytics tool rejected the request.")
    if result.structuredContent is not None:
        return result.structuredContent
    for item in result.content:
        text_value = getattr(item, "text", None)
        if isinstance(text_value, str):
            try:
                return json.loads(text_value)
            except json.JSONDecodeError:
                return text_value
    return None


def _run(coroutine):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coroutine)
    raise RuntimeError("The synchronous MCP client cannot run inside an active event loop.")


def list_local_tools() -> list[str]:
    """Discover registered MCP tools using the same private memory transport."""
    return _run(_list_tools())


def list_local_resources() -> list[str]:
    """Discover schema resources without opening a network listener."""
    return _run(_list_resources())


def local_prompt_available(name: str) -> bool:
    """Confirm an allowlisted server prompt is discoverable through MCP."""
    return _run(_get_prompt(name))


def call_local_tool(name: str, arguments: dict[str, Any]) -> Any:
    """Invoke one registered local MCP tool without opening a network port."""
    return _run(_call_tool(name, arguments))
