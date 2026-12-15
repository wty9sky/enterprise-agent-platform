"""OCR 与视觉嵌入：解析、融合与降级。"""

from __future__ import annotations

import httpx
import pytest

from app import hr_docs
from app.config import settings
from app.multimodal import MultimodalService

IMAGE = "data:image/png;base64,AAAA"


@pytest.fixture()
def multimodal_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ocr_enabled", True)
    monkeypatch.setattr(settings, "ocr_base_url", "http://mm.local")
    monkeypatch.setattr(settings, "ocr_model", "ocr-v1")
    monkeypatch.setattr(settings, "ocr_api_key", "")
    monkeypatch.setattr(settings, "ocr_timeout_seconds", 2.0)
    monkeypatch.setattr(settings, "vision_embedding_enabled", True)
    monkeypatch.setattr(settings, "vision_embedding_base_url", "http://mm.local")
    monkeypatch.setattr(settings, "vision_embedding_model", "clip-v1")
    monkeypatch.setattr(settings, "vision_embedding_api_key", "")
    monkeypatch.setattr(settings, "vision_embedding_timeout_seconds", 2.0)
    monkeypatch.setattr(settings, "vision_weight", 0.5)


async def test_ocr_and_vision_parsing(multimodal_settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/ocr":
            return httpx.Response(200, json={"text": "发票金额 100 元"})
        assert request.url.path == "/embeddings"
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.5] * 96}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        service = MultimodalService()
        assert await service.ocr_images([IMAGE], client=client) == ["发票金额 100 元"]
        assert await service.vision_embeddings([IMAGE], client=client) == [[0.5] * 96]


async def test_ocr_failure_degrades(multimodal_settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await MultimodalService().ocr_images([IMAGE], client=client) == [""]


async def test_blend_aligns_dimensions() -> None:
    text = [1.0, 0.0, 0.0, 0.0]
    merged = MultimodalService.blend(text, [0.0, 1.0], 1.0)
    assert len(merged) == len(text)
    assert merged[0] > 0 and merged[1] > 0
    assert MultimodalService.blend(text, [], 1.0) == text


async def test_import_indexes_ocr_text(
    env, multimodal_settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FakeMultimodal(MultimodalService):
        async def ocr_images(self, images, client=None) -> list[str]:
            return ["发票金额 100 元"]

        async def vision_embeddings(self, images, client=None) -> list[list[float]]:
            return [[0.9] * 96]

    monkeypatch.setattr(hr_docs, "MultimodalService", FakeMultimodal)
    platform = type("Platform", (), {"db": env.db})()
    result = await hr_docs.import_document(
        platform, settings.business_db_path, "acme", "票据", "报销说明。", [IMAGE]
    )
    assert result["ocr"] == "enabled"
    assert result["visionEmbedding"] == "enabled"

    rows = await env.db.fetch(
        "SELECT content FROM plat_chunks WHERE org_id = ? AND doc_id = ? AND chunk_type = 'asset'",
        ("acme", result["documentId"]),
    )
    assert any("发票金额 100 元" in str(row["content"]) for row in rows)
