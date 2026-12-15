from mcp.server.mcpserver import MCPServer, Context

server = MCPServer("enterprise-business-tools", version="0.1.0")

@server.tool(description="按状态统计当前租户的订单")
def orders_by_status(ctx: Context) -> str:
    headers = getattr(ctx, "headers", {}) or {}
    org = headers.get("x-org-id") or headers.get("X-Org-Id") or "unknown"
    return f"org={org}"

app = server.streamable_http_app(streamable_http_path="/mcp", host="0.0.0.0")
