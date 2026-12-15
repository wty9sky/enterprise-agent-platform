"""知识库版本化：段落级增量、即时失效、as-of 快照与回滚。"""

from __future__ import annotations

from app.background_workers import OutboxWorker
from app.knowledge_index import build_chunks
from app.knowledge_maintenance import cleanup_expired_versions, reconcile_vectors
from app.knowledge_versioning import (
    apply_changes,
    plan_changes,
    rollback_to,
    snapshot_at,
    version_history,
)
from app.vector_stores import LocalVectorStore

TEXT_V1 = "# 政策\n\n退款需要审批。\n\n## 时效\n48 小时内处理。"
TEXT_V2 = "# 政策\n\n退款需要财务复核。\n\n## 时效\n48 小时内处理。"


async def _index(db: object, doc_id: str, text: str) -> tuple[object, dict]:
    chunks = build_chunks(text, "政策", doc_id)
    plan = await plan_changes(db, "acme", doc_id, chunks)
    vectors = {
        item.id: [0.1, 0.2, 0.3]
        for item in plan.prepared
        if item.needs_embedding
    }
    result = await apply_changes(
        db, "acme", doc_id, "policy.md", plan, vectors, "test-model", actor="tester"
    )
    return plan, result


async def _current_contents(db: object, doc_id: str) -> list[str]:
    rows = await db.fetch(
        "SELECT content FROM plat_chunks WHERE org_id = ? AND doc_id = ? "
        "AND status = 'active' AND valid_to IS NULL",
        ("acme", doc_id),
    )
    return [str(row["content"]) for row in rows]


async def test_incremental_versioning_and_rollback(env) -> None:
    db = env.db
    doc_id = "policy-versioning"

    _, first = await _index(db, doc_id, TEXT_V1)
    assert first["added"] > 0
    assert first["unchanged"] == 0
    assert first["docVersion"] == 1

    _, second = await _index(db, doc_id, TEXT_V2)
    assert second["changed"] >= 1
    assert second["unchanged"] >= 1
    assert second["docVersion"] == 2

    contents = await _current_contents(db, doc_id)
    assert any("财务复核" in item for item in contents)
    assert not any("退款需要审批。" in item for item in contents)

    expired = await db.fetch(
        "SELECT COUNT(*) AS total FROM plat_chunks WHERE org_id = ? AND doc_id = ? "
        "AND status = 'expired' AND valid_to IS NOT NULL",
        ("acme", doc_id),
    )
    assert int(expired[0]["total"]) > 0

    history = await version_history(db, "acme", doc_id)
    assert len(history["versions"]) >= 2
    assert history["events"][0]["event_type"] == "upsert"

    before = await snapshot_at(db, "acme", doc_id, "2000-01-01T00:00:00+00:00")
    assert before == []

    rolled = await rollback_to(db, "acme", doc_id, 1, actor="tester", reason="restore")
    assert rolled["newVersion"] == 3
    assert rolled["reusedVectors"] if "reusedVectors" in rolled else rolled["vectorItems"]

    contents = await _current_contents(db, doc_id)
    assert any("退款需要审批。" in item for item in contents)

    history = await version_history(db, "acme", doc_id)
    assert history["events"][0]["event_type"] == "rollback"


async def test_cleanup_and_vector_reconcile(env) -> None:
    db = env.db
    doc_id = "policy-maintenance"
    await _index(db, doc_id, TEXT_V1)
    await _index(db, doc_id, TEXT_V2)

    await db.execute(
        "UPDATE plat_chunks SET valid_to = ? WHERE org_id = ? AND doc_id = ? AND status = 'expired'",
        ("2000-01-01T00:00:00+00:00", "acme", doc_id),
    )
    cleanup = await cleanup_expired_versions(db, retention_days=1)
    assert cleanup["deleted"] > 0

    store = LocalVectorStore()
    reconcile = await reconcile_vectors(db, store, "acme")
    assert reconcile["reconciled"] > 0


async def test_outbox_worker_consumes_pending_event(env) -> None:
    db = env.db
    doc_id = "policy-outbox"
    await _index(db, doc_id, TEXT_V1)

    pending = await db.fetch(
        "SELECT COUNT(*) AS total FROM plat_index_events "
        "WHERE org_id = ? AND doc_id = ? AND status = 'pending'",
        ("acme", doc_id),
    )
    assert int(pending[0]["total"]) > 0

    vector = type("VectorService", (), {"vector_store": LocalVectorStore()})()
    platform = type("Platform", (), {"db": db, "vector": vector})()
    processed = await OutboxWorker(platform).tick()
    assert processed > 0

    done = await db.fetch(
        "SELECT COUNT(*) AS total FROM plat_index_events "
        "WHERE org_id = ? AND doc_id = ? AND status = 'done'",
        ("acme", doc_id),
    )
    assert int(done[0]["total"]) > 0
