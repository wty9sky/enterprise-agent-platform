"""平台管理接口：组织、账号总览与租户级特性开关。

只有平台管理员可以调用；租户管理员通过 `/api/auth/accounts` 管理本租户成员。
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.auth.deps import get_principal, require_platform_admin
from app.auth.models import PLATFORM_ORG_ID, Principal, Role
from app.knowledge_maintenance import cleanup_expired_versions, reconcile_vectors
from app.knowledge_versioning import rollback_to, snapshot_at, version_history
from app.models_registry import (
    ModelInput,
    ModelRegistryError,
    discover_models,
    fetch_provider_usage,
    provider_catalog,
)

router = APIRouter(dependencies=[Depends(get_principal)])


class OrgCreateBody(BaseModel):
    orgId: str = Field(pattern=r"^[a-z][a-z0-9-]{1,31}$")
    name: str = Field(min_length=2, max_length=80)
    mode: Literal["EXPLORE", "ASK", "DONT_ASK", "ACCEPT_EDITS"] = "EXPLORE"
    adminEmail: str | None = Field(default=None, max_length=200)
    adminName: str = Field(default="", max_length=80)


class OrgUpdateBody(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    status: Literal["active", "disabled"] | None = None
    mode: Literal["EXPLORE", "ASK", "DONT_ASK", "ACCEPT_EDITS"] | None = None


class UsageQuery(BaseModel):
    pass


class OrgSettingsBody(BaseModel):
    orgId: str
    planModeDefault: bool | None = None
    subagentEnabled: bool | None = None
    skillBackend: Literal["postgres", "git", "configmap"] | None = None
    modelId: str | None = None
    clearModel: bool = False
    monthlyTokenQuota: int | None = Field(default=None, ge=0)
    monthlyCostQuota: float | None = Field(default=None, ge=0)
    notifyWebhook: str | None = Field(default=None, max_length=500)
    configJson: dict[str, Any] | None = None


class ModelCreateBody(ModelInput):
    makeDefault: bool = False
    assignAll: bool = True
    orgIds: list[str] = []


class EmbeddingCreateBody(BaseModel):
    name: str = Field(min_length=2, max_length=64)
    provider: str = Field(default="openai_compatible", pattern=r"^(openai|openai_compatible|deepseek)$")
    model: str = Field(min_length=1, max_length=120)
    baseUrl: str = Field(min_length=1)
    apiKey: str | None = None
    dim: int = Field(default=1024, ge=64, le=4096)
    isDefault: bool = True


class ModelAssignBody(BaseModel):
    assignAll: bool = False
    orgIds: list[str] = []


class ModelDiscoverBody(BaseModel):
    provider: str = Field(min_length=1, max_length=64)
    baseUrl: str = Field(min_length=1)
    apiKey: str | None = None


@router.get("/admin/model-providers")
async def list_model_providers(
    request: Request,
    principal: Principal = Depends(require_platform_admin),
) -> list[dict[str, Any]]:
    """添加模型供应商时的内置目录与环境变量检测状态。"""
    return provider_catalog()


@router.post("/admin/models/discover")
async def discover_model_catalog(
    request: Request,
    body: ModelDiscoverBody,
    principal: Principal = Depends(require_platform_admin),
) -> dict[str, Any]:
    try:
        models = await discover_models(body.provider, body.baseUrl, body.apiKey)
        return {"models": models}
    except ModelRegistryError as exc:
        raise HTTPException(exc.status, exc.message) from exc
    except Exception as exc:
        return {"models": [], "error": f"{type(exc).__name__}: {exc}"}


@router.get("/admin/models/{model_id}/api-key")
async def get_model_api_key(
    request: Request,
    model_id: str,
    principal: Principal = Depends(require_platform_admin),
) -> dict[str, str]:
    """平台管理员编辑模型时读取已保存的密钥明文。"""
    platform = request.app.state.platform
    return {"apiKey": await platform.models.get_api_key(model_id)}


@router.get("/admin/models")
async def list_models(
    request: Request,
    principal: Principal = Depends(require_platform_admin),
) -> list[dict[str, Any]]:
    """大模型清单：含掩码密钥、是否默认、启用状态、已分配的租户。"""
    platform = request.app.state.platform
    rows = await platform.models.list_models()
    for row in rows:
        orgs = await platform.models.assignments(row["id"])
        row["assignedOrgs"] = orgs
        row["assignedAll"] = "*" in orgs
        row["assignedCount"] = 0 if "*" in orgs else len(orgs)
    return rows


@router.post("/admin/models")
async def create_model(
    request: Request,
    body: ModelCreateBody,
    principal: Principal = Depends(require_platform_admin),
) -> dict[str, Any]:
    registry = request.app.state.platform.models
    payload = ModelInput(**body.model_dump(exclude={"makeDefault", "assignAll", "orgIds"}))
    try:
        record = await registry.create_model(payload, principal.account.email, body.makeDefault)
        assigned = await registry.assign(record["id"], ["*"] if body.assignAll else body.orgIds)
    except ModelRegistryError as exc:
        raise HTTPException(exc.status, exc.message) from exc
    return {**record, "assignedOrgs": assigned, "assignedAll": "*" in assigned}


@router.put("/admin/models/{model_id}")
async def update_model(
    request: Request,
    model_id: str,
    body: ModelInput,
    principal: Principal = Depends(require_platform_admin),
) -> dict[str, Any]:
    registry = request.app.state.platform.models
    try:
        return await registry.update_model(model_id, body)
    except ModelRegistryError as exc:
        raise HTTPException(exc.status, exc.message) from exc


@router.delete("/admin/models/{model_id}")
async def delete_model(
    request: Request,
    model_id: str,
    principal: Principal = Depends(require_platform_admin),
) -> dict[str, Any]:
    deleted = await request.app.state.platform.models.delete_model(model_id)
    if not deleted:
        raise HTTPException(404, "模型不存在")
    return {"deleted": True, "modelId": model_id}


@router.post("/admin/models/{model_id}/test")
async def test_model_endpoint(
    request: Request,
    model_id: str,
    principal: Principal = Depends(require_platform_admin),
) -> dict[str, Any]:
    registry = request.app.state.platform.models
    try:
        return await registry.test(model_id)
    except ModelRegistryError as exc:
        raise HTTPException(exc.status, exc.message) from exc
    except Exception as exc:  # 网络错误等
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


@router.post("/admin/models/{model_id}/default")
async def set_default_model(
    request: Request,
    model_id: str,
    principal: Principal = Depends(require_platform_admin),
) -> dict[str, Any]:
    registry = request.app.state.platform.models
    try:
        return await registry.set_default(model_id)
    except ModelRegistryError as exc:
        raise HTTPException(exc.status, exc.message) from exc


@router.put("/admin/models/{model_id}/assignments")
async def set_model_assignments(
    request: Request,
    model_id: str,
    body: ModelAssignBody,
    principal: Principal = Depends(require_platform_admin),
) -> dict[str, Any]:
    """把模型分配给指定租户，或标记为全平台可用。"""
    platform = request.app.state.platform
    registry = platform.models
    try:
        if body.assignAll:
            assigned = await registry.assign(model_id, ["*"])
        else:
            known = {org["orgId"] for org in await platform.tenants.list()}
            unknown = [org for org in body.orgIds if org not in known]
            if unknown:
                raise HTTPException(400, f"未知租户：{', '.join(unknown)}")
            assigned = await registry.assign(model_id, body.orgIds)
    except ModelRegistryError as exc:
        raise HTTPException(exc.status, exc.message) from exc
    # 失去分配的租户，其绑定自动失效（解析时已按可用列表收敛，这里顺手清理脏绑定）
    await platform.db.execute(
        "UPDATE plat_org_settings SET model_id = NULL WHERE model_id = ? AND org_id NOT IN "
        "(SELECT org_id FROM plat_model_assignments WHERE model_id = ?) AND EXISTS "
        "(SELECT 1 FROM plat_model_assignments WHERE model_id = ? AND org_id != '*')",
        (model_id, model_id, model_id),
    )
    return {"modelId": model_id, "assignedOrgs": assigned, "assignedAll": "*" in assigned}


@router.get("/admin/embeddings")
async def list_embeddings(
    request: Request, principal: Principal = Depends(require_platform_admin)
) -> list[dict[str, Any]]:
    """向量模型清单（密钥只回掩码）。"""
    return await request.app.state.platform.embeddings.list()


@router.post("/admin/embeddings")
async def create_embedding(
    request: Request,
    body: EmbeddingCreateBody,
    principal: Principal = Depends(require_platform_admin),
) -> dict[str, Any]:
    if not (body.apiKey or "").strip():
        raise HTTPException(400, "首次配置向量模型必须提供 API Key")
    return await request.app.state.platform.embeddings.create(
        name=body.name,
        provider=body.provider,
        model=body.model,
        base_url=body.baseUrl.rstrip("/"),
        api_key=body.apiKey.strip(),
        dim=body.dim,
        is_default=body.isDefault,
    )


@router.post("/admin/embeddings/{model_id}/default")
async def set_embedding_default(
    request: Request, model_id: str, principal: Principal = Depends(require_platform_admin)
) -> dict[str, Any]:
    """把某个向量模型设为默认。"""
    embeddings = request.app.state.platform.embeddings
    rows = await embeddings.list()
    if not any(row["id"] == model_id for row in rows):
        raise HTTPException(404, "向量模型不存在")
    await embeddings.set_default(model_id)
    return next(row for row in await embeddings.list() if row["id"] == model_id)


@router.delete("/admin/embeddings/{model_id}")
async def delete_embedding(
    request: Request, model_id: str, principal: Principal = Depends(require_platform_admin)
) -> dict[str, Any]:
    deleted = await request.app.state.platform.embeddings.delete(model_id)
    if not deleted:
        raise HTTPException(404, "向量模型不存在")
    return {"deleted": True, "modelId": model_id}


@router.post("/admin/knowledge/reindex")
async def reindex_knowledge(
    request: Request, orgId: str, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    """把知识库文档重新切块并向量化（租户隔离，按 org 存储）。"""
    if not principal.can_manage_org(orgId):
        raise HTTPException(403, "需要该组织的管理员权限")
    return await request.app.state.platform.vector.reindex(orgId)


@router.get("/admin/knowledge/events")
async def knowledge_index_events(
    request: Request, orgId: str, limit: int = 20, principal: Principal = Depends(get_principal)
) -> list[dict[str, Any]]:
    """查询最近的索引事件，便于观察后台重建/删除的实时状态。"""
    if not principal.can_manage_org(orgId):
        raise HTTPException(403, "需要该组织的管理员权限")
    return await request.app.state.platform.db.fetch(
        "SELECT id, doc_id, event_type, status, attempts, last_error, payload_json, "
        "created_at, updated_at FROM plat_index_events WHERE org_id = ? "
        "ORDER BY created_at DESC LIMIT ?",
        (orgId, max(1, min(limit, 100))),
    )


@router.get("/admin/knowledge/versions")
async def knowledge_versions(
    request: Request, orgId: str, docId: str, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    """平台知识库文档的版本链与审计记录。"""
    if not principal.can_manage_org(orgId):
        raise HTTPException(403, "需要该组织的管理员权限")
    return await version_history(request.app.state.platform.db, orgId, docId)


@router.get("/admin/knowledge/snapshot")
async def knowledge_snapshot(
    request: Request, orgId: str, docId: str, asOf: str,
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """按业务有效时间查询某一时刻的知识内容。"""
    if not principal.can_manage_org(orgId):
        raise HTTPException(403, "需要该组织的管理员权限")
    chunks = await snapshot_at(request.app.state.platform.db, orgId, docId, asOf)
    return {"asOf": asOf, "docId": docId, "chunks": chunks}


@router.post("/admin/knowledge/rollback")
async def knowledge_rollback(
    request: Request, orgId: str, docId: str, body: dict[str, Any],
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """回滚平台知识库文档到历史版本。"""
    if not principal.can_manage_org(orgId):
        raise HTTPException(403, "需要该组织的管理员权限")
    try:
        result = await rollback_to(
            request.app.state.platform.db,
            orgId,
            docId,
            int(body.get("targetVersion") or 0),
            actor=principal.user_id,
            reason=str(body.get("reason") or ""),
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    result.pop("vectorItems", [])
    result["vectorSync"] = "outbox"
    return result


@router.post("/admin/knowledge/maintenance")
async def run_knowledge_maintenance(
    request: Request,
    orgId: str,
    retentionDays: int = Query(30, ge=1, le=365),
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """清理超保留期版本，并以关系库为准对账向量库。"""
    if not principal.can_manage_org(orgId):
        raise HTTPException(403, "需要该组织的管理员权限")
    platform = request.app.state.platform
    cleanup = await cleanup_expired_versions(platform.db, retention_days=retentionDays)
    reconcile = await reconcile_vectors(platform.db, platform.vector.vector_store, orgId)
    return {"cleanup": cleanup, "reconcile": reconcile}


@router.get("/admin/knowledge/search")
async def search_knowledge(
    request: Request, orgId: str, q: str, limit: int = 5, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    if not principal.can_manage_org(orgId):
        raise HTTPException(403, "需要该组织的管理员权限")
    return await request.app.state.platform.vector.search(orgId, q, limit)


@router.get("/admin/knowledge/stats")
async def knowledge_stats(
    request: Request, orgId: str, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    if not principal.can_manage_org(orgId):
        raise HTTPException(403, "需要该组织的管理员权限")
    return await request.app.state.platform.vector.stats(orgId)


class ProviderUsageBody(BaseModel):
    provider: str = Field(min_length=1, max_length=64)
    usageApi: str | None = None
    apiKey: str | None = None


@router.get("/admin/usage")
async def usage_summary(
    request: Request,
    orgId: str,
    days: int = 30,
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """租户用量与配额：本月合计、按模型拆分、按日序列、最近明细。"""
    if not principal.can_manage_org(orgId):
        raise HTTPException(403, "需要该组织的管理员权限")
    return await request.app.state.platform.usage.summary(orgId, days)


@router.post("/admin/usage/provider")
async def provider_usage(
    request: Request,
    body: ProviderUsageBody,
    principal: Principal = Depends(require_platform_admin),
) -> dict[str, Any]:
    """按供应商拉取其用量 API 数据，返回原始响应供前端展示。"""
    try:
        payload = await fetch_provider_usage(body.provider, body.usageApi, body.apiKey)
        return {"provider": body.provider, "data": payload}
    except ModelRegistryError as exc:
        raise HTTPException(exc.status, exc.message) from exc
    except Exception as exc:
        return {"provider": body.provider, "data": None, "error": f"{type(exc).__name__}: {exc}"}


@router.get("/admin/overview")
async def overview(
    request: Request,
    principal: Principal = Depends(require_platform_admin),
) -> dict[str, Any]:
    """平台总览：组织数、账号数、模型配置、MCP 与后台任务状态。"""
    platform = request.app.state.platform
    orgs = await platform.tenants.list()
    business_orgs = [o for o in orgs if o["orgId"] != PLATFORM_ORG_ID]
    accounts = await platform.accounts.list_all()
    described = await platform.models.describe(None)
    return {
        "authEnabled": True,
        "model": {
            "configured": described["configured"],
            "total": described["total"],
            "provider": (described.get("model") or {}).get("provider"),
            "name": (described.get("model") or {}).get("name"),
            "model": (described.get("model") or {}).get("model"),
        },
        "orgs": len(business_orgs),
        "accounts": len(accounts),
        "admins": sum(1 for a in accounts if a.get("role") in ("org_admin", "platform_admin")),
        "disabledAccounts": sum(1 for a in accounts if (a.get("status") or "active") != "active"),
        "backends": {
            "database": platform.db.dialect,
            "state": getattr(platform.state_store, "name", "unknown"),
            "rateLimiter": platform.limiter.backend,
            "skillBackend": await _skill_backend(platform, business_orgs[0]["orgId"]) if business_orgs else None,
        },
        "planModeDefault": bool(getattr(platform.settings, "plan_mode_default", False)),
    }


@router.get("/admin/orgs")
async def list_orgs(
    request: Request,
    principal: Principal = Depends(require_platform_admin),
) -> list[dict[str, Any]]:
    platform = request.app.state.platform
    orgs = await platform.tenants.list()
    result: list[dict[str, Any]] = []
    for org in orgs:
        settings = await platform.org_settings.get(org["orgId"])
        result.append({**org, "settings": settings})
    return result


@router.post("/admin/orgs")
async def create_org(
    request: Request,
    body: OrgCreateBody,
    principal: Principal = Depends(require_platform_admin),
) -> dict[str, Any]:
    platform = request.app.state.platform
    if await platform.tenants.get_org(body.orgId):
        raise HTTPException(409, "组织标识已存在")
    await platform.tenants.create_org(body.orgId, body.name, body.orgId, principal.account.email, body.mode)
    await platform.rules.seed_defaults(body.orgId)
    await platform.org_settings.get(body.orgId)
    await platform.mcp.ensure_seed(body.orgId, "builtin_business", platform.settings.builtin_mcp_url, builtin=True)
    created_admin: dict[str, Any] | None = None
    if body.adminEmail:
        created_admin = await platform.auth.create_user(
            actor=principal,
            org_id=body.orgId,
            email=body.adminEmail,
            name=body.adminName,
            role=Role.ORG_ADMIN,
        )
    return {"org": await platform.tenants.get_org(body.orgId), "admin": created_admin}


@router.patch("/admin/orgs/{org_id}")
async def update_org(
    request: Request,
    org_id: str,
    body: OrgUpdateBody,
    principal: Principal = Depends(require_platform_admin),
) -> dict[str, Any]:
    platform = request.app.state.platform
    org = await platform.tenants.get_org(org_id)
    if org is None:
        raise HTTPException(404, "组织不存在")
    if body.name:
        await platform.tenants.rename_org(org_id, body.name)
    if body.status:
        if org_id == PLATFORM_ORG_ID and body.status != "active":
            raise HTTPException(400, "平台组织不能停用")
        await platform.tenants.set_org_status(org_id, body.status)
    if body.mode:
        await platform.tenants.set_mode(org_id, body.mode)
    return await platform.tenants.get_org(org_id) or {}


@router.get("/admin/org-settings")
async def get_org_settings(
    request: Request,
    orgId: str,
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """租户管理员也能读自己组织的特性开关。"""
    if not principal.can_manage_org(orgId):
        raise HTTPException(403, "需要该组织的管理员权限")
    return await request.app.state.platform.org_settings.get(orgId)


@router.put("/admin/org-settings")
async def put_org_settings(
    request: Request,
    body: OrgSettingsBody,
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    platform = request.app.state.platform
    if not principal.can_manage_org(body.orgId):
        raise HTTPException(403, "需要该组织的管理员权限")
    if body.skillBackend and not principal.is_platform_admin:
        raise HTTPException(403, "只有平台管理员可以切换技能后端")
    if body.modelId:
        if not await platform.model_repo.is_eligible(body.modelId, body.orgId):
            raise HTTPException(400, "该模型未分配给当前租户，不能绑定")
    return await platform.org_settings.set(
        body.orgId,
        plan_mode_default=body.planModeDefault,
        subagent_enabled=body.subagentEnabled,
        skill_backend=body.skillBackend,
        model_id=body.modelId,
        clear_model=body.clearModel,
        monthly_token_quota=body.monthlyTokenQuota,
        monthly_cost_quota=body.monthlyCostQuota,
        notify_webhook=body.notifyWebhook,
        config_json=body.configJson,
    )


async def _skill_backend(platform: Any, org_id: str) -> str:
    settings_row = await platform.org_settings.get(org_id)
    return settings_row["skillBackend"]
