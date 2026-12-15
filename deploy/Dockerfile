FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends ripgrep curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml README.md ./
COPY app ./app
COPY mcp_service ./mcp_service

RUN pip install --upgrade pip && pip install .

RUN useradd --create-home --uid 10001 app \
    && mkdir -p /data/workspaces /data/state /data/skills /data/snapshots \
    && chown -R app:app /data /app

USER app

ENV WORKSPACE_ROOT=/data/workspaces \
    SKILLS_ROOT=/data/skills \
    SNAPSHOT_ROOT=/data/snapshots \
    BUSINESS_DB_PATH=/data/business.db \
    SQLITE_PATH=/data/platform.db \
    HOST=0.0.0.0 \
    PORT=8080

EXPOSE 8080

HEALTHCHECK --interval=20s --timeout=3s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8080/api/health || exit 1

# One worker per pod: the in-process session lock is only meaningful inside a
# single event loop. Scale with replicas, not with --workers.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "1"]