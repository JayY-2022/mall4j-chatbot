"""Helpers for discovering tools via the official MCP SDK."""
from __future__ import annotations

import logging
from typing import Any, Dict

from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.sessions import Connection

logger = logging.getLogger(__name__)


def _normalize_server_url(server_url: str) -> str:
    """Normalize base URL and ensure SSE suffix `/mcp/sse` is present."""
    stripped = server_url.rstrip("/")
    if not stripped.endswith("/mcp/sse"):
        stripped = f"{stripped}/mcp/sse"
    return stripped


def _build_connection(server_url: str, *, api_key: str | None = None, timeout: int = 5) -> Connection:
    """Create a connection configuration for the MCP adapter with optional auth."""
    normalized = _normalize_server_url(server_url)
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else None
    # Default to SSE transport; MCP servers used in this project expose SSE endpoints.
    return {
        "transport": "sse",
        "url": normalized,
        "headers": headers,
        "timeout": timeout,
    }


def _serialize_tool(tool: BaseTool) -> Dict[str, Any]:
    """Convert a LangChain tool into a JSON-serialisable dict for the frontend."""
    schema: Dict[str, Any] | None = None
    args_schema = getattr(tool, "args_schema", None)
    if args_schema is not None:
        # Pydantic v2 exposes model_json_schema; fall back to legacy schema() when needed.
        if hasattr(args_schema, "model_json_schema"):
            try:
                schema = args_schema.model_json_schema()
            except Exception:  # noqa: BLE001
                schema = None
        elif hasattr(args_schema, "schema"):
            try:
                schema = args_schema.schema()  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001
                schema = None

    return {
        "name": tool.name,
        "description": tool.description or "",
        "inputSchema": schema or {},
        "metadata": getattr(tool, "metadata", None) or {},
    }


async def discover_mcp_tools(server_url: str, *, api_key: str | None = None, timeout: int = 5) -> Dict[str, Any]:
    """Discover available tools from a remote MCP server using the official SDK."""
    normalized_url = _normalize_server_url(server_url)
    connection = _build_connection(normalized_url, api_key=api_key, timeout=timeout)
    server_key = normalized_url  # Use normalized URL as the client key

    client = MultiServerMCPClient({server_key: connection})

    try:
        tools = await client.get_tools(server_name=server_key)
        serialized = [_serialize_tool(tool) for tool in tools]
        if not serialized:
            logger.warning(
                "MCP server %s responded successfully but returned zero tools. "
                "Confirm that the server exposes /list-tools via SSE.",
                normalized_url,
            )
        return {"status": "ok", "tools": serialized, "count": len(serialized)}
    except Exception as err:  # noqa: BLE001
        message = str(err)
        logger.error("Failed to discover MCP tools from %s: %s", normalized_url, message)
        if "Unauthorized" in message or "401" in message:
            message = f"认证失败: 服务器需要有效的凭证 ({message})"
        return {
            "status": "error",
            "tools": [],
            "count": 0,
            "error": message,
        }


async def load_mcp_tool_objects(
    server_url: str,
    *,
    api_key: str | None = None,
    timeout: int = 5,
) -> Dict[str, Any]:
    """Load MCP tools as LangChain tool objects for direct invocation."""
    normalized_url = _normalize_server_url(server_url)
    connection = _build_connection(normalized_url, api_key=api_key, timeout=timeout)
    server_key = normalized_url
    client = MultiServerMCPClient({server_key: connection})
    try:
        # 增加超时时间，确保有足够时间建立连接和获取工具
        import asyncio
        tools = await asyncio.wait_for(
            client.get_tools(server_name=server_key),
            timeout=max(timeout * 3, 30)  # 至少30秒，或超时时间的3倍
        )
        mapping = {tool.name: tool for tool in tools}
        if not mapping:
            logger.warning("MCP server %s returned no tools for invocation", normalized_url)
        # 确保客户端正确关闭
        try:
            await client.close()
        except Exception:
            pass
        return {"status": "ok", "tools": mapping, "count": len(mapping)}
    except asyncio.TimeoutError:
        message = f"连接超时: 在 {timeout * 3} 秒内无法从 MCP 服务器获取工具"
        logger.error("Failed to load MCP tool objects from %s: %s", normalized_url, message)
        try:
            await client.close()
        except Exception:
            pass
        return {"status": "error", "tools": {}, "count": 0, "error": message}
    except Exception as err:  # noqa: BLE001
        message = str(err)
        # 提取更详细的错误信息
        if hasattr(err, '__cause__') and err.__cause__:
            message = f"{message} (cause: {err.__cause__})"
        logger.error("Failed to load MCP tool objects from %s: %s", normalized_url, message, exc_info=True)
        try:
            await client.close()
        except Exception:
            pass
        if "Unauthorized" in message or "401" in message:
            message = f"认证失败: 服务器需要有效的凭证 ({message})"
        elif "TaskGroup" in message or "unhandled errors" in message:
            # TaskGroup 错误通常表示异步任务组中的某个任务失败
            # 这可能是网络问题或服务器响应问题，尝试提供更友好的错误信息
            message = f"MCP 服务器连接异常: 可能是网络问题或服务器响应超时。请检查服务器是否正常运行。原始错误: {message}"
        return {"status": "error", "tools": {}, "count": 0, "error": message}
