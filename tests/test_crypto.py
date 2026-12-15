"""凭据加密：加解密往返、历史明文迁移、接口不回明文。"""

from __future__ import annotations

from app.crypto import decrypt, encrypt, is_encrypted


def test_roundtrip() -> None:
    token = encrypt("sk-secret-1234567890")
    assert token.startswith("enc:v1:")
    assert token != "sk-secret-1234567890"
    assert decrypt(token) == "sk-secret-1234567890"


def test_empty_is_empty() -> None:
    assert encrypt("") == ""
    assert decrypt("") == ""


def test_plaintext_is_passed_through() -> None:
    # 历史明文在迁移前仍可读
    assert decrypt("sk-old-plain") == "sk-old-plain"
    assert not is_encrypted("sk-old-plain")


def test_idempotent_encrypt() -> None:
    once = encrypt("sk-x")
    assert encrypt(once) == once


async def test_migration_encrypts_existing_rows(env) -> None:
    from app.crypto import migrate_plaintext_secrets
    from app.store.repository import ModelRepository

    await env.db.execute(
        "INSERT INTO plat_models (id, name, provider, model, base_url, api_key, timeout_seconds, "
        "max_retries, enabled, is_default, note, created_by, created_at, updated_at) "
        "VALUES ('m-legacy','旧模型','deepseek','deepseek-chat','https://api.deepseek.com',"
        "'sk-plain-legacy',90,2,1,0,'','','2026-01-01','2026-01-01')"
    )
    moved = await migrate_plaintext_secrets(env.db)
    assert moved >= 1
    row = await env.db.fetchrow("SELECT api_key, api_key_enc FROM plat_models WHERE id='m-legacy'")
    assert row["api_key"] == ""
    assert row["api_key_enc"].startswith("enc:v1:")
    # 仓库读出来的裸行是解密后的
    repo = ModelRepository(env.db)
    raw = await repo.get_raw("m-legacy")
    assert raw and raw["api_key"] == "sk-plain-legacy"
    # 对外视图只有掩码
    public = await repo.get("m-legacy")
    assert public and "sk-plain-legacy" not in str(public)
    assert public["hasApiKey"] is True


async def test_mcp_header_encrypted(env) -> None:
    from app.store.repository import McpRepository

    repo = McpRepository(env.db)
    record = await repo.add("acme", "secret_srv", "http://127.0.0.1:9/mcp", "http_mcp", "Bearer top-secret")
    public = await repo.get("acme", record["id"])
    assert public and public["hasAuthHeader"] is True
    assert "top-secret" not in str(public)
    raw = await repo.get_raw("acme", record["id"])
    assert raw and raw["authHeader"] == "Bearer top-secret"
    stored = await env.db.fetchrow(
        "SELECT auth_header, auth_header_enc FROM plat_mcp_servers WHERE id = ?", (record["id"],)
    )
    assert stored["auth_header"] == ""
    assert stored["auth_header_enc"].startswith("enc:v1:")
