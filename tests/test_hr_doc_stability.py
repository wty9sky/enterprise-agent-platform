"""HR 文档 ID 稳定性：标题变更不切断版本链。"""

from __future__ import annotations

import sqlite3

import pytest

from app import hr_docs
from app.config import settings
from app.knowledge_versioning import version_history


def _platform(env: object) -> object:
    return type("Platform", (), {"db": env.db})()


async def test_title_change_keeps_document_id(env) -> None:
    platform = _platform(env)
    path = settings.business_db_path
    first = await hr_docs.import_document(platform, path, "acme", "原始标题", "退款流程说明。")
    doc_id = first["documentId"]

    renamed = await hr_docs.import_document(
        platform, path, "acme", "新标题", "退款流程说明。", document_id=doc_id
    )
    assert renamed["documentId"] == doc_id
    assert renamed["status"] == "updated"
    assert renamed["version"] > first["version"]

    record = hr_docs.get_document(path, "acme", doc_id)
    assert record is not None
    assert record["title"] == "新标题"

    history = await version_history(env.db, "acme", doc_id)
    assert len(history["versions"]) >= 2


async def test_alias_reuses_id_and_cross_org_is_rejected(env) -> None:
    platform = _platform(env)
    path = settings.business_db_path
    first = await hr_docs.import_document(platform, path, "acme", "政策 A", "内容 A。")
    doc_id = first["documentId"]

    alias = await hr_docs.import_document(platform, path, "acme", "政策 A", "内容 A 更新。")
    assert alias["documentId"] == doc_id

    with pytest.raises(ValueError):
        await hr_docs.import_document(
            platform, path, "other-org", "政策 B", "内容 B。", document_id=doc_id
        )


async def test_delete_clears_title_alias(env) -> None:
    platform = _platform(env)
    path = settings.business_db_path
    first = await hr_docs.import_document(platform, path, "acme", "临时文档", "内容。")
    doc_id = first["documentId"]

    assert await hr_docs.delete_document(platform, path, "acme", doc_id)
    with sqlite3.connect(path) as conn:
        left = conn.execute(
            "SELECT COUNT(*) FROM hr_doc_titles WHERE org_id = ? AND doc_id = ?",
            ("acme", doc_id),
        ).fetchone()[0]
    assert left == 0

    again = await hr_docs.import_document(platform, path, "acme", "临时文档", "内容。")
    with sqlite3.connect(path) as conn:
        mapped = conn.execute(
            "SELECT doc_id FROM hr_doc_titles WHERE org_id = ? AND title = ?",
            ("acme", "临时文档"),
        ).fetchone()[0]
    assert mapped == again["documentId"]
