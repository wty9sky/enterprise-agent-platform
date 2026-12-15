"""多模型注册表：解析顺序、租户绑定、客户端缓存与失效。"""

from __future__ import annotations

import pytest

from app.models_registry import ModelInput, ModelRegistry, ModelRegistryError
from tests.conftest import FakeChatModel


@pytest.fixture()
async def registry(env, monkeypatch) -> ModelRegistry:
    from app.model_config import ModelConfigStore

    monkeypatch.setattr(env.runtime, "models", None)
    reg = ModelRegistry(env.model_repo, env.org_settings, ModelConfigStore(env.root / "nope.yaml"))
    env.registry = reg
    return reg


async def test_create_requires_api_key(registry: ModelRegistry) -> None:
    with pytest.raises(ModelRegistryError):
        await registry.create_model(ModelInput(name="空密钥模型", model="x", baseUrl="https://api.x.com"), "admin")


async def test_duplicate_name_rejected(registry: ModelRegistry) -> None:
    payload = ModelInput(name="主力模型", model="deepseek-chat", baseUrl="https://api.deepseek.com", apiKey="sk-1")
    await registry.create_model(payload, "admin")
    with pytest.raises(ModelRegistryError):
        await registry.create_model(payload, "admin")


async def test_unassigned_model_is_invisible(registry: ModelRegistry, env) -> None:
    await registry.create_model(
        ModelInput(name="模型A", model="deepseek-chat", baseUrl="https://api.deepseek.com", apiKey="sk-a"),
        "admin",
        make_default=True,
    )
    # 建了但没分配给任何租户 → 租户侧解析不到
    assert await registry.resolve_raw("acme") is None
    assert await registry.catalog("acme") == []


async def test_default_and_tenant_binding(registry: ModelRegistry, env) -> None:
    a = await registry.create_model(
        ModelInput(name="模型A", model="deepseek-chat", baseUrl="https://api.deepseek.com", apiKey="sk-a"),
        "admin",
        make_default=True,
    )
    b = await registry.create_model(
        ModelInput(name="模型B", model="qwen", provider="openai_compatible", baseUrl="http://10.0.0.1/v1", apiKey="sk-b"),
        "admin",
    )
    await registry.assign(a["id"], ["*"])
    await registry.assign(b["id"], ["acme"])
    # 默认解析到 A
    assert (await registry.resolve_raw("acme"))["id"] == a["id"]
    # 绑定 B 后解析到 B
    await env.org_settings.set("acme", model_id=b["id"])
    assert (await registry.resolve_raw("acme"))["id"] == b["id"]
    # 其它组织仍是 A
    assert (await registry.resolve_raw("globex"))["id"] == a["id"]
    # 清除绑定回落默认
    await env.org_settings.set("acme", clear_model=True)
    assert (await registry.resolve_raw("acme"))["id"] == a["id"]


async def test_disabled_tenant_model_falls_back(registry: ModelRegistry, env) -> None:
    a = await registry.create_model(
        ModelInput(name="模型A", model="deepseek-chat", baseUrl="https://api.deepseek.com", apiKey="sk-a"),
        "admin",
        make_default=True,
    )
    b = await registry.create_model(
        ModelInput(name="模型B", model="qwen", baseUrl="http://10.0.0.1/v1", apiKey="sk-b"), "admin"
    )
    await registry.assign(a["id"], ["*"])
    await registry.assign(b["id"], ["acme"])
    await env.org_settings.set("acme", model_id=b["id"])
    await registry.update_model(
        b["id"],
        ModelInput(name="模型B", model="qwen", baseUrl="http://10.0.0.1/v1", apiKey=None, enabled=False),
    )
    assert (await registry.resolve_raw("acme"))["id"] == a["id"]


async def test_client_is_cached_and_invalidated(registry: ModelRegistry, env, monkeypatch) -> None:
    record = await registry.create_model(
        ModelInput(name="模型A", model="deepseek-chat", baseUrl="https://api.deepseek.com", apiKey="sk-a"),
        "admin",
        make_default=True,
    )
    await registry.assign(record["id"], ["*"])
    calls = {"n": 0}

    def fake_build(config):
        calls["n"] += 1
        return FakeChatModel()

    monkeypatch.setattr("app.models_registry.build_model", fake_build)
    first = await registry.client("acme")
    second = await registry.client("acme")
    assert first is second
    assert calls["n"] == 1

    # 修改配置后缓存失效
    await registry.update_model(
        record["id"],
        ModelInput(name="模型A", model="deepseek-chat-2", baseUrl="https://api.deepseek.com", apiKey=None),
    )
    third = await registry.client("acme")
    assert third is not first
    assert calls["n"] == 2


async def test_no_models_means_unconfigured(registry: ModelRegistry) -> None:
    described = await registry.describe(None)
    assert described["configured"] is False
    assert await registry.client("acme") is None


async def test_delete_resets_tenant_binding(registry: ModelRegistry, env) -> None:
    a = await registry.create_model(
        ModelInput(name="模型A", model="deepseek-chat", baseUrl="https://api.deepseek.com", apiKey="sk-a"),
        "admin",
        make_default=True,
    )
    b = await registry.create_model(
        ModelInput(name="模型B", model="qwen", baseUrl="http://10.0.0.1/v1", apiKey="sk-b"), "admin"
    )
    await registry.assign(a["id"], ["*"])
    await registry.assign(b["id"], ["acme"])
    await env.org_settings.set("acme", model_id=b["id"])
    assert await registry.delete_model(b["id"])
    settings_row = await env.org_settings.get("acme")
    assert settings_row["modelId"] is None
    assert (await registry.resolve_raw("acme"))["id"] == a["id"]


async def test_assignment_scoped_per_org(registry: ModelRegistry, env) -> None:
    only_acme = await registry.create_model(
        ModelInput(name="只给acme", model="deepseek-chat", baseUrl="https://api.deepseek.com", apiKey="sk-a"),
        "admin",
    )
    await registry.assign(only_acme["id"], ["acme"])
    assert (await registry.resolve_raw("acme"))["id"] == only_acme["id"]
    assert await registry.resolve_raw("globex") is None
    assert [row["name"] for row in await registry.catalog("globex")] == []


async def test_bind_rejects_unassigned_model(registry: ModelRegistry, env) -> None:
    model = await registry.create_model(
        ModelInput(name="未分配模型", model="deepseek-chat", baseUrl="https://api.deepseek.com", apiKey="sk-a"),
        "admin",
    )
    with pytest.raises(ModelRegistryError):
        await registry.bind_org("acme", model["id"])
    await registry.assign(model["id"], ["acme"])
    await registry.bind_org("acme", model["id"])
    assert (await env.org_settings.get("acme"))["modelId"] == model["id"]
