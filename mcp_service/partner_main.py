"""示例第三方 MCP 服务入口。

    uvicorn mcp_service.partner_main:app --host 127.0.0.1 --port 9101
"""

from mcp_service.partner import server

app = server.streamable_http_app(streamable_http_path="/mcp", host="0.0.0.0")