"""示例第三方 MCP 服务端（知识库检索）。

用来验证“接入外部 MCP”这条链路：独立进程、独立端口、Bearer 鉴权，
平台通过注册表添加后即可发现并调用工具。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations
from starlette.requests import Request
from starlette.responses import JSONResponse

SERVER_VERSION = "1.0.0"
_STARTED_AT = time.time()
_DEFAULT_TOKEN = "demo-partner-token"


def _knowledge_dir() -> Path:
    return Path(os.environ.get("KNOWLEDGE_DIR", "data/knowledge")).resolve()


def _headers(ctx: Context | None) -> dict[str, str]:
    if ctx is None:
        return {}
    return {str(k).lower(): str(v) for k, v in (ctx.headers or {}).items()}


def _authorized(ctx: Context | None) -> bool:
    token = os.environ.get("PARTNER_MCP_TOKEN", _DEFAULT_TOKEN)
    return _headers(ctx).get("authorization", "") == f"Bearer {token}"


def _documents() -> list[tuple[str, str]]:
    root = _knowledge_dir()
    if not root.exists():
        return []
    docs: list[tuple[str, str]] = []
    for path in sorted(root.glob("*.md")):
        try:
            docs.append((path.name, path.read_text(encoding="utf-8")))
        except OSError:
            continue
    return docs


server = MCPServer(
    "partner-knowledge",
    version=SERVER_VERSION,
    instructions="第三方知识库：退款政策、SLA、产品目录。需要 Bearer 鉴权。",
)


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="在第三方知识库中检索与问题最相关的段落")
def search_knowledge(query: str, limit: int = 3, ctx: Context | None = None) -> str:
    if not _authorized(ctx):
        return "[denied] Bearer 凭证缺失或无效"
    if not query.strip():
        return "[denied] 查询词为空"
    wanted = max(1, min(int(limit), 5))
    scored: list[tuple[int, str, str]] = []
    for name, text in _documents():
        score = text.lower().count(query.lower())
        if score == 0:
            # 按字符片段兜底，中文查询也能命中
            score = sum(1 for char in set(query) if char.strip() and char in text)
        scored.append((score, name, text))
    scored.sort(reverse=True)
    picked = [item for item in scored if item[0] > 0][:wanted]
    if not picked:
        return f"[empty] 知识库中没有命中「{query}」的段落"
    lines = [f"查询：{query}，命中 {len(picked)} 篇"]
    for score, name, text in picked:
        snippet = text.strip().split("\n\n")
        body = "\n\n".join(snippet[:3])[:800]
        lines.append(f"\n## {name}（相关度 {score}）\n{body}")
    return "\n".join(lines)


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="列出第三方知识库的文档目录")
def list_sources(ctx: Context | None = None) -> str:
    if not _authorized(ctx):
        return "[denied] Bearer 凭证缺失或无效"
    docs = _documents()
    return json.dumps(
        [{"name": name, "chars": len(text)} for name, text in docs],
        ensure_ascii=False,
    )


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="第三方知识库服务状态")
def partner_health(ctx: Context | None = None) -> str:
    return json.dumps(
        {
            "service": "partner-knowledge",
            "version": SERVER_VERSION,
            "uptimeSeconds": round(time.time() - _STARTED_AT, 1),
            "documents": len(_documents()),
            "authenticated": _authorized(ctx),
        },
        ensure_ascii=False,
    )


@server.custom_route("/healthz", methods=["GET"])
async def healthz(request: Request) -> JSONResponse:
    return JSONResponse(
        {
            "status": "ok",
            "service": "partner-knowledge",
            "version": SERVER_VERSION,
            "documents": len(_documents()),
        }
    )