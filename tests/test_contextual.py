"""Contextual Retrieval：LLM 前缀生成、解析与降级。"""

from __future__ import annotations

import json

import httpx
import pytest

from app import hr_docs
from app.config import settings
from app.contextual import ContextualEnricher
from app.knowledge_index import build_chunks


@pytest.fixture()
def contextual_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "contextual_enabled", True)
    monkeypatch.setattr(settings, "contextual_model", "test-chat")
    monkeypatch.setattr(settings, "contextual_base_url", "http://llm.local/v1")
    monkeypatch.setattr(settings, "contextual_api_key", "")
    monkeypatch.setattr(settings, "contextual_timeout_seconds", 2.0)
    monkeypatch.setattr(settings, "contextual_max_chars", 500)


def _chunks() -> tuple[str, list]:
    chunks = build_chunks("# 政策\n\n退款需要审批。\n\n48 小时内处理。", "政策", "doc-1")
    parent_id = next(chunk.id for chunk in chunks if chunk.chunk_type == "parent")
    return parent_id, chunks


async def test_generates_context_for_children(contextual_settings) -> None:
    parent_id, chunks = _chunks()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        payload = json.loads(request.content)
        assert "政策" in payload["messages"][1]["content"]
        body = {"contexts": [{"id": parent_id, "text": "这段说明退款审批时效。"}]}
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps(body, ensure_ascii=False)}}]},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await ContextualEnricher().enrich(chunks, "政策", client=client)
    assert result
    assert all("退款审批时效" in value for value in result.values())


async def test_llm_failure_falls_back(contextual_settings) -> None:
    _, chunks = _chunks()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await ContextualEnricher().enrich(chunks, "政策", client=client) == {}


async def test_disabled_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "contextual_enabled", False)
    _, chunks = _chunks()
    assert await ContextualEnricher().enrich(chunks, "政策") == {}


async def test_import_persists_generated_context(env, monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeEnricher:
        async def enrich(self, chunks, title) -> dict[str, str]:
            return {
                chunk.id: f"LLM 前缀 · {title}"
                for chunk in chunks
                if chunk.chunk_type == "child"
            }

    monkeypatch.setattr(hr_docs, "ContextualEnricher", FakeEnricher)
    platform = type("Platform", (), {"db": env.db})()
    result = await hr_docs.import_document(
        platform, settings.business_db_path, "acme", "政策", "退款需要审批。"
    )
    rows = await env.db.fetch(
        "SELECT context_text FROM plat_chunks WHERE org_id = ? AND doc_id = ?",
        ("acme", result["documentId"]),
    )
    assert any("LLM 前缀 · 政策" in str(row["context_text"]) for row in rows)
