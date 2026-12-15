#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -x .venv/bin/python ]; then
  echo "[dev] 正在创建 venv..."
  uv venv --python 3.11 .venv
  UV_CACHE_DIR="$PWD/.uv-cache" uv pip install --python .venv/bin/python -e ".[dev]"
fi

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8099}"
MCP_HOST="${MCP_HOST:-127.0.0.1}"
MCP_BUSINESS_PORT="${MCP_BUSINESS_PORT:-9100}"
MCP_PARTNER_PORT="${MCP_PARTNER_PORT:-9101}"
SKIP_MCP="${SKIP_MCP:-0}"

MCP_PIDS=()
cleanup() {
  for pid in "${MCP_PIDS[@]:-}"; do
    kill "$pid" 2>/dev/null || true
  done
}
trap cleanup EXIT INT TERM

wait_http() {
  local url="$1" name="$2"
  for _ in {1..40}; do
    if curl -fsS --max-time 1 "$url" >/dev/null 2>&1; then
      echo "[dev] ${name} 就绪：${url}"
      return 0
    fi
    sleep 0.5
  done
  echo "[dev] ${name} 启动超时：${url}" >&2
  return 1
}

if [ "$SKIP_MCP" != "1" ]; then
  .venv/bin/uvicorn mcp_service.main:app --host "$MCP_HOST" --port "$MCP_BUSINESS_PORT" \
    --log-level warning > /tmp/agentplatform-mcp-business.log 2>&1 &
  MCP_PIDS+=($!)
  .venv/bin/uvicorn mcp_service.partner_main:app --host "$MCP_HOST" --port "$MCP_PARTNER_PORT" \
    --log-level warning > /tmp/agentplatform-mcp-partner.log 2>&1 &
  MCP_PIDS+=($!)
  wait_http "http://${MCP_HOST}:${MCP_BUSINESS_PORT}/healthz" "内置业务 MCP" || exit 1
  wait_http "http://${MCP_HOST}:${MCP_PARTNER_PORT}/healthz" "第三方知识库 MCP" || exit 1
  export BUILTIN_MCP_URL="http://${MCP_HOST}:${MCP_BUSINESS_PORT}/mcp"
  export PARTNER_MCP_URL="http://${MCP_HOST}:${MCP_PARTNER_PORT}/mcp"
fi

# 控制台是 React 构建产物：没有 app/web/index.html 时先构建一次
if [ ! -f app/web/index.html ]; then
  echo "[dev] 构建控制台（web/ → app/web/）…"
  ( cd web && npm install --no-audit --no-fund && npm run build ) || echo "[dev] 控制台构建失败，静态页可能不可用"
fi

echo "[dev] 平台：http://${HOST}:${PORT}"
echo "[dev] 模型没配时对话会被拒绝，这是设计而不是故障"
.venv/bin/uvicorn app.main:app --host "$HOST" --port "$PORT" --log-level "${LOG_LEVEL:-info}" "$@"