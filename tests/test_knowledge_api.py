"""知识库 API：鉴权、租户隔离与参数校验。"""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI

from app.api.admin_routes import router as admin_router
from app.api.routes import router as api_router
from app.auth.service import AuthService
from app.config import settings
from app.vector_stores import LocalVectorStore

CSRF = "test-csrf-token"


@pytest.fixture()
async def api(env) -> AsyncIterator[tuple[httpx.AsyncClient, str, str]]:
    auth = AuthService(
        accounts=env.accounts,
        tokens=env.tokens,
        invites=env.invites,
        tenants=env.tenants,
        rules=env.rules,
        skills=env.skills,
        org_settings=env.org_settings,
        audit=env.audit,
    )
    platform = type(
        "Platform",
        (),
        {
            "db": env.db,
            "audit": env.audit,
            "vector": type("Vector", (), {"vector_store": LocalVectorStore()})(),
        },
    )()
    app = FastAPI()
    app.state.auth = auth
    app.state.platform = platform
    app.include_router(admin_router, prefix="/api")
    app.include_router(api_router, prefix="/api")

    _, admin_token = await auth.login(
        email="alice@acme.local", password="Alice@123456", source="test"
    )
    _, member_token = await auth.login(
        email="bob@acme.local", password="Bob@123456", source="test"
    )
    transport = httpx.ASGITransport(app=app)
    client = httpx.AsyncClient(transport=transport, base_url="http://test")
    client.cookies.set(settings.csrf_cookie_name, CSRF)
    try:
        yield client, admin_token, member_token
    finally:
        await client.aclose()


def _login(client: httpx.AsyncClient, token: str) -> None:
    client.cookies.set(settings.auth_cookie_name, token)


def _write_headers() -> dict[str, str]:
    return {"X-CSRF-Token": CSRF}


async def test_versions_requires_login(api) -> None:
    client, _, _ = api
    response = await client.get(
        "/api/admin/knowledge/versions", params={"orgId": "acme", "docId": "doc-1"}
    )
    assert response.status_code == 401


async def test_member_cannot_read_versions(api) -> None:
    client, _, member = api
    _login(client, member)
    response = await client.get(
        "/api/admin/knowledge/versions", params={"orgId": "acme", "docId": "doc-1"}
    )
    assert response.status_code == 403


async def test_admin_reads_versions_and_is_tenant_scoped(api) -> None:
    client, admin, _ = api
    _login(client, admin)
    ok = await client.get(
        "/api/admin/knowledge/versions", params={"orgId": "acme", "docId": "doc-1"}
    )
    assert ok.status_code == 200
    assert "versions" in ok.json()

    denied = await client.get(
        "/api/admin/knowledge/versions", params={"orgId": "globex", "docId": "doc-1"}
    )
    assert denied.status_code == 403


async def test_maintenance_validates_retention_days(api) -> None:
    client, admin, _ = api
    _login(client, admin)
    response = await client.post(
        "/api/admin/knowledge/maintenance",
        params={"orgId": "acme", "retentionDays": 0},
        headers=_write_headers(),
    )
    assert response.status_code == 422


async def test_rollback_rejects_unknown_version(api) -> None:
    client, admin, _ = api
    _login(client, admin)
    response = await client.post(
        "/api/admin/knowledge/rollback",
        params={"orgId": "acme", "docId": "missing"},
        json={"targetVersion": 0},
        headers=_write_headers(),
    )
    assert response.status_code == 400


async def test_hr_rename_requires_admin_and_valid_title(api) -> None:
    client, admin, member = api
    _login(client, admin)
    create = await client.post(
        "/api/hr/documents",
        json={"orgId": "acme", "title": "原标题", "text": "正文内容。"},
        headers=_write_headers(),
    )
    assert create.status_code == 200
    document_id = create.json()["documentId"]

    _login(client, member)
    denied = await client.post(
        f"/api/hr/documents/{document_id}/rename",
        params={"orgId": "acme"},
        json={"title": "成员改名"},
        headers=_write_headers(),
    )
    assert denied.status_code == 403

    _login(client, admin)
    empty = await client.post(
        f"/api/hr/documents/{document_id}/rename",
        params={"orgId": "acme"},
        json={"title": "  "},
        headers=_write_headers(),
    )
    assert empty.status_code == 400

    renamed = await client.post(
        f"/api/hr/documents/{document_id}/rename",
        params={"orgId": "acme"},
        json={"title": "新标题"},
        headers=_write_headers(),
    )
    assert renamed.status_code == 200
    assert renamed.json()["documentId"] == document_id


async def test_hr_import_rejects_foreign_document_id(api) -> None:
    client, admin, _ = api
    _login(client, admin)
    response = await client.post(
        "/api/hr/documents",
        json={
            "orgId": "acme",
            "title": "越权",
            "text": "正文",
            "documentId": "hrdoc-foreign",
        },
        headers=_write_headers(),
    )
    assert response.status_code == 400
