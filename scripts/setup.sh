#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -x .venv/bin/python ]; then
  echo "[setup] 创建 Python 虚拟环境..."
  if command -v uv >/dev/null 2>&1; then
    uv venv --python 3.11 .venv
  else
    python3.11 -m venv .venv
  fi
fi

echo "[setup] 安装后端依赖..."
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -e ".[dev]"

if [ ! -d web/node_modules ]; then
  echo "[setup] 安装前端依赖..."
  (cd web && npm install --no-audit --no-fund)
fi

echo "[setup] 完成。运行 npm run dev 启动完整服务。"
