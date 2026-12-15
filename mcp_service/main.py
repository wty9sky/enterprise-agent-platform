"""内置业务 MCP 服务入口。

    uvicorn mcp_service.main:app --host 127.0.0.1 --port 9100
"""

from mcp_service.server import server

app = server.streamable_http_app(streamable_http_path="/mcp", host="0.0.0.0")