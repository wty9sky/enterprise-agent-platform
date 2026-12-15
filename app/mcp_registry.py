"""MCP 客户端构造与连通性探测。

内置服务与第三方服务走同一条链路：按注册表里的地址、认证头和租户头构造
AgentScope `MCPClient`，通过 `list_tools()` 验证并回读工具清单。
"""

from __future__ import annotations

import asyncio
from typing import Any

from agentscope.mcp import HttpMCPConfig, MCPClient
from agentscope.tool import ToolBase

from app.config import settings
from app.tenancy import TenantContext


def build_client(server: dict[str, Any], tenant: TenantContext | None = None) -> MCPClient:
    """根据注册表记录构造无状态 MCP 客户端。"""
    headers: dict[str, str] = {}
    if server.get("authHeader"):
        headers["Authorization"] = str(server["authHeader"])
    headers.update({str(k): str(v) for k, v in (server.get("headers") or {}).items()})
    if server.get("builtin") and tenant is not None:
        # 内置工具服务用请求头拿租户上下文，模型无法伪造/越权。
        headers["X-Org-Id"] = tenant.org_id
        headers["X-User-Id"] = tenant.user_id
        headers["X-Agent-Id"] = tenant.agent_id

    return MCPClient(
        name=str(server["name"]),
        is_stateful=False,
        mcp_config=HttpMCPConfig(
            url=str(server["url"]),
            headers=headers or None,
            timeout=max(1.0, settings.mcp_timeout_seconds),
        ),
    )


async def probe(
    server: dict[str, Any],
    tenant: TenantContext | None = None,
    timeout: float | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """连接并列出工具；返回 (工具清单, 错误信息)。"""
    client = build_client(server, tenant)
    try:
        tools = await asyncio.wait_for(
            client.list_tools(),
            timeout=timeout or max(2.0, settings.mcp_timeout_seconds),
        )
    except Exception as exc:  # 网络、鉴权、协议错误都收敛成一条状态
        return [], f"{type(exc).__name__}: {exc}"
    return [public_tool(tool) for tool in tools], ""


def public_tool(tool: ToolBase) -> dict[str, Any]:
    schema = tool.input_schema or {}
    properties = list((schema.get("properties") or {}).keys())
    return {
        "name": tool.name,
        "description": (tool.description or "").strip()[:300],
        "parameters": properties,
        "readOnly": bool(getattr(tool, "is_read_only", False)),
    }