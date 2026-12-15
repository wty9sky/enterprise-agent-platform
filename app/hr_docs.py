"""HR 文档库：图文原文、无损切块、增量向量化与检索。

文档原文保存在业务库的 `hr_documents`，分块与向量复用平台 `plat_chunks`。
同一文档按内容指纹判断是否需要重建；未变化则直接跳过，避免重复更新。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.contextual import ContextualEnricher
from app.knowledge_index import (
    build_asset_chunks,
    build_chunks,
    content_fingerprint,
)
from app.knowledge_versioning import apply_changes, plan_changes
from app.multimodal import MultimodalService

logger = logging.getLogger("agentplatform.hr_docs")

_DIM = 96
_MAX_CHARS = 720
_OVERLAP = 80


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _fingerprint(org_id: str, title: str, text: str, images: list[str]) -> str:
    return content_fingerprint("hrdoc-v2", org_id, title, text, images)


def doc_id(org_id: str, title: str) -> str:
    raw = f"{org_id}:{title.strip()}".encode("utf-8")
    return "hrdoc-" + hashlib.sha1(raw).hexdigest()[:16]


def resolve_document_id(
    db_path: Path,
    org_id: str,
    title: str,
    document_id: str | None = None,
) -> str:
    """解析稳定文档 ID：显式 ID 优先，其次历史标题映射，最后按标题生成。"""
    if not db_path.exists():
        if document_id:
            raise ValueError("documentId 不存在或不属于当前组织")
        return doc_id(org_id, title)
    with _connect(db_path) as conn:
        if document_id:
            row = conn.execute(
                "SELECT doc_id FROM hr_documents WHERE org_id = ? AND doc_id = ?",
                (org_id, document_id),
            ).fetchone()
            if row is None:
                raise ValueError("documentId 不存在或不属于当前组织")
            return str(row["doc_id"])
        row = conn.execute(
            "SELECT doc_id FROM hr_doc_titles WHERE org_id = ? AND title = ?",
            (org_id, title.strip()),
        ).fetchone()
        if row is None:
            row = conn.execute(
                "SELECT doc_id FROM hr_documents WHERE org_id = ? AND title = ? "
                "ORDER BY updated_at DESC LIMIT 1",
                (org_id, title.strip()),
            ).fetchone()
        if row is not None:
            return str(row["doc_id"])
    return doc_id(org_id, title)


def register_title_alias(db_path: Path, org_id: str, identifier: str, title: str) -> None:
    """登记标题到稳定 ID 的映射，标题修改后仍可找回原文档。"""
    if not db_path.exists():
        return
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT INTO hr_doc_titles (org_id, title, doc_id) VALUES (?, ?, ?) "
            "ON CONFLICT(org_id, title) DO UPDATE SET doc_id = excluded.doc_id",
            (org_id, title.strip(), identifier),
        )
        conn.commit()


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[。！？!?；;])\s*|\n+", text)
    return [part.strip() for part in parts if part.strip()]


def chunk_text(text: str) -> list[str]:
    """按段落/句号切块，长句只在硬边界拆分，并保留 overlap；原文不做截断。"""
    text = text.strip()
    if not text:
        return []
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    chunks: list[str] = []
    for paragraph in paragraphs:
        if len(paragraph) <= _MAX_CHARS:
            chunks.append(paragraph)
            continue
        buffer = ""
        for sentence in _sentences(paragraph):
            if len(sentence) > _MAX_CHARS:
                if buffer:
                    chunks.append(buffer)
                    buffer = buffer[-_OVERLAP:]
                start = 0
                while start < len(sentence):
                    piece = sentence[start : start + _MAX_CHARS]
                    chunks.append((buffer + piece).strip())
                    buffer = piece[-_OVERLAP:]
                    start += _MAX_CHARS - _OVERLAP
                continue
            candidate = f"{buffer}\n{sentence}".strip() if buffer else sentence
            if len(candidate) <= _MAX_CHARS:
                buffer = candidate
            else:
                chunks.append(buffer)
                buffer = (buffer[-_OVERLAP:] + "\n" + sentence).strip()
        if buffer:
            chunks.append(buffer)
    return chunks


def _vector(text: str) -> list[float]:
    """稳定的确定性词袋向量；无外部 embedding 模型时仍可写入并检索向量列。"""
    values = [0.0] * _DIM
    for token in re.findall(r"[\u4e00-\u9fff]|[a-zA-Z0-9]+", text.lower()):
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        index = int.from_bytes(digest[:2], "big") % _DIM
        values[index] += 1.0
    norm = sum(value * value for value in values) ** 0.5
    return [round(value / norm, 6) for value in values] if norm else values


def _cosine(left: list[float], right: list[float]) -> float:
    if not left or not right:
        return 0.0
    return sum(a * b for a, b in zip(left, right))


def _attach_doc_fields(item: dict[str, Any]) -> dict[str, Any]:
    item.update(
        {
            "documentId": item.get("doc_id"),
            "chunkCount": item.get("chunk_count"),
            "imageCount": item.get("image_count"),
            "updatedAt": item.get("updated_at"),
            "contentHash": item.get("content_hash"),
        }
    )
    return item


def list_documents(db_path: Path, org_id: str) -> list[dict[str, Any]]:
    if not db_path.exists():
        return []
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT doc_id, title, kind, content_hash, chunk_count, image_count, updated_at "
            "FROM hr_documents WHERE org_id = ? ORDER BY updated_at DESC",
            (org_id,),
        ).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        item = _attach_doc_fields(dict(row))
        doc = get_document(db_path, org_id, str(item["doc_id"]))
        item["preview"] = str((doc or {}).get("text") or "")[:240]
        result.append(item)
    return result


def get_document(db_path: Path, org_id: str, document_id: str) -> dict[str, Any] | None:
    if not db_path.exists():
        return None
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM hr_documents WHERE org_id = ? AND doc_id = ?", (org_id, document_id)
        ).fetchone()
    if row is None:
        return None
    item = _attach_doc_fields(dict(row))
    content = json.loads(item.pop("content_json", "{}") or "{}")
    item["text"] = str(content.get("text") or "")
    item["images"] = list(content.get("images") or [])
    item["assets"] = list(content.get("assets") or [])
    return item


async def import_document(
    platform: Any,
    db_path: Path,
    org_id: str,
    title: str,
    text: str,
    images: list[str] | None = None,
    assets: list[dict[str, Any]] | None = None,
    document_id: str | None = None,
) -> dict[str, Any]:
    title = title.strip() or "未命名文档"
    text = str(text or "")
    images = [str(item) for item in (images or []) if str(item).startswith("data:image/")]
    identifier = resolve_document_id(db_path, org_id, title, document_id)
    fingerprint = _fingerprint(org_id, title, text, images)
    existing = get_document(db_path, org_id, identifier)
    if existing and existing.get("content_hash") == fingerprint:
        return {
            "documentId": identifier,
            "title": title,
            "status": "skipped",
            "reason": "内容未变化，已跳过重复向量化",
            "chunks": int(existing.get("chunk_count") or 0),
            "images": int(existing.get("image_count") or 0),
        }

    multimodal = MultimodalService()
    ocr_texts = await multimodal.ocr_images(images)
    all_assets: list[dict[str, Any]] = [
        {
            "kind": "image",
            "ref": f"image://{identifier}/{index}",
            "caption": (
                f"{title} 图片 {index + 1}"
                + (f" · {ocr_texts[index][:200]}" if ocr_texts[index] else "")
            ),
            "ocrText": ocr_texts[index],
        }
        for index in range(len(images))
    ]
    for index, asset in enumerate(assets or []):
        if not isinstance(asset, dict):
            continue
        kind = str(asset.get("kind") or "asset")
        all_assets.append(
            {
                "kind": kind,
                "ref": str(asset.get("ref") or f"{kind}://{identifier}/{index}"),
                "caption": str(asset.get("caption") or ""),
            }
        )

    chunks = build_chunks(text, title, identifier)
    next_no = max((chunk.chunk_no for chunk in chunks), default=-1) + 1
    chunks.extend(build_asset_chunks(all_assets, title, identifier, next_no))

    plan = await plan_changes(platform.db, org_id, identifier, chunks)
    if plan.prepared:
        contexts = await ContextualEnricher().enrich(chunks, title)
        for item in plan.prepared:
            context = contexts.get(item.chunk.id)
            if context:
                item.chunk.context_text = context
    vision_vectors = await multimodal.vision_embeddings(images)
    vision_by_index = {
        index: vector for index, vector in enumerate(vision_vectors) if vector
    }
    vectors: dict[str, list[float]] = {}
    for item in plan.prepared:
        if not item.needs_embedding:
            continue
        vector = _vector(f"{item.chunk.context_text}\n{item.chunk.content}".strip())
        if item.chunk.asset_kind == "image" and item.chunk.asset_ref:
            match = re.search(r"/(\d+)$", item.chunk.asset_ref)
            index = int(match.group(1)) if match else -1
            if index in vision_by_index:
                vector = MultimodalService.blend(
                    vector, vision_by_index[index], multimodal.vision_weight
                )
        vectors[item.id] = vector

    result = await apply_changes(
        platform.db,
        org_id,
        identifier,
        title,
        plan,
        vectors,
        "hash-96",
        actor="hr-workbench",
        reason="document import",
    )

    now = _now()
    current_indexed = sum(
        1 for row in plan.reused if row.get("chunk_type") != "parent"
    ) + sum(1 for item in plan.prepared if item.chunk.chunk_type != "parent")

    content_json = json.dumps(
        {"text": text, "images": images, "assets": all_assets}, ensure_ascii=False
    )
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT INTO hr_documents (doc_id, org_id, title, kind, content_json, content_hash, "
            "chunk_count, image_count, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(doc_id) DO UPDATE SET title=excluded.title, kind=excluded.kind, "
            "content_json=excluded.content_json, content_hash=excluded.content_hash, "
            "chunk_count=excluded.chunk_count, image_count=excluded.image_count, updated_at=excluded.updated_at",
            (
                identifier,
                org_id,
                title,
                "图文" if images else ("多模态" if all_assets else "文档"),
                content_json,
                fingerprint,
                current_indexed,
                len(images),
                (existing or {}).get("created_at") or now,
                now,
            ),
        )
        conn.commit()
    register_title_alias(db_path, org_id, identifier, title)

    return {
        "documentId": identifier,
        "title": title,
        "status": "indexed" if not existing else "updated",
        "version": result["docVersion"],
        "changeId": result["changeId"],
        "chunks": current_indexed,
        "parentChunks": sum(1 for item in plan.prepared if item.chunk.chunk_type == "parent"),
        "assetChunks": len(all_assets),
        "images": len(images),
        "fullTextChars": len(text),
        "vectorStore": "plat_chunks",
        "ocr": "enabled" if multimodal.ocr_configured else "disabled",
        "visionEmbedding": "enabled" if multimodal.vision_configured else "disabled",
    }


async def search_documents(platform: Any, db_path: Path, org_id: str, query: str, limit: int = 5) -> dict[str, Any]:
    query = (query or "").strip()
    if not query:
        return {"hits": [], "mode": "empty"}

    select_sql = (
        "SELECT doc_id, chunk_no, content, embedding_json, chunk_type, parent_chunk_id, "
        "context_text, asset_kind, asset_ref FROM plat_chunks "
        "WHERE org_id = ? AND doc_id LIKE 'hrdoc-%' AND chunk_type IN ('child','asset') "
        "AND status = ? AND valid_to IS NULL"
    )
    rows = await platform.db.fetch(select_sql, (org_id, "active"))

    query_vector = _vector(query)
    hits: list[dict[str, Any]] = []
    for row in rows:
        try:
            vector = json.loads(row["embedding_json"] or "[]")
        except json.JSONDecodeError:
            vector = []
        score = _cosine(query_vector, vector)
        if score <= 0:
            haystack = f"{row['content']} {row['context_text'] or ''}"
            score = float(
                sum(
                    1.0
                    for token in re.findall(r"[\u4e00-\u9fff]{2,}|[a-zA-Z0-9]+", query)
                    if token in haystack
                )
            )
        if score > 0:
            hits.append(
                {
                    "documentId": row["doc_id"],
                    "chunkNo": row["chunk_no"],
                    "content": row["content"],
                    "context": row["context_text"] or "",
                    "parentId": row["parent_chunk_id"] or "",
                    "assetKind": row["asset_kind"] or "",
                    "assetRef": row["asset_ref"] or "",
                    "score": round(score, 4),
                }
            )
    hits.sort(key=lambda item: item["score"], reverse=True)
    top = hits[: max(1, min(limit, 20))]

    parent_ids = list({hit["parentId"] for hit in top if hit["parentId"]})
    parents: dict[str, str] = {}
    if parent_ids:
        placeholders = ",".join("?" for _ in parent_ids)
        parent_rows = await platform.db.fetch(
            f"SELECT id, content FROM plat_chunks WHERE org_id = ? AND id IN ({placeholders})",
            (org_id, *parent_ids),
        )
        parents = {str(row["id"]): str(row["content"]) for row in parent_rows}
    for hit in top:
        hit["parentContent"] = parents.get(hit["parentId"], "")

    return {"hits": top, "mode": "vector", "dim": _DIM, "parentContext": True}


async def rename_document(
    platform: Any,
    db_path: Path,
    org_id: str,
    document_id: str,
    title: str,
) -> dict[str, Any]:
    """重命名文档但保留 doc_id 与版本链，仅生成一次新的内容版本。"""
    if not db_path.exists():
        raise ValueError("文档不存在")
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT content_json FROM hr_documents WHERE org_id = ? AND doc_id = ?",
            (org_id, document_id),
        ).fetchone()
    if row is None:
        raise ValueError("文档不存在")
    try:
        content = json.loads(row["content_json"] or "{}")
    except json.JSONDecodeError:
        content = {}
    return await import_document(
        platform,
        db_path,
        org_id,
        title,
        str(content.get("text") or ""),
        [str(item) for item in (content.get("images") or [])],
        [item for item in (content.get("assets") or []) if isinstance(item, dict)],
        document_id=document_id,
    )


async def delete_document(platform: Any, db_path: Path, org_id: str, document_id: str) -> bool:
    """删除原文与其全部分块，并留下索引事件。"""
    if not db_path.exists():
        return False
    with _connect(db_path) as conn:
        cursor = conn.execute(
            "DELETE FROM hr_documents WHERE org_id = ? AND doc_id = ?", (org_id, document_id)
        )
        conn.execute("DELETE FROM hr_doc_titles WHERE org_id = ? AND doc_id = ?", (org_id, document_id))
        conn.commit()
        if cursor.rowcount == 0:
            return False

    await platform.db.execute(
        "UPDATE plat_chunks SET status='stale' WHERE org_id = ? AND doc_id = ?",
        (org_id, document_id),
    )
    await platform.db.execute(
        "DELETE FROM plat_chunks WHERE org_id = ? AND doc_id = ? AND status='stale'",
        (org_id, document_id),
    )
    now = _now()
    await platform.db.execute(
        "INSERT INTO plat_index_events (id, org_id, doc_id, event_type, status, attempts, "
        "last_error, payload_json, created_at, updated_at) "
        "VALUES (?, ?, ?, 'delete', 'done', 1, '', '{}', ?, ?)",
        (f"ev-{uuid4().hex[:12]}", org_id, document_id, now, now),
    )
    return True
