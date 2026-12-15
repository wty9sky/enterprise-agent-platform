"""rerank 模型调用、解析与失败降级。"""

from __future__ import annotations

import json

import httpx
import pytest

from app.config import settings
from app.rerank import RerankService
from app.vector import SearchHit, VectorService


@pytest.fixture()
def rerank_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "rerank_enabled", True)
    monkeypatch.setattr(settings, "rerank_provider", "cohere")
    monkeypatch.setattr(settings, "rerank_base_url", "http://rerank.local")
    monkeypatch.setattr(settings, "rerank_model", "bge-reranker")
    monkeypatch.setattr(settings, "rerank_api_key", "")
    monkeypatch.setattr(settings, "rerank_timeout_seconds", 2.0)
    monkeypatch.setattr(settings, "rerank_top_n", 10)


async def test_cohere_rerank_parses_scores(rerank_settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/rerank"
        payload = json.loads(request.content)
        assert payload["documents"] == ["甲", "乙"]
        return httpx.Response(
            200,
            json={
                "results": [
                    {"index": 1, "relevance_score": 0.9},
                    {"index": 0, "relevance_score": 0.2},
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        scores = await RerankService().rerank("查询", ["甲", "乙"], client=client)
    assert scores == [0.2, 0.9]


async def test_score_endpoint(rerank_settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "rerank_provider", "score")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/score"
        assert json.loads(request.content)["texts"] == ["甲", "乙"]
        return httpx.Response(200, json={"scores": [0.1, 0.8]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        scores = await RerankService().rerank("查询", ["甲", "乙"], client=client)
    assert scores == [0.1, 0.8]


async def test_rerank_failure_degrades(rerank_settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await RerankService().rerank("查询", ["甲"], client=client) is None


async def test_rerank_disabled_degrades(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "rerank_enabled", False)
    assert await RerankService().rerank("查询", ["甲"]) is None


async def test_vector_service_uses_model_scores(env) -> None:
    service = VectorService(env.db, env.embeddings)

    async def fake_rerank(query: str, documents: list[str]) -> list[float] | None:
        return [0.1, 0.9]

    service.reranker.rerank = fake_rerank  # type: ignore[method-assign]
    hits = [
        SearchHit(source="kb", doc_id="a", chunk_no=0, content="甲", score=0.8),
        SearchHit(source="kb", doc_id="b", chunk_no=0, content="乙", score=0.2),
    ]
    mode = await service._rerank("查询", hits)
    assert mode == "model"
    assert [hit.doc_id for hit in hits] == ["b", "a"]
    assert hits[0].score == 0.9
