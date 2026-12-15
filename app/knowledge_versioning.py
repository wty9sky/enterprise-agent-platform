"""知识库版本化索引。

职责：段落级增量 diff → 生成新版本块 → 单事务关闭旧版本并写入新版本 →
写审计事件与文档快照。关系库是唯一事实源，有效性由 valid_to 判定。
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.knowledge_index import IndexChunk
from app.vector_stores import VectorItem


@dataclass
class PlannedChunk:
    chunk: IndexChunk
    id: str
    chunk_key: str
    version: int
    parent_actual_id: str
    needs_embedding: bool


@dataclass
class VersionPlan:
    change_id: str
    now: str
    doc_version: int
    prepared: list[PlannedChunk] = field(default_factory=list)
    reused: list[dict[str, Any]] = field(default_factory=list)
    expired: list[dict[str, Any]] = field(default_factory=list)
    current_ids: list[str] = field(default_factory=list)


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="milliseconds")


def _to_millis(value: str) -> int:
    try:
        return int(datetime.fromisoformat(value).timestamp() * 1000)
    except ValueError:
        return 0


def _vector_hash(vector: list[float]) -> str:
    if not vector:
        return ""
    payload = json.dumps(vector, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:32]


def _key_for(doc_id: str, chunk: IndexChunk) -> str:
    return f"{doc_id}:{chunk.chunk_no}"


def _key_from_row(doc_id: str, row: dict[str, Any]) -> str:
    return str(row.get("chunk_key") or f"{doc_id}:{row.get('chunk_no', 0)}")


async def plan_changes(
    db: Any, org_id: str, doc_id: str, chunks: list[IndexChunk]
) -> VersionPlan:
    """计算段落级 diff；内容未变的段落直接复用，不产生新版本。"""
    active_rows = await db.fetch(
        "SELECT * FROM plat_chunks WHERE org_id = ? AND doc_id = ? "
        "AND valid_to IS NULL AND status = 'active'",
        (org_id, doc_id),
    )
    by_key = {_key_from_row(doc_id, row): row for row in active_rows}
    new_keys = {_key_for(doc_id, chunk) for chunk in chunks}

    snapshot = await db.fetchrow(
        "SELECT MAX(doc_version) AS version FROM plat_doc_snapshots WHERE org_id = ? AND doc_id = ?",
        (org_id, doc_id),
    )
    doc_version = int((snapshot or {}).get("version") or 0) + 1
    plan = VersionPlan(
        change_id=f"ch-{uuid.uuid4().hex[:12]}",
        now=_now(),
        doc_version=doc_version,
    )

    logical_ids: dict[str, str] = {}
    for chunk in chunks:
        key = _key_for(doc_id, chunk)
        old = by_key.get(key)
        if old is not None and str(old.get("content_hash") or "") == chunk.content_hash \
                and str(old.get("context_text") or "") == chunk.context_text:
            logical_ids[chunk.id] = str(old["id"])
            plan.reused.append(old)
        else:
            logical_ids[chunk.id] = f"ck-{uuid.uuid4().hex[:20]}"

    for chunk in chunks:
        key = _key_for(doc_id, chunk)
        old = by_key.get(key)
        if old is not None and str(old.get("content_hash") or "") == chunk.content_hash \
                and str(old.get("context_text") or "") == chunk.context_text:
            continue
        if old is not None:
            plan.expired.append(old)
        version = int(old.get("version") or 0) + 1 if old is not None else 1
        plan.prepared.append(
            PlannedChunk(
                chunk=chunk,
                id=logical_ids[chunk.id],
                chunk_key=key,
                version=version,
                parent_actual_id=logical_ids.get(chunk.parent_id, chunk.parent_id),
                needs_embedding=chunk.chunk_type != "parent",
            )
        )

    for key, old in by_key.items():
        if key not in new_keys:
            plan.expired.append(old)

    plan.current_ids = [str(row["id"]) for row in plan.reused]
    plan.current_ids.extend(item.id for item in plan.prepared)
    return plan


async def apply_changes(
    db: Any,
    org_id: str,
    doc_id: str,
    source: str,
    plan: VersionPlan,
    vectors: dict[str, list[float]],
    embedding_model: str,
    actor: str = "system",
    reason: str = "",
) -> dict[str, Any]:
    """单事务内关闭旧版本并写入新版本、审计事件与快照。"""
    before_hashes = sorted({str(row.get("content_hash") or "") for row in plan.expired})
    after_hashes = sorted({item.chunk.content_hash for item in plan.prepared})
    vector_items: list[VectorItem] = []
    embedded = 0

    async with db.transaction():
        for row in plan.expired:
            await db.execute(
                "UPDATE plat_chunks SET valid_to = ?, tx_to = ?, status = 'expired', superseded_by = ? "
                "WHERE id = ?",
                (plan.now, plan.now, plan.change_id, row["id"]),
            )

        for item in plan.prepared:
            vector = vectors.get(item.id, []) if item.needs_embedding else []
            if vector:
                embedded += 1
                vector_items.append(
                    VectorItem(
                        id=item.id,
                        org_id=org_id,
                        doc_id=doc_id,
                        chunk_key=item.chunk_key,
                        content_hash=item.chunk.content_hash,
                        version=item.version,
                        status="current",
                        valid_from=_to_millis(plan.now),
                        valid_to=0,
                        embedding=vector,
                    )
                )
            await db.execute(
                "INSERT INTO plat_chunks (id, org_id, source, doc_id, chunk_no, content, tokens, "
                "embedding_json, updated_at, status, chunk_type, parent_chunk_id, context_text, "
                "content_hash, version, embedding_model, asset_kind, asset_ref, chunk_uid, chunk_key, "
                "valid_from, valid_to, tx_from, tx_to, superseded_by, change_id, embedding_dim, embedding_hash) "
                "VALUES (?,?,?,?,?,?,?,?,?,'active',?,?,?,?,?,?,?,?,?,?,?,NULL,?,NULL,'',?,?,?)",
                (
                    item.id,
                    org_id,
                    source,
                    doc_id,
                    item.chunk.chunk_no,
                    item.chunk.content,
                    item.chunk.tokens,
                    json.dumps(vector) if vector else "",
                    plan.now,
                    item.chunk.chunk_type,
                    item.parent_actual_id,
                    item.chunk.context_text,
                    item.chunk.content_hash,
                    item.version,
                    embedding_model,
                    item.chunk.asset_kind,
                    item.chunk.asset_ref,
                    item.id,
                    item.chunk_key,
                    plan.now,
                    plan.now,
                    plan.change_id,
                    len(vector),
                    _vector_hash(vector),
                ),
            )

        payload = json.dumps(
            {
                "prepared": len(plan.prepared),
                "reused": len(plan.reused),
                "expired": len(plan.expired),
                "embedded": embedded,
                "chunk_uids": plan.current_ids,
            },
            ensure_ascii=False,
        )
        await db.execute(
            "INSERT INTO plat_index_events (id, org_id, doc_id, event_type, status, attempts, "
            "last_error, payload_json, created_at, updated_at, doc_version, before_hash, after_hash, "
            "changed_chunks, actor, reason) VALUES (?,?,?,'upsert','pending',0,'',?,?,?,?,?,?,?,?,?)",
            (
                f"ev-{uuid.uuid4().hex[:12]}",
                org_id,
                doc_id,
                payload,
                plan.now,
                plan.now,
                plan.doc_version,
                ",".join(before_hashes),
                ",".join(after_hashes),
                json.dumps([item.chunk_key for item in plan.prepared], ensure_ascii=False),
                actor,
                reason,
            ),
        )
        await db.execute(
            "INSERT INTO plat_doc_snapshots (id, org_id, doc_id, doc_version, chunk_uids, change_id, "
            "valid_from, valid_to, created_at) VALUES (?,?,?,?,?,?,?,NULL,?)",
            (
                f"snap-{uuid.uuid4().hex[:12]}",
                org_id,
                doc_id,
                plan.doc_version,
                json.dumps(plan.current_ids),
                plan.change_id,
                plan.now,
                plan.now,
            ),
        )

    return {
        "changeId": plan.change_id,
        "docVersion": plan.doc_version,
        "added": sum(1 for item in plan.prepared if item.version == 1),
        "changed": sum(1 for item in plan.prepared if item.version > 1),
        "unchanged": len(plan.reused),
        "expired": len(plan.expired),
        "embedded": embedded,
        "vectorItems": vector_items,
        "validFrom": plan.now,
    }


async def version_history(db: Any, org_id: str, doc_id: str) -> dict[str, Any]:
    """返回文档的版本链、快照与不可变审计事件。"""
    snapshots = await db.fetch(
        "SELECT doc_version, valid_from, valid_to, change_id, created_at "
        "FROM plat_doc_snapshots WHERE org_id = ? AND doc_id = ? ORDER BY doc_version DESC",
        (org_id, doc_id),
    )
    versions = await db.fetch(
        "SELECT version, COUNT(*) AS chunks, MIN(valid_from) AS valid_from, MAX(valid_to) AS valid_to "
        "FROM plat_chunks WHERE org_id = ? AND doc_id = ? GROUP BY version ORDER BY version DESC",
        (org_id, doc_id),
    )
    events = await db.fetch(
        "SELECT id, event_type, doc_version, status, created_at, actor, reason, payload_json "
        "FROM plat_index_events WHERE org_id = ? AND doc_id = ? ORDER BY created_at DESC",
        (org_id, doc_id),
    )
    return {"snapshots": snapshots, "versions": versions, "events": events}


async def snapshot_at(db: Any, org_id: str, doc_id: str, as_of: str) -> list[dict[str, Any]]:
    """业务有效时间 as-of 查询：返回该时刻有效的分块。"""
    return await db.fetch(
        "SELECT id, chunk_no, chunk_type, content, content_hash, version, parent_chunk_id, "
        "context_text, valid_from, valid_to FROM plat_chunks "
        "WHERE org_id = ? AND doc_id = ? AND valid_from <= ? AND (valid_to IS NULL OR valid_to > ?) "
        "ORDER BY chunk_no",
        (org_id, doc_id, as_of, as_of),
    )


async def rollback_to(
    db: Any,
    org_id: str,
    doc_id: str,
    target_version: int,
    actor: str = "system",
    reason: str = "",
) -> dict[str, Any]:
    """新建回滚版本：复制目标版本内容，关闭当前版本，向量可直接复用。"""
    now = _now()
    async with db.transaction():
        target_rows = await db.fetch(
            "SELECT * FROM plat_chunks WHERE org_id = ? AND doc_id = ? AND version = ? ORDER BY chunk_no",
            (org_id, doc_id, target_version),
        )
        if not target_rows:
            raise ValueError(f"版本 {target_version} 不存在")

        current_rows = await db.fetch(
            "SELECT * FROM plat_chunks WHERE org_id = ? AND doc_id = ? "
            "AND valid_to IS NULL AND status = 'active'",
            (org_id, doc_id),
        )
        max_row = await db.fetchrow(
            "SELECT MAX(version) AS version FROM plat_chunks WHERE org_id = ? AND doc_id = ?",
            (org_id, doc_id),
        )
        snapshot = await db.fetchrow(
            "SELECT MAX(doc_version) AS version FROM plat_doc_snapshots WHERE org_id = ? AND doc_id = ?",
            (org_id, doc_id),
        )
        next_version = int((max_row or {}).get("version") or 0) + 1
        doc_version = int((snapshot or {}).get("version") or 0) + 1
        change_id = f"ch-{uuid.uuid4().hex[:12]}"

        for row in current_rows:
            await db.execute(
                "UPDATE plat_chunks SET valid_to = ?, tx_to = ?, status = 'rolled_back', superseded_by = ? "
                "WHERE id = ?",
                (now, now, change_id, row["id"]),
            )

        vector_items: list[VectorItem] = []
        new_ids: list[str] = []
        for row in target_rows:
            new_id = f"ck-{uuid.uuid4().hex[:20]}"
            new_ids.append(new_id)
            embedding_json = str(row.get("embedding_json") or "")
            vector: list[float] = []
            if embedding_json:
                try:
                    vector = json.loads(embedding_json)
                except (TypeError, ValueError):
                    vector = []
            await db.execute(
                "INSERT INTO plat_chunks (id, org_id, source, doc_id, chunk_no, content, tokens, "
                "embedding_json, updated_at, status, chunk_type, parent_chunk_id, context_text, "
                "content_hash, version, embedding_model, asset_kind, asset_ref, chunk_uid, chunk_key, "
                "valid_from, valid_to, tx_from, tx_to, superseded_by, change_id, embedding_dim, embedding_hash) "
                "VALUES (?,?,?,?,?,?,?,?,?,'active',?,?,?,?,?,?,?,?,?,?,?,NULL,?,NULL,'',?,?,?)",
                (
                    new_id,
                    org_id,
                    row["source"],
                    doc_id,
                    row["chunk_no"],
                    row["content"],
                    row["tokens"],
                    embedding_json,
                    now,
                    row["chunk_type"],
                    row["parent_chunk_id"],
                    row["context_text"],
                    row["content_hash"],
                    next_version,
                    row["embedding_model"],
                    row["asset_kind"],
                    row["asset_ref"],
                    new_id,
                    f"{doc_id}:{row['chunk_no']}",
                    now,
                    now,
                    change_id,
                    int(row.get("embedding_dim") or len(vector)),
                    str(row.get("embedding_hash") or ""),
                ),
            )
            if vector:
                vector_items.append(
                    VectorItem(
                        id=new_id,
                        org_id=org_id,
                        doc_id=doc_id,
                        chunk_key=f"{doc_id}:{row['chunk_no']}",
                        content_hash=str(row.get("content_hash") or ""),
                        version=next_version,
                        status="current",
                        valid_from=_to_millis(now),
                        valid_to=0,
                        embedding=vector,
                    )
                )

        await db.execute(
            "INSERT INTO plat_index_events (id, org_id, doc_id, event_type, status, attempts, "
            "last_error, payload_json, created_at, updated_at, doc_version, before_hash, after_hash, "
            "changed_chunks, actor, reason) VALUES (?,?,?,'rollback','pending',0,'',?,?,?,?,?,?,?,?,?)",
            (
                f"ev-{uuid.uuid4().hex[:12]}",
                org_id,
                doc_id,
                json.dumps(
                    {
                        "fromVersion": next_version - 1,
                        "toVersion": target_version,
                        "newVersion": next_version,
                        "chunk_uids": new_ids,
                    },
                    ensure_ascii=False,
                ),
                now,
                now,
                doc_version,
                "",
                "",
                json.dumps(new_ids),
                actor,
                reason,
            ),
        )
        await db.execute(
            "INSERT INTO plat_doc_snapshots (id, org_id, doc_id, doc_version, chunk_uids, change_id, "
            "valid_from, valid_to, created_at) VALUES (?,?,?,?,?,?,?,NULL,?)",
            (
                f"snap-{uuid.uuid4().hex[:12]}",
                org_id,
                doc_id,
                doc_version,
                json.dumps(new_ids),
                change_id,
                now,
                now,
            ),
        )

    return {
        "changeId": change_id,
        "docVersion": doc_version,
        "targetVersion": target_version,
        "newVersion": next_version,
        "chunks": len(new_ids),
        "vectorItems": vector_items,
        "validFrom": now,
    }
