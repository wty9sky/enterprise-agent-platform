from __future__ import annotations

from app.mcp_registry import build_client, probe
from app.tenancy import TenantContext


def _server(**overrides):
    base = {
        "name": "builtin_business",
        "url": "http://127.0.0.1:9100/mcp",
        "authHeader": "",
        "headers": {},
        "builtin": True,
    }
    base.update(overrides)
    return base


def test_builtin_client_carries_tenant_headers() -> None:
    ctx = TenantContext(org_id="acme", user_id="alice", session_id="s1")
    client = build_client(_server(), ctx)
    headers = client.mcp_config.headers or {}
    assert headers["X-Org-Id"] == "acme"
    assert headers["X-User-Id"] == "alice"


def test_third_party_client_uses_auth_header_only() -> None:
    ctx = TenantContext(org_id="acme", user_id="alice", session_id="s1")
    client = build_client(
        _server(name="partner", builtin=False, authHeader="Bearer demo-partner-token", headers={"X-Tenant":"x"}),
        ctx,
    )
    headers = client.mcp_config.headers or {}
    assert headers["Authorization"] == "Bearer demo-partner-token"
    assert "X-Org-Id" not in headers


async def test_probe_reports_error_without_raising() -> None:
    tools, error = await probe(
        _server(name="down", url="http://127.0.0.1:1/mcp", builtin=False),
        timeout=1,
    )
    assert tools == []
    assert error
