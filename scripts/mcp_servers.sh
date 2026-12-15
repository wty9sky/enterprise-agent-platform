#!/usr/bin/env bash
# 单独启动两个自带 MCP 服务（调试用）。
set -euo pipefail
cd "$(dirname "$0")/.."
HOST="${MCP_HOST:-127.0.0.1}"
BUSINESS_PORT="${MCP_BUSINESS_PORT:-9100}"
PARTNER_PORT="${MCP_PARTNER_PORT:-9101}"

.venv/bin/uvicorn mcp_service.main:app --host "$HOST" --port "$BUSINESS_PORT" --log-level info &
BIZ_PID=$!
.venv/bin/uvicorn mcp_service.partner_main:app --host "$HOST" --port "$PARTNER_PORT" --log-level info &
PARTNER_PID=$!
trap 'kill $BIZ_PID $PARTNER_PID 2>/dev/null || true' EXIT INT TERM
echo "[mcp] 内置业务：http://${HOST}:${BUSINESS_PORT}/mcp"
echo "[mcp] 第三方知识库：http://${HOST}:${PARTNER_PORT}/mcp"
wait