"""向量检索：embedding 注册表 + 知识库分块入库 + 混合检索。

设计取舍：

- 向量模型和对话模型一样是"平台级资源"，只有平台管理员能配；没配就退化为
  关键词检索，并显式标记 `degraded=true`，不假装有语义。
- PostgreSQL + pgvector 时用 `<=>` 余弦距离在库里排序；SQLite（本地/测试）
  没有扩展，就取候选集在 Python 里算余弦，保证同一套代码两种环境都能跑。
- 检索是"关键词 + 向量"的混合：先用关键词收窄（可选），再按向量排序，
  同一个分数口径返回，前端不需要知道后端是哪种。
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from agentscope.tool import FunctionTool

from app.config import settings
from app.contextual import ContextualEnricher
from app.crypto import decrypt, encrypt
from app.knowledge_index import build_chunks
from app.knowledge_versioning import apply_changes, plan_changes
from app.rerank import RerankService
from app.tenancy import TenantContext
from app.vector_stores import VectorHit, create_vector_store

logger = logging.getLogger("agentplatform.vector")

MAX_CHUNK_CHARS = 900
MIN_CHUNK_CHARS = 120
DEFAULT_DIM = 1024


# ---------------------------------------------------------------------------
# 向量模型注册表
# ---------------------------------------------------------------------------
@dataclass
class EmbeddingConfig:
    id: str
    name: str
    provider: str
    model: str
    base_url: str
    api_key: str
    dim: int


class EmbeddingRepository:
    def __init__(self, db: Any) -> None:
        self.db = db

    async def list(self) -> list[dict[str, Any]]:
        rows = await self.db.fetch(
            "SELECT * FROM plat_embedding_models ORDER BY is_default DESC, created_at"
        )
        return [self._public(row) for row in rows]

    async def get_raw(self, model_id: str | None = None) -> EmbeddingConfig | None:
        if model_id:
            row = await self.db.fetchrow("SELECT * FROM plat_embedding_models WHERE id = ?", (model_id,))
        else:
            row = await self.db.fetchrow(
                "SELECT * FROM plat_embedding_models WHERE enabled = 1 "
                "ORDER BY is_default DESC, created_at LIMIT 1"
            )
        if row is None:
            return None
        return EmbeddingConfig(
            id=row["id"],
            name=row["name"],
            provider=row["provider"],
            model=row["model"],
            base_url=row["base_url"],
            api_key=decrypt(row.get("api_key_enc") or ""),
            dim=int(row["dim"] or DEFAULT_DIM),
        )

    async def create(
        self, *, name: str, provider: str, model: str, base_url: str, api_key: str, dim: int, is_default: bool
    ) -> dict[str, Any]:
        model_id = f"e-{uuid4().hex[:10]}"
        now = _now()
        await self.db.execute(
            "INSERT INTO plat_embedding_models (id, name, provider, model, base_url, api_key_enc, "
            "dim, enabled, is_default, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)",
            (model_id, name, provider, model, base_url, encrypt(api_key), dim, int(is_default), now, now),
        )
        if is_default:
            await self.set_default(model_id)
        return (await self._public_by_id(model_id)) or {}

    async def set_default(self, model_id: str) -> None:
        await self.db.execute("UPDATE plat_embedding_models SET is_default = 0")
        await self.db.execute(
            "UPDATE plat_embedding_models SET is_default = 1, enabled = 1, updated_at = ? WHERE id = ?",
            (_now(), model_id),
        )

    async def delete(self, model_id: str) -> bool:
        row = await self.db.fetchrow("SELECT 1 AS ok FROM plat_embedding_models WHERE id = ?", (model_id,))
        if row is None:
            return False
        await self.db.execute("DELETE FROM plat_embedding_models WHERE id = ?", (model_id,))
        return True

    async def _public_by_id(self, model_id: str) -> dict[str, Any] | None:
        row = await self.db.fetchrow("SELECT * FROM plat_embedding_models WHERE id = ?", (model_id,))
        return self._public(row) if row else None

    @staticmethod
    def _public(row: dict[str, Any]) -> dict[str, Any]:
        key = decrypt(row.get("api_key_enc") or "")
        return {
            "id": row["id"],
            "name": row["name"],
            "provider": row["provider"],
            "model": row["model"],
            "baseUrl": row["base_url"],
            "dim": row["dim"],
            "enabled": bool(row["enabled"]),
            "isDefault": bool(row["is_default"]),
            "hasApiKey": bool(key),
            "apiKeyMasked": (key[:4] + "…" + key[-4:]) if len(key) > 8 else ("****" if key else ""),
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }


# ---------------------------------------------------------------------------
# 检索
# ---------------------------------------------------------------------------
@dataclass
class SearchHit:
    source: str
    doc_id: str
    chunk_no: int
    content: str
    score: float
    parent_id: str = ""
    context: str = ""
    parent_content: str = ""
    asset_kind: str = ""
    asset_ref: str = ""


class VectorService:
    def __init__(self, db: Any, embeddings: EmbeddingRepository, knowledge_dir: Path | None = None) -> None:
        self.db = db
        self.embeddings = embeddings
        self.knowledge_dir = knowledge_dir or (settings.workspace_root.parent / "knowledge")
        self.vector_store = create_vector_store()
        self.reranker = RerankService()
        self.contextual = ContextualEnricher()

    # ---- 文本向量化 ----------------------------------------------------
    async def embed(self, texts: list[str]) -> list[list[float]]:
        """调用 embedding 接口；没有配置向量模型时抛 `NoEmbeddingModel`。"""
        config = await self.embeddings.get_raw()
        if config is None:
            raise NoEmbeddingModel("未配置向量模型")
        payload = {"model": config.model, "input": texts}
        headers = {"Authorization": f"Bearer {config.api_key}"} if config.api_key else {}
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                f"{config.base_url.rstrip('/')}/embeddings", json=payload, headers=headers
            )
            response.raise_for_status()
            data = response.json()
        items = data.get("data") or []
        vectors = [item.get("embedding") for item in sorted(items, key=lambda x: x.get("index", 0))]
        if not vectors or len(vectors) != len(texts):
            raise VectorError("embedding 返回数量不匹配")
        return [[float(value) for value in vector] for vector in vectors]

    # ---- 入库 ----------------------------------------------------------
    async def reindex(self, org_id: str) -> dict[str, Any]:
        """把 knowledge 目录下的 Markdown 切块并写入向量；段落级增量、单事务原子切换。"""
        documents = sorted(self.knowledge_dir.glob("*.md")) if self.knowledge_dir.exists() else []
        if not documents:
            return {"orgId": org_id, "documents": 0, "chunks": 0, "degraded": True, "reason": "知识库为空"}

        config = await self.embeddings.get_raw()
        model_id = config.id if config else "hash-96"

        plans: list[tuple[str, str, Any]] = []
        embed_inputs: list[str] = []
        embed_targets: list[str] = []
        for path in documents:
            text = path.read_text(encoding="utf-8")
            doc_hash = _doc_hash(path)
            chunks = build_chunks(text, path.stem, doc_hash)
            plan = await plan_changes(self.db, org_id, doc_hash, chunks)
            if plan.prepared:
                contexts = await self.contextual.enrich(chunks, path.stem)
                for item in plan.prepared:
                    context = contexts.get(item.chunk.id)
                    if context:
                        item.chunk.context_text = context
            plans.append((doc_hash, path.name, plan))
            for item in plan.prepared:
                if item.needs_embedding:
                    embed_inputs.append(f"{item.chunk.context_text}\n{item.chunk.content}".strip())
                    embed_targets.append(item.id)

        try:
            vectors = await self.embed(embed_inputs)
            degraded = False
            reason = ""
        except NoEmbeddingModel:
            vectors = []
            degraded = True
            reason = "未配置向量模型，已跳过向量化"
        except Exception as exc:
            vectors = []
            degraded = True
            reason = f"向量化失败：{type(exc).__name__}: {exc}"
            logger.warning("知识库向量化失败：%s", exc)

        vectors_by_id = {
            target: vectors[index]
            for index, target in enumerate(embed_targets[: len(vectors)])
        }
        prepared_count = 0
        parent_count = 0
        embedded_count = 0
        for doc_hash, source, plan in plans:
            result = await apply_changes(
                self.db,
                org_id,
                doc_hash,
                source,
                plan,
                vectors_by_id,
                model_id,
                actor="system",
                reason="reindex",
            )
            prepared_count += sum(
                1 for item in plan.prepared if item.chunk.chunk_type != "parent"
            )
            parent_count += sum(
                1 for item in plan.prepared if item.chunk.chunk_type == "parent"
            )
            embedded_count += int(result["embedded"])

        return {
            "orgId": org_id,
            "documents": len(documents),
            "chunks": prepared_count,
            "parentChunks": parent_count,
            "embedded": embedded_count,
            "degraded": degraded,
            "reason": reason,
        }

    async def _store_pg_vector(self, chunk_id: str, vector: list[float]) -> None:
        if self.db.dialect != "postgres":
            return
        try:
            literal = "[" + ",".join(f"{value:.6f}" for value in vector) + "]"
            async with self.db._pg_pool.acquire() as conn:
                await conn.execute(
                    "UPDATE plat_chunks SET embedding = $1::vector WHERE id = $2", literal, chunk_id
                )
        except Exception:
            logger.debug("写入 pgvector 失败，回退到 JSON 余弦", exc_info=True)

    # ---- 检索 ----------------------------------------------------------
    async def search(self, org_id: str, query: str, limit: int = 5) -> dict[str, Any]:
        query = (query or "").strip()
        if not query:
            return {"hits": [], "degraded": False, "mode": "empty"}
        limit = max(1, min(limit, 20))

        try:
            vector = (await self.embed([query]))[0]
        except NoEmbeddingModel:
            keyword_hits = await self._keyword_search(org_id, query, limit)
            await self._fill_parent_context(org_id, keyword_hits)
            return {
                "hits": _as_dicts(keyword_hits),
                "degraded": True,
                "mode": "keyword",
                "reason": "未配置向量模型",
                "rerank": "heuristic",
            }
        except Exception as exc:
            logger.warning("查询向量化失败，退回关键词：%s", exc)
            keyword_hits = await self._keyword_search(org_id, query, limit)
            await self._fill_parent_context(org_id, keyword_hits)
            return {
                "hits": _as_dicts(keyword_hits),
                "degraded": True,
                "mode": "keyword",
                "reason": str(exc),
                "rerank": "heuristic",
            }

        candidate_limit = min(limit * 3, 40)
        vector_hits = await self._external_vector_search(org_id, vector, candidate_limit)
        if not vector_hits:
            if self.db.dialect == "postgres":
                vector_hits = await self._pgvector_search(org_id, vector, candidate_limit)
            if not vector_hits:
                vector_hits = await self._python_vector_search(org_id, vector, candidate_limit)
        keyword_hits = await self._keyword_search(org_id, query, candidate_limit)
        if not vector_hits and not keyword_hits:
            return {
                "hits": [],
                "degraded": True,
                "mode": "keyword",
                "reason": "向量索引为空，已退回关键词检索",
                "rerank": "heuristic",
            }

        fused = self._fuse_and_rerank(vector_hits, keyword_hits, query, candidate_limit)
        rerank_mode = await self._rerank(query, fused)
        fused = fused[:limit]
        await self._fill_parent_context(org_id, fused)
        return {
            "hits": _as_dicts(fused),
            "degraded": False,
            "mode": "vector",
            "fusion": "vector+keyword",
            "rerank": rerank_mode,
        }

    async def _external_vector_search(
        self, org_id: str, vector: list[float], limit: int
    ) -> list[SearchHit]:
        store = self.vector_store
        try:
            if not await store.health():
                return []
            candidates = await store.search(org_id, vector, limit)
            return await self._hits_from_candidates(org_id, candidates)
        except Exception as exc:
            logger.warning("外部向量库检索失败，回退内置检索：%s", exc)
            return []

    async def _hits_from_candidates(
        self, org_id: str, candidates: list[VectorHit]
    ) -> list[SearchHit]:
        if not candidates:
            return []
        ids = [item.id for item in candidates]
        placeholders = ",".join("?" for _ in ids)
        rows = await self.db.fetch(
            "SELECT id, source, doc_id, chunk_no, content, parent_chunk_id, context_text, "
            "asset_kind, asset_ref FROM plat_chunks "
            f"WHERE org_id = ? AND id IN ({placeholders}) AND status = 'active' AND valid_to IS NULL "
            "AND chunk_type IN ('child','asset')",
            (org_id, *ids),
        )
        scores = {item.id: item.score for item in candidates}
        hits: list[SearchHit] = []
        for row in rows:
            hit = self._hit_from_row(row)
            hit.score = round(scores.get(str(row["id"]), 0.0), 4)
            hits.append(hit)
        hits.sort(key=lambda hit: hit.score, reverse=True)
        return hits

    @staticmethod
    def _fuse_and_rerank(
        vector_hits: list[SearchHit], keyword_hits: list[SearchHit], query: str, limit: int
    ) -> list[SearchHit]:
        """向量召回与关键词召回融合，按查询词覆盖率做轻量 rerank。"""
        merged: dict[tuple[str, int], dict[str, Any]] = {}
        for hit in vector_hits:
            merged[(hit.doc_id, hit.chunk_no)] = {"hit": hit, "vector": hit.score, "keyword": 0.0}
        for hit in keyword_hits:
            key = (hit.doc_id, hit.chunk_no)
            if key in merged:
                merged[key]["keyword"] = hit.score
            else:
                merged[key] = {"hit": hit, "vector": 0.0, "keyword": hit.score}

        words = [word for word in re.split(r"\s+", query) if len(word) >= 2][:8]
        result: list[SearchHit] = []
        for entry in merged.values():
            hit = entry["hit"]
            haystack = f"{hit.content} {hit.context}".lower()
            coverage = (
                sum(1 for word in words if word.lower() in haystack) / len(words) if words else 0.0
            )
            score = 0.7 * entry["vector"] + 0.3 * (0.5 * entry["keyword"] + 0.5 * coverage)
            result.append(
                SearchHit(
                    source=hit.source,
                    doc_id=hit.doc_id,
                    chunk_no=hit.chunk_no,
                    content=hit.content,
                    score=round(score, 4),
                    parent_id=hit.parent_id,
                    context=hit.context,
                    parent_content=hit.parent_content,
                    asset_kind=hit.asset_kind,
                    asset_ref=hit.asset_ref,
                )
            )
        result.sort(key=lambda item: item.score, reverse=True)
        return result[:limit]

    async def _rerank(self, query: str, hits: list[SearchHit]) -> str:
        """用模型分数覆盖启发式分数；模型不可用则保持原排序。"""
        if not hits:
            return "heuristic"
        documents = [f"{hit.context}\n{hit.content}".strip() for hit in hits]
        scores = await self.reranker.rerank(query, documents)
        if scores is None:
            return "heuristic"
        for hit, score in zip(hits, scores):
            hit.score = round(score, 4)
        hits.sort(key=lambda item: item.score, reverse=True)
        return "model"

    async def _fill_parent_context(self, org_id: str, hits: list[SearchHit]) -> None:
        parent_ids = list({hit.parent_id for hit in hits if hit.parent_id})
        if not parent_ids:
            return
        placeholders = ",".join("?" for _ in parent_ids)
        rows = await self.db.fetch(
            f"SELECT id, content FROM plat_chunks WHERE org_id = ? AND id IN ({placeholders})",
            (org_id, *parent_ids),
        )
        parents = {str(row["id"]): str(row["content"]) for row in rows}
        for hit in hits:
            hit.parent_content = parents.get(hit.parent_id, "")

    async def _pgvector_search(self, org_id: str, vector: list[float], limit: int) -> list[SearchHit]:
        literal = "[" + ",".join(f"{value:.6f}" for value in vector) + "]"
        try:
            async with self.db._pg_pool.acquire() as conn:
                rows = await conn.fetch(
                    "SELECT source, doc_id, chunk_no, content, parent_chunk_id, context_text, "
                    "asset_kind, asset_ref, 1 - (embedding <=> $1::vector) AS score "
                    "FROM plat_chunks WHERE org_id = $2 AND embedding IS NOT NULL "
                    "AND status = 'active' AND valid_to IS NULL AND chunk_type IN ('child','asset') "
                    "ORDER BY embedding <=> $1::vector LIMIT $3",
                    literal,
                    org_id,
                    limit,
                )
        except Exception:
            return []
        hits = [self._hit_from_row(row) for row in rows]
        for hit, row in zip(hits, rows):
            hit.score = round(float(row["score"]), 4)
        return hits

    async def _python_vector_search(self, org_id: str, vector: list[float], limit: int) -> list[SearchHit]:
        rows = await self.db.fetch(
            "SELECT source, doc_id, chunk_no, content, embedding_json, parent_chunk_id, "
            "context_text, asset_kind, asset_ref FROM plat_chunks "
            "WHERE org_id = ? AND embedding_json != '' AND status = 'active' AND valid_to IS NULL "
            "AND chunk_type IN ('child','asset') ORDER BY doc_id, chunk_no LIMIT 5000",
            (org_id,),
        )
        scored: list[SearchHit] = []
        for row in rows:
            try:
                stored = json.loads(row["embedding_json"])
            except Exception:
                continue
            hit = self._hit_from_row(row)
            hit.score = round(cosine(vector, stored), 4)
            scored.append(hit)
        scored.sort(key=lambda hit: hit.score, reverse=True)
        return scored[:limit]

    async def _keyword_search(self, org_id: str, query: str, limit: int) -> list[SearchHit]:
        select = (
            "SELECT source, doc_id, chunk_no, content, parent_chunk_id, context_text, "
            "asset_kind, asset_ref FROM plat_chunks "
        )
        where = "WHERE org_id = ? AND status = 'active' AND valid_to IS NULL AND chunk_type IN ('child','asset') AND "
        rows = await self.db.fetch(
            select + where + "content LIKE ? ORDER BY doc_id, chunk_no LIMIT ?",
            (org_id, f"%{query}%", limit),
        )
        if not rows:
            words = [word for word in re.split(r"\s+", query) if len(word) >= 2][:4]
            if words:
                clause = " OR ".join("content LIKE ?" for _ in words)
                rows = await self.db.fetch(
                    select + where + f"({clause}) ORDER BY doc_id, chunk_no LIMIT ?",
                    (org_id, *[f"%{word}%" for word in words], limit),
                )

        words = [word for word in re.split(r"\s+", query) if len(word) >= 2][:8]
        hits: list[SearchHit] = []
        for row in rows:
            hit = self._hit_from_row(row)
            haystack = f"{row['content']} {row['context_text'] or ''}".lower()
            hit.score = round(
                sum(1 for word in words if word.lower() in haystack) / len(words) if words else 0.0,
                4,
            )
            hits.append(hit)
        return hits

    @staticmethod
    def _hit_from_row(row: Any) -> SearchHit:
        return SearchHit(
            source=row["source"],
            doc_id=row["doc_id"],
            chunk_no=row["chunk_no"],
            content=row["content"],
            score=0.0,
            parent_id=row["parent_chunk_id"] or "",
            context=row["context_text"] or "",
            asset_kind=row["asset_kind"] or "",
            asset_ref=row["asset_ref"] or "",
        )

    async def stats(self, org_id: str) -> dict[str, Any]:
        rows = await self.db.fetch(
            "SELECT COUNT(*) AS chunks, COUNT(DISTINCT doc_id) AS docs, "
            "SUM(CASE WHEN chunk_type = 'parent' THEN 1 ELSE 0 END) AS parents, "
            "MAX(version) AS version FROM plat_chunks "
            "WHERE org_id = ? AND status = 'active' AND valid_to IS NULL",
            (org_id,),
        )
        events = await self.db.fetch(
            "SELECT status, COUNT(*) AS total FROM plat_index_events WHERE org_id = ? GROUP BY status",
            (org_id,),
        )
        models = await self.embeddings.list()
        first = rows[0] if rows else {}
        return {
            "orgId": org_id,
            "chunks": int(first.get("chunks") or 0),
            "parentChunks": int(first.get("parents") or 0),
            "documents": int(first.get("docs") or 0),
            "indexVersion": int(first.get("version") or 0),
            "indexEvents": {str(row["status"]): int(row["total"]) for row in events},
            "embeddingModels": models,
            "configured": bool(models and any(model["enabled"] for model in models)),
            "backend": "pgvector" if self.db.dialect == "postgres" else "python-cosine",
        }

    # ---- 工具 ---------------------------------------------------------
    def build_tools(self, ctx: TenantContext) -> list[FunctionTool]:
        async def knowledge_search(query: str, limit: int = 5) -> str:
            """在知识库里检索与问题最相关的段落（关键词 + 向量混合）。

            Args:
                query: 自然语言问题或关键词。
                limit: 返回段落数，1-20。
            """
            result = await self.search(ctx.org_id, query, limit)
            hits = result["hits"]
            if not hits:
                return f"知识库里没有命中「{query}」的内容。"
            head = "（混合检索）" if not result["degraded"] else f"（{result['mode']} 检索，降级：{result.get('reason', '')}）"
            body = "\n\n".join(
                "\n".join(
                    part
                    for part in (
                        f"[{hit['source']}#{hit['chunkNo']} score={hit['score']}]",
                        hit.get("context") or "",
                        hit["content"],
                        f"（父上下文：{hit['parentContent']}）" if hit.get("parentContent") else "",
                        f"（资产：{hit['assetKind']} {hit['assetRef']}）" if hit.get("assetRef") else "",
                    )
                    if part
                )
                for hit in hits
            )
            return f"{head}\n\n{body}"

        return [FunctionTool(knowledge_search, name="knowledge_search", is_read_only=True)]


def _as_dicts(hits: list[SearchHit]) -> list[dict[str, Any]]:
    return [
        {
            "source": hit.source,
            "docId": hit.doc_id,
            "chunkNo": hit.chunk_no,
            "content": hit.content,
            "score": hit.score,
            "context": hit.context,
            "parentContent": hit.parent_content,
            "assetKind": hit.asset_kind,
            "assetRef": hit.asset_ref,
        }
        for hit in hits
    ]


class NoEmbeddingModel(Exception):
    """没有配置可用的向量模型。"""


class VectorError(Exception):
    """向量化或检索过程中的错误。"""


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------
def chunk_text(text: str) -> list[str]:
    """按标题切片，再按长度切；保证每块不太长也不太短。"""
    sections = re.split(r"\n(?=## )", text.strip())
    chunks: list[str] = []
    for section in sections:
        section = section.strip()
        if not section:
            continue
        if len(section) <= MAX_CHUNK_CHARS:
            if len(section) >= MIN_CHUNK_CHARS or not chunks:
                chunks.append(section)
            continue
        for start in range(0, len(section), MAX_CHUNK_CHARS - 100):
            piece = section[start : start + MAX_CHUNK_CHARS].strip()
            if len(piece) >= MIN_CHUNK_CHARS:
                chunks.append(piece)
    return chunks


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def _doc_hash(path: Path) -> str:
    return hashlib.sha1(str(path.name).encode("utf-8")).hexdigest()[:12]


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")