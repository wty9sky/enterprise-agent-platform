"""知识库后台任务：索引 outbox 消费与周期性维护。

关系库事务提交的那一刻内容即已生效；向量库同步由 outbox 异步完成，
失败会重试，最终一致。维护任务周期性清理过期版本并对账向量库。
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from app.config import settings
from app.knowledge_maintenance import cleanup_expired_versions, reconcile_vectors
from app.vector_stores import VectorItem

logger = logging.getLogger("agentplatform.background_workers")


class OutboxWorker:
    """消费 pending 索引事件，把向量写入向量库并回写状态。"""

    def __init__(self, platform: Any) -> None:
        self.platform = platform
        self.interval = max(1, settings.outbox_interval_seconds)
        self.max_attempts = max(1, settings.outbox_max_attempts)
        self._task: asyncio.Task[Any] | None = None
        self._stop = asyncio.Event()

    async def start(self) -> None:
        if not settings.outbox_enabled:
            return
        self._task = asyncio.create_task(self._run(), name="knowledge-outbox")

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self.interval)
                break
            except asyncio.TimeoutError:
                pass
            try:
                await self.tick()
            except Exception:
                logger.exception("索引 outbox 轮询失败")

    async def tick(self) -> int:
        db = self.platform.db
        events = await db.fetch(
            "SELECT * FROM plat_index_events WHERE status = 'pending' "
            "AND attempts < ? ORDER BY created_at LIMIT 20",
            (self.max_attempts,),
        )
        processed = 0
        for event in events:
            try:
                payload = json.loads(str(event.get("payload_json") or "{}"))
                chunk_uids = list(payload.get("chunk_uids") or [])
                if chunk_uids:
                    placeholders = ",".join("?" for _ in chunk_uids)
                    rows = await db.fetch(
                        "SELECT id, doc_id, chunk_no, content_hash, version, embedding_json, updated_at "
                        "FROM plat_chunks WHERE org_id = ? AND id IN (" + placeholders + ") "
                        "AND status = 'active' AND valid_to IS NULL AND embedding_json != ''",
                        (event["org_id"], *chunk_uids),
                    )
                else:
                    rows = await db.fetch(
                        "SELECT id, doc_id, chunk_no, content_hash, version, embedding_json, updated_at "
                        "FROM plat_chunks WHERE org_id = ? AND doc_id = ? "
                        "AND status = 'active' AND valid_to IS NULL AND embedding_json != ''",
                        (event["org_id"], event["doc_id"]),
                    )
                items: list[VectorItem] = []
                for row in rows:
                    try:
                        vector = json.loads(str(row["embedding_json"] or ""))
                    except (TypeError, ValueError):
                        continue
                    if not vector:
                        continue
                    items.append(
                        VectorItem(
                            id=str(row["id"]),
                            org_id=str(event["org_id"]),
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
                    await self.platform.vector.vector_store.upsert(items)
                await db.execute(
                    "UPDATE plat_index_events SET status = 'done', updated_at = ? WHERE id = ?",
                    (_now(), event["id"]),
                )
                processed += 1
            except Exception as exc:
                attempts = int(event.get("attempts") or 0) + 1
                status = "failed" if attempts >= self.max_attempts else "pending"
                await db.execute(
                    "UPDATE plat_index_events SET attempts = ?, status = ?, last_error = ?, "
                    "updated_at = ? WHERE id = ?",
                    (attempts, status, str(exc)[:500], _now(), event["id"]),
                )
                logger.warning("索引事件 %s 同步失败（第 %s 次）：%s", event["id"], attempts, exc)
        return processed


class MaintenanceWorker:
    """周期性清理过期版本并对账向量库。"""

    def __init__(self, platform: Any) -> None:
        self.platform = platform
        self.interval = max(60, settings.maintenance_interval_seconds)
        self.retention_days = max(1, settings.maintenance_retention_days)
        self._task: asyncio.Task[Any] | None = None
        self._stop = asyncio.Event()

    async def start(self) -> None:
        if not settings.maintenance_enabled:
            return
        self._task = asyncio.create_task(self._run(), name="knowledge-maintenance")

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self.interval)
                break
            except asyncio.TimeoutError:
                pass
            try:
                await self.tick()
            except Exception:
                logger.exception("知识库维护轮询失败")

    async def tick(self) -> dict[str, Any]:
        db = self.platform.db
        cleanup = await cleanup_expired_versions(db, retention_days=self.retention_days)
        orgs = await db.fetch("SELECT DISTINCT org_id FROM plat_chunks")
        reconciled = 0
        for row in orgs:
            result = await reconcile_vectors(
                db, self.platform.vector.vector_store, str(row["org_id"])
            )
            reconciled += int(result["reconciled"])
        return {"cleanup": cleanup, "reconciled": reconciled}


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).astimezone().isoformat(timespec="milliseconds")


def _to_millis(value: str) -> int:
    from datetime import datetime

    try:
        return int(datetime.fromisoformat(value).timestamp() * 1000)
    except (ValueError, TypeError):
        return 0
