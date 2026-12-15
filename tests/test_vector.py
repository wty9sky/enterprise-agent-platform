"""向量检索：分块、余弦、入库、混合检索与降级。"""

from __future__ import annotations


import pytest

from app.vector import NoEmbeddingModel, VectorService, chunk_text, cosine


def test_chunk_by_heading_and_length() -> None:
    text = "# 标题\n\n" + "第一段内容。" * 30 + "\n\n## 小节\n" + "第二段。" * 200
    chunks = chunk_text(text)
    assert len(chunks) >= 2
    assert all(len(chunk) <= 900 for chunk in chunks)
    assert any("小节" in chunk for chunk in chunks)


def test_cosine_basic() -> None:
    assert cosine([1, 0], [1, 0]) == pytest.approx(1.0)
    assert cosine([1, 0], [0, 1]) == pytest.approx(0.0)
    assert cosine([1, 0], [1, 0, 0]) == 0.0


class _FakeEmbedder:
    """确定性假向量：按字符哈希分桶，语义相近的文本会有相近向量。"""

    dim = 64

    def __init__(self, service: VectorService) -> None:
        self.service = service

    async def __call__(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            vector = [0.0] * self.dim
            for char in text:
                vector[hash(char) % self.dim] += 1.0
            vectors.append(vector)
        return vectors


async def test_reindex_and_search_with_fake_embedding(env, monkeypatch) -> None:
    knowledge = env.root / "knowledge"
    knowledge.mkdir(parents=True, exist_ok=True)
    (knowledge / "refund.md").write_text(
        "# 退款政策\n\n退款金额超过 5000 需要财务复核。\n\n## 时效\n48 小时内处理。", encoding="utf-8"
    )
    (knowledge / "sla.md").write_text("# 服务等级\n\n金牌客户 30 分钟首响。", encoding="utf-8")

    service = VectorService(env.db, env.embeddings, knowledge_dir=knowledge)
    fake = _FakeEmbedder(service)

    async def fake_embed(texts):
        return await fake(texts)

    monkeypatch.setattr(service, "embed", fake_embed)

    stats = await service.reindex("acme")
    assert stats["documents"] == 2
    assert stats["embedded"] == stats["chunks"] > 0
    assert stats["degraded"] is False

    result = await service.search("acme", "退款 5000 财务复核", 3)
    assert result["mode"] == "vector"
    assert result["hits"]
    assert "退款" in result["hits"][0]["content"]


async def test_search_degrades_to_keyword(env, monkeypatch) -> None:
    knowledge = env.root / "knowledge"
    knowledge.mkdir(exist_ok=True)
    (knowledge / "policy.md").write_text("# 政策\n\n退款需要审批。", encoding="utf-8")
    service = VectorService(env.db, env.embeddings, knowledge_dir=knowledge)

    async def no_model(_texts):
        raise NoEmbeddingModel("未配置")

    monkeypatch.setattr(service, "embed", no_model)
    stats = await service.reindex("acme")
    assert stats["degraded"] is True

    result = await service.search("acme", "退款", 3)
    assert result["degraded"] is True
    assert result["mode"] == "keyword"
    assert result["hits"]


async def test_tenant_isolation(env, monkeypatch) -> None:
    knowledge = env.root / "knowledge"
    knowledge.mkdir(exist_ok=True)
    (knowledge / "only_acme.md").write_text("# 只有 acme\n\n专属条款", encoding="utf-8")
    service = VectorService(env.db, env.embeddings, knowledge_dir=knowledge)
    fake = _FakeEmbedder(service)

    async def fake_embed(texts):
        return await fake(texts)

    monkeypatch.setattr(service, "embed", fake_embed)
    await service.reindex("acme")

    acme_hits = await service.search("acme", "专属条款")
    assert acme_hits["hits"]
    globex_hits = await service.search("globex", "专属条款")
    assert globex_hits["hits"] == []


async def test_tool_output_and_stats(env, monkeypatch) -> None:
    knowledge = env.root / "knowledge"
    knowledge.mkdir(exist_ok=True)
    (knowledge / "kb.md").write_text("# KB\n\nSLA 首响 30 分钟。", encoding="utf-8")
    service = VectorService(env.db, env.embeddings, knowledge_dir=knowledge)
    fake = _FakeEmbedder(service)

    async def fake_embed(texts):
        return await fake(texts)

    monkeypatch.setattr(service, "embed", fake_embed)
    await service.reindex("acme")

    ctx = env.ctx("acme", "alice", "s-vec")
    tool = service.build_tools(ctx)[0]
    chunk = await tool.call(query="首响时间", limit=2)
    text = "\n".join(getattr(block, "text", "") for block in chunk.content)
    assert "kb.md" in text

    stats = await service.stats("acme")
    assert stats["chunks"] >= 1 and stats["documents"] == 1
    assert stats["configured"] is False  # 还没在注册表里配向量模型
