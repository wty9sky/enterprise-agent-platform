"""知识库维护任务：过期版本清理与向量库对账。

超过保留期的历史版本会被物理删除，但审计事件与快照永久保留；
向量对账以关系库为准，补齐缺失向量并清理孤儿向量。
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from app.vector_stores import VectorItem, VectorStore

logger = logging.getLogger("agentplatform.knowledge_maintenance")


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="milliseconds")


def _to_millis(value: str) -> int:
    try:
        return int(datetime.fromisoformat(value).timestamp() * 1000)
    except (ValueError, TypeError):
        return 0


async def cleanup_expired_versions(
    db: Any, retention_days: int = 30, limit: int = 500
) -> dict[str, Any]:
    """删除超过保留期的失效版本，按文档记录 cleanup 审计事件。"""
    cutoff = (
        datetime.now(timezone.utc) - timedelta(days=max(1, retention_days))
    ).astimezone().isoformat(timespec="milliseconds")
    rows = await db.fetch(
        "SELECT id, org_id, doc_id FROM plat_chunks "
        "WHERE valid_to IS NOT NULL AND valid_to < ? "
        "AND status IN ('expired','rolled_back','stale') LIMIT ?",
        (cutoff, max(1, min(limit, 5000))),
    )
    if not rows:
        return {"deleted": 0, "documents": 0, "cutoff": cutoff}

    grouped: dict[tuple[str, str], list[str]] = {}
    for row in rows:
        key = (str(row["org_id"]), str(row["doc_id"]))
        grouped.setdefault(key, []).append(str(row["id"]))

    now = _now()
    async with db.transaction():
        for (org_id, doc_id), ids in grouped.items():
            placeholders = ",".join("?" for _ in ids)
            await db.execute(
                f"DELETE FROM plat_chunks WHERE id IN ({placeholders})", tuple(ids)
            )
            await db.execute(
                "INSERT INTO plat_index_events (id, org_id, doc_id, event_type, status, attempts, "
                "last_error, payload_json, created_at, updated_at, doc_version, before_hash, "
                "after_hash, changed_chunks, actor, reason) "
                "VALUES (?,?,?,'cleanup','done',1,'',?,?,?,0,'','',?,?,?)",
                (
                    f"ev-{uuid.uuid4().hex[:12]}",
                    org_id,
                    doc_id,
                    json.dumps({"deleted": len(ids), "retentionDays": retention_days}),
                    now,
                    now,
                    json.dumps(ids),
                    "maintenance",
                    "retention cleanup",
                ),
            )
    return {"deleted": len(rows), "documents": len(grouped), "cutoff": cutoff}


async def reconcile_vectors(
    db: Any, vector_store: VectorStore, org_id: str
) -> dict[str, Any]:
    """以关系库为准补齐当前向量，并清理已失效版本的孤儿向量。"""
    active = await db.fetch(
        "SELECT id, doc_id, chunk_no, content_hash, version, embedding_json, updated_at "
        "FROM plat_chunks WHERE org_id = ? AND status = 'active' AND valid_to IS NULL "
        "AND chunk_type IN ('child','asset') AND embedding_json != ''",
        (org_id,),
    )
    items: list[VectorItem] = []
    for row in active:
        try:
            vector = json.loads(str(row["embedding_json"] or ""))
        except (TypeError, ValueError):
            continue
        if not vector:
            continue
        items.append(
            VectorItem(
                id=str(row["id"]),
                org_id=org_id,
                doc_id=str(row["doc_id"]),
                chunk_key=f"{row['doc_id']}:{row['chunk_no']}",
                content_hash=str(row["content_hash"] or ""),
                version=int(row["version"] or 1),
                status="current",
                valid_from=_to_millis(str(row["updated_at"] or "")),
                valid_to=0,
                embedding=[float(value) for value in vector],
            )
        )

    if items:
        try:
            await vector_store.upsert(items)
        except Exception as exc:
            logger.warning("向量对账补齐失败：%s", exc)

    stale = await db.fetch(
        "SELECT id FROM plat_chunks WHERE org_id = ? AND valid_to IS NOT NULL",
        (org_id,),
    )
    stale_ids = [str(row["id"]) for row in stale]
    removed = 0
    if stale_ids:
        try:
            await vector_store.delete(org_id, stale_ids)
            removed = len(stale_ids)
        except Exception as exc:
            logger.warning("向量对账清理失败：%s", exc)

    return {"reconciled": len(items), "removed": removed, "orgId": org_id}
