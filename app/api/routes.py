"""HTTP 接口：租户控制台与 Agent 流式端点。"""

from __future__ import annotations

import asyncio
import base64
import re
import secrets
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi import Response
from fastapi.responses import JSONResponse, StreamingResponse

from app.api.schemas import (
    ApproveRequest,
    ChatRequest,
    McpCreateRequest,
    ModeUpdateRequest,
    RuleCreateRequest,
    SessionCreateRequest,
    SkillCreateRequest,
)
from app import hr_docs, hr_service
from app.api.sse import sse_response
from app.knowledge_versioning import rollback_to, snapshot_at, version_history
from app.auth.deps import get_principal
from app.config import settings
from app.mcp_registry import probe
from app.platform import Platform
from app.tenancy import TenantContext, TenantError

# 公开路由：健康检查（不返回密钥细节）
public_router = APIRouter()


def _guard_query_org(request: Request) -> None:
    """统一校验 query 里的 orgId，防止普通用户跨租户读取。"""
    principal = getattr(request.state, "principal", None)
    if principal is None:
        return
    org_id = request.query_params.get("orgId")
    if org_id and not principal.can_access_org(org_id):
        raise HTTPException(403, "无权访问该组织")


# 受保护路由：先认证，再校验 query 中的组织归属
router = APIRouter(dependencies=[Depends(get_principal), Depends(_guard_query_org)])


def _principal(request: Request):
    principal = getattr(request.state, "principal", None)
    if principal is None:
        raise HTTPException(401, "未登录")
    return principal


def _require_org_admin(request: Request, org_id: str) -> None:
    """写类操作要求租户管理员；平台管理员天然通过。"""
    if not _principal(request).can_manage_org(org_id):
        raise HTTPException(403, "需要该组织的管理员权限")


def _require_platform_admin(request: Request) -> None:
    if not _principal(request).is_platform_admin:
        raise HTTPException(403, "需要平台管理员权限")


def _assert_self_or_admin(request: Request, user_id: str) -> None:
    principal = _principal(request)
    if user_id != principal.user_id and not principal.account.is_admin:
        raise HTTPException(403, "只能查看自己的数据")


def _platform(request: Request) -> Platform:
    platform = getattr(request.app.state, "platform", None)
    if platform is None:  # pragma: no cover - lifespan always sets it
        raise HTTPException(503, "platform not ready")
    return platform


def _ctx(
    request: Request,
    *,
    org_id: str = "",
    user_id: str = "",
    session_id: str = "",
    agent_id: str = "default",
    role: str = "",
) -> TenantContext:
    """从登录主体推导租户上下文。

    - 组织默认取登录账号所属组织；平台管理员可以显式指定其它组织；
    - 用户默认取登录账号；只有管理员才能代他人操作；
    - 角色永远来自账号，不信任请求头或请求体。
    """
    principal = getattr(request.state, "principal", None)
    if principal is None:
        raise HTTPException(401, "未登录")
    headers = request.headers
    org_id = org_id or headers.get("x-org-id", "") or principal.org_id
    if not principal.can_access_org(org_id):
        raise HTTPException(403, "无权访问该组织")
    user_id = user_id or headers.get("x-user-id", "") or principal.user_id
    if user_id != principal.user_id and not principal.account.is_admin:
        raise HTTPException(403, "只能以自己的身份发起会话")
    session_id = session_id or headers.get("x-session-id", "")
    agent_id = agent_id or headers.get("x-agent-id", "default")
    if not session_id:
        raise HTTPException(400, "sessionId 必填")
    try:
        return TenantContext(
            org_id=org_id,
            user_id=user_id,
            session_id=session_id,
            agent_id=agent_id,
            role=principal.role.value,
            data_scope={"org_id": org_id},
        )
    except TenantError as exc:
        raise HTTPException(400, str(exc)) from exc


async def _require_tenant(platform: Platform, org_id: str) -> None:
    if not await platform.tenants.exists(org_id):
        raise HTTPException(404, f"unknown org: {org_id}")


# ---------------------------------------------------------------------------
# 健康检查 / 租户
# ---------------------------------------------------------------------------
@public_router.get("/health")
async def health(request: Request) -> dict[str, Any]:
    """健康检查：公开可访问，但不回传密钥与路径细节。"""
    payload = await _platform(request).health()
    model = payload.get("model") or {}
    payload["model"] = {
        "configured": bool(model.get("configured")),
        "provider": model.get("provider"),
        "name": model.get("name"),
        "model": model.get("model"),
        "total": model.get("total", 0),
        "offline": False,
    }
    return payload


@router.get("/models/current")
async def current_model(
    request: Request, orgId: str | None = None
) -> dict[str, Any]:
    """当前请求者所在组织实际使用的模型（不含密钥）。"""
    platform = _platform(request)
    principal = _principal(request)
    target = orgId or principal.org_id
    if not principal.can_access_org(target):
        raise HTTPException(403, "无权访问该组织")
    described = await platform.models.describe(target)
    assigned = await platform.models.catalog(target)
    bound = None
    if target:
        settings_row = await platform.org_settings.get(target)
        bound = settings_row.get("modelId")
    return {
        "orgId": target,
        **described,
        "boundModelId": bound,
        "available": assigned,
        "managedBy": "platform_admin",
    }


@router.get("/models/catalog")
async def model_catalog(request: Request, orgId: str | None = None) -> list[dict[str, Any]]:
    """本租户可用的模型清单（平台已分配且启用），供租户管理员选择。"""
    principal = _principal(request)
    target = orgId or principal.org_id
    if not principal.can_access_org(target):
        raise HTTPException(403, "无权访问该组织")
    if not principal.account.is_admin:
        raise HTTPException(403, "需要管理员权限")
    return await _platform(request).models.catalog(target)


@router.get("/tenants")
async def tenants(request: Request) -> list[dict[str, Any]]:
    """租户列表：平台管理员看全部；Demo 开关下额外暴露预置行业租户。"""
    principal = request.state.principal
    rows = await _platform(request).tenants.list()
    if principal.is_platform_admin:
        return rows
    visible = [row for row in rows if row["orgId"] == principal.org_id]
    if settings.demo_industry_switch:
        visible_ids = {row["orgId"] for row in visible}
        visible.extend(
            row
            for row in rows
            if row["orgId"] in settings.demo_industry_org_id_set and row["orgId"] not in visible_ids
        )
    return visible


# ---------------------------------------------------------------------------
# HR 共享服务工作台
# ---------------------------------------------------------------------------
@router.get("/hr/overview")
async def hr_overview(request: Request, orgId: str) -> dict[str, Any]:
    """岗位、简历评分、面试反馈与入职待办的实时概览。"""
    if not _principal(request).can_access_org(orgId):
        raise HTTPException(403, "无权访问该组织")
    return hr_service.overview(settings.business_db_path, orgId)


@router.post("/hr/jobs/generate")
async def hr_generate_job(request: Request, body: dict[str, Any]) -> dict[str, Any]:
    org_id = str(body.get("orgId") or "")
    if not _principal(request).can_access_org(org_id):
        raise HTTPException(403, "无权访问该组织")
    title = str(body.get("title") or "")
    history = (
        hr_service.find_similar_jobs(settings.business_db_path, org_id, title)
        if bool(body.get("useHistory")) else []
    )
    return hr_service.generate_job_draft(
        title,
        str(body.get("requirement") or ""),
        str(body.get("company") or ""),
        str(body.get("department") or ""),
        history,
    )


@router.get("/hr/jobs")
async def hr_list_jobs(request: Request, orgId: str) -> list[dict[str, Any]]:
    if not _principal(request).can_access_org(orgId):
        raise HTTPException(403, "无权访问该组织")
    return hr_service.list_jobs(settings.business_db_path, orgId)


@router.post("/hr/jobs")
async def hr_create_job(request: Request, body: dict[str, Any]) -> dict[str, Any]:
    org_id = str(body.get("orgId") or "")
    if not _principal(request).can_access_org(org_id):
        raise HTTPException(403, "无权访问该组织")
    try:
        return hr_service.create_job(settings.business_db_path, org_id, body)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.put("/hr/jobs/{job_id}")
async def hr_update_job(request: Request, job_id: str, body: dict[str, Any]) -> dict[str, Any]:
    org_id = str(body.get("orgId") or "")
    if not _principal(request).can_access_org(org_id):
        raise HTTPException(403, "无权访问该组织")
    try:
        return hr_service.update_job(settings.business_db_path, org_id, job_id, body)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.delete("/hr/jobs/{job_id}")
async def hr_delete_job(request: Request, job_id: str, orgId: str) -> dict[str, Any]:
    if not _principal(request).can_access_org(orgId):
        raise HTTPException(403, "无权访问该组织")
    if not hr_service.delete_job(settings.business_db_path, orgId, job_id):
        raise HTTPException(404, "职位不存在")
    return {"deleted": True}


@router.put("/hr/candidates/{resume_id}/status")
async def hr_update_candidate_status(
    request: Request, resume_id: str, orgId: str, body: dict[str, Any]
) -> dict[str, Any]:
    if not _principal(request).can_access_org(orgId):
        raise HTTPException(403, "无权访问该组织")
    try:
        record = hr_service.update_candidate_status(
            settings.business_db_path, orgId, resume_id, str(body.get("status") or "")
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if record is None:
        raise HTTPException(404, "候选人不存在")
    return record


@router.post("/hr/candidates/{resume_id}/rescore")
async def hr_rescore_candidate(request: Request, resume_id: str, orgId: str) -> dict[str, Any]:
    if not _principal(request).can_access_org(orgId):
        raise HTTPException(403, "无权访问该组织")
    record = hr_service.rescore_candidate(settings.business_db_path, orgId, resume_id)
    if record is None:
        raise HTTPException(404, "候选人不存在")
    return record


@router.get("/hr/candidate")
async def hr_candidate(request: Request, orgId: str, candidateId: str) -> dict[str, Any]:
    if not _principal(request).can_access_org(orgId):
        raise HTTPException(403, "无权访问该组织")
    record = hr_service.candidate_detail(settings.business_db_path, orgId, candidateId)
    if record is None:
        raise HTTPException(404, "候选人不存在")
    return record


@router.post("/hr/invite-draft")
async def hr_invite_draft(request: Request, body: dict[str, Any]) -> dict[str, Any]:
    org_id = str(body.get("orgId") or "")
    if not _principal(request).can_access_org(org_id):
        raise HTTPException(403, "无权访问该组织")
    markdown = hr_service.invite_draft(
        settings.business_db_path,
        org_id,
        str(body.get("candidateIds") or "top2"),
        str(body.get("scheduledAt") or ""),
    )
    return {"markdown": markdown}


@router.post("/hr/actions")
async def hr_action(request: Request, body: dict[str, Any]) -> dict[str, Any]:
    """高风险 HR 写操作；前端必须先弹出确认框并由用户确认。"""
    platform = _platform(request)
    principal = _principal(request)
    org_id = str(body.get("orgId") or "")
    if not principal.can_access_org(org_id):
        raise HTTPException(403, "无权访问该组织")
    if not body.get("confirm"):
        raise HTTPException(400, "高风险操作必须人工确认")
    action = str(body.get("action") or "")
    candidate_ids = str(body.get("candidateIds") or "")
    scheduled_at = str(body.get("scheduledAt") or "")
    try:
        result = hr_service.apply_action(
            settings.business_db_path,
            org_id,
            action,
            candidate_ids,
            scheduled_at,
            str(body.get("note") or ""),
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    tool_name = {
        "invite": "hr_send_invite",
        "offer": "hr_send_offer",
        "reject": "hr_reject_candidate",
        "shortlist": "hr_add_shortlist",
        "background_check": "hr_background_check_write",
        "onboarding": "hr_onboarding_advance",
    }.get(action, "hr_action")
    session_id = str(body.get("sessionId") or "")
    for event, decision in (("permission.ask", "ask"), ("approval.allow", "allow"), ("hr.action", "allow")):
        await platform.audit.add(
            org_id=org_id,
            user_id=principal.user_id,
            session_id=session_id,
            agent_id="hr-workbench",
            event=event,
            tool_name=tool_name,
            action=result["label"],
            target=",".join(result["candidateIds"]),
            decision=decision,
            stage="ui-confirm" if event != "hr.action" else "tool",
            ok=True,
            detail=f"人工确认后执行：{result['label']}；时间：{result['scheduledAt']}",
        )
    return result


@router.get("/hr/documents")
async def hr_documents(request: Request, orgId: str) -> list[dict[str, Any]]:
    """HR 图文知识库列表；只展示当前租户文档。"""
    if not _principal(request).can_access_org(orgId):
        raise HTTPException(403, "无权访问该组织")
    return await asyncio.to_thread(hr_docs.list_documents, settings.business_db_path, orgId)


@router.get("/hr/documents/{document_id}")
async def hr_document_detail(request: Request, document_id: str, orgId: str) -> dict[str, Any]:
    if not _principal(request).can_access_org(orgId):
        raise HTTPException(403, "无权访问该组织")
    record = await asyncio.to_thread(hr_docs.get_document, settings.business_db_path, orgId, document_id)
    if record is None:
        raise HTTPException(404, "文档不存在")
    return record


@router.post("/hr/documents")
async def hr_document_import(request: Request, body: dict[str, Any]) -> dict[str, Any]:
    """导入图文文档；内容未变化时跳过重复向量化。"""
    platform = _platform(request)
    principal = _principal(request)
    org_id = str(body.get("orgId") or "")
    if not principal.can_manage_org(org_id):
        raise HTTPException(403, "只有管理员可以导入知识库文档")
    text = str(body.get("text") or "")
    if not text.strip() and not body.get("images"):
        raise HTTPException(400, "文档内容不能为空")
    images = body.get("images") or []
    if not isinstance(images, list):
        raise HTTPException(400, "images 必须是数组")
    assets = body.get("assets") or []
    if not isinstance(assets, list):
        raise HTTPException(400, "assets 必须是数组")
    try:
        result = await hr_docs.import_document(
            platform, settings.business_db_path, org_id, str(body.get("title") or ""),
            text, images, assets, document_id=str(body.get("documentId") or "") or None,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    await platform.audit.add(
        org_id=org_id,
        user_id=principal.user_id,
        session_id=str(body.get("sessionId") or ""),
        agent_id="hr-workbench",
        event="hr.document",
        tool_name="hr_document_import",
        action=str(result["status"]),
        target=str(result["documentId"]),
        decision="allow",
        stage="tool",
        ok=True,
        detail=f"分块 {result['chunks']}，图片 {result['images']}，原文 {result.get('fullTextChars', 0)} 字符",
    )
    return result


@router.post("/hr/documents/search")
async def hr_document_search(request: Request, body: dict[str, Any]) -> dict[str, Any]:
    org_id = str(body.get("orgId") or "")
    if not _principal(request).can_access_org(org_id):
        raise HTTPException(403, "无权访问该组织")
    return await hr_docs.search_documents(
        _platform(request), settings.business_db_path, org_id, str(body.get("query") or "")
    )


@router.delete("/hr/documents/{document_id}")
async def hr_document_delete(request: Request, document_id: str, orgId: str) -> dict[str, Any]:
    """删除知识文档及其分块；仅管理员可操作。"""
    principal = _principal(request)
    if not principal.can_manage_org(orgId):
        raise HTTPException(403, "只有管理员可以删除知识库文档")
    deleted = await hr_docs.delete_document(
        _platform(request), settings.business_db_path, orgId, document_id
    )
    if not deleted:
        raise HTTPException(404, "文档不存在")
    return {"deleted": True, "documentId": document_id}


@router.post("/hr/documents/{document_id}/rename")
async def hr_document_rename(
    request: Request, document_id: str, orgId: str, body: dict[str, Any]
) -> dict[str, Any]:
    """重命名文档并保留原 ID，避免标题变更导致版本链断裂。"""
    principal = _principal(request)
    if not principal.can_manage_org(orgId):
        raise HTTPException(403, "只有管理员可以重命名知识库文档")
    title = str(body.get("title") or "").strip()
    if not title:
        raise HTTPException(400, "标题不能为空")
    try:
        return await hr_docs.rename_document(
            _platform(request), settings.business_db_path, orgId, document_id, title
        )
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/hr/documents/{document_id}/versions")
async def hr_document_versions(request: Request, document_id: str, orgId: str) -> dict[str, Any]:
    """查看文档的版本链、快照与审计事件。"""
    if not _principal(request).can_access_org(orgId):
        raise HTTPException(403, "无权访问该组织")
    return await version_history(_platform(request).db, orgId, document_id)


@router.get("/hr/documents/{document_id}/snapshot")
async def hr_document_snapshot(
    request: Request, document_id: str, orgId: str, asOf: str
) -> dict[str, Any]:
    """按业务有效时间查询某一时刻的文档内容。"""
    if not _principal(request).can_access_org(orgId):
        raise HTTPException(403, "无权访问该组织")
    chunks = await snapshot_at(_platform(request).db, orgId, document_id, asOf)
    return {"asOf": asOf, "documentId": document_id, "chunks": chunks}


@router.post("/hr/documents/{document_id}/rollback")
async def hr_document_rollback(
    request: Request, document_id: str, orgId: str, body: dict[str, Any]
) -> dict[str, Any]:
    """回滚到历史版本；内容相同时直接复用历史向量。"""
    principal = _principal(request)
    if not principal.can_manage_org(orgId):
        raise HTTPException(403, "只有管理员可以回滚知识库文档")
    try:
        result = await rollback_to(
            _platform(request).db,
            orgId,
            document_id,
            int(body.get("targetVersion") or 0),
            actor=principal.user_id,
            reason=str(body.get("reason") or ""),
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    result.pop("vectorItems", [])
    result["vectorSync"] = "outbox"
    return result


# ---------------------------------------------------------------------------
# 会话
# ---------------------------------------------------------------------------
@router.get("/sessions")
async def list_sessions(request: Request, orgId: str, userId: str) -> list[dict[str, Any]]:
    platform = _platform(request)
    await _require_tenant(platform, orgId)
    return await platform.sessions.list(orgId, userId)


@router.post("/sessions")
async def create_session(request: Request, body: SessionCreateRequest) -> dict[str, Any]:
    platform = _platform(request)
    if not _principal(request).can_access_org(body.orgId):
        raise HTTPException(403, "无权在该组织下创建会话")
    _assert_self_or_admin(request, body.userId)
    if not await platform.tenants.exists(body.orgId, body.userId):
        raise HTTPException(404, f"unknown user {body.userId} in org {body.orgId}")
    session_id = body.sessionId or f"s-{secrets.token_hex(4)}"
    try:
        ctx = TenantContext(
            org_id=body.orgId, user_id=body.userId, session_id=session_id, agent_id=body.agentId
        )
    except TenantError as exc:
        raise HTTPException(400, str(exc)) from exc
    await platform.sessions.ensure(body.orgId, body.userId, session_id, body.agentId, body.title)
    ctx.ensure_dirs()
    return await platform.sessions.get(body.orgId, body.userId, session_id) or {}


@router.delete("/sessions")
async def delete_session(request: Request, orgId: str, userId: str, sessionId: str) -> dict[str, Any]:
    platform = _platform(request)
    _assert_self_or_admin(request, userId)
    ctx = TenantContext(org_id=orgId, user_id=userId, session_id=sessionId)
    await platform.state_store.delete(ctx.kv_namespace)
    deleted = await platform.sessions.delete(orgId, userId, sessionId)
    session_dir = ctx.session_dir
    if session_dir.exists() and str(session_dir).startswith(str(ctx.workspace)):
        shutil.rmtree(session_dir, ignore_errors=True)
    return {"deleted": deleted, "sessionId": sessionId}


@router.get("/sessions/messages")
async def session_messages(request: Request, orgId: str, userId: str, sessionId: str) -> list[dict[str, Any]]:
    from agentscope.state import AgentState

    platform = _platform(request)
    _assert_self_or_admin(request, userId)
    ctx = TenantContext(org_id=orgId, user_id=userId, session_id=sessionId)
    blob = await platform.state_store.get(ctx.kv_namespace)
    if blob is None:
        return []
    try:
        state = AgentState.model_validate(blob)
    except Exception:
        return []
    messages: list[dict[str, Any]] = []
    for msg in state.context:
        item: dict[str, Any] = {
            "replyId": getattr(msg, "id", ""),
            "role": msg.role,
            "name": msg.name,
            "createdAt": msg.created_at,
            "text": msg.get_text_content() or "",
            "toolCalls": [],
            "toolResults": [],
        }
        for block in msg.get_content_blocks("tool_call"):
            item["toolCalls"].append(
                {
                    "id": block.id,
                    "name": block.name,
                    "input": block.input,
                    "state": block.state.value if hasattr(block.state, "value") else str(block.state),
                }
            )
        for block in msg.get_content_blocks("tool_result"):
            output = block.output
            if isinstance(output, list):
                output = "\n".join(getattr(b, "text", str(b)) for b in output)
            item["toolResults"].append(
                {
                    "id": block.id,
                    "name": block.name,
                    "state": block.state.value if hasattr(block.state, "value") else str(block.state),
                    "output": str(output or "")[:4000],
                }
            )
        messages.append(item)

    # 回放补齐审批记录：已解决与仍挂起的都按 replyId 挂到对应助手消息上
    approvals = await platform.approvals.list_for_session(orgId, userId, sessionId)
    by_reply: dict[str, list[dict[str, Any]]] = {}
    for approval in approvals:
        by_reply.setdefault(approval["replyId"], []).append(
            {
                "id": approval["id"],
                "status": approval["status"],
                "decision": approval["decision"],
                "remember": approval["remember"],
                "decidedAt": approval["decidedAt"],
                "expiresAt": approval["expiresAt"],
                "toolCalls": approval["payload"].get("toolCalls", []),
                "mode": approval["payload"].get("mode"),
            }
        )
    for item in messages:
        reply_id = item.get("replyId")
        if reply_id and reply_id in by_reply:
            item["approvals"] = by_reply[reply_id]
    # 有些消息没有 replyId 字段，用工具调用 id 兜底匹配
    for item in messages:
        if item.get("approvals"):
            continue
        call_ids = {call["id"] for call in item.get("toolCalls", [])}
        if not call_ids:
            continue
        matched = [
            approval
            for reply_approvals in by_reply.values()
            for approval in reply_approvals
            if call_ids & {call["id"] for call in approval["toolCalls"]}
        ]
        if matched:
            item["approvals"] = matched
    return messages


# ---------------------------------------------------------------------------
# Agent 流式对话
# ---------------------------------------------------------------------------
@router.post("/agent/chat")
async def chat(request: Request, body: ChatRequest):
    platform = _platform(request)
    ctx = _ctx(
        request,
        org_id=body.orgId,
        user_id=body.userId,
        session_id=body.sessionId,
        agent_id=body.agentId,
    )
    return sse_response(platform.runtime.stream_turn(ctx, body.message))


@router.post("/attachments")
async def upload_attachment(request: Request, body: dict[str, Any]) -> dict[str, Any]:
    """把对话附件写进当前用户的工作区，Agent 可用文件工具直接读取。"""
    platform = _platform(request)
    ctx = _ctx(
        request,
        org_id=str(body.get("orgId") or ""),
        user_id=str(body.get("userId") or ""),
        session_id=str(body.get("sessionId") or ""),
    )
    name = str(body.get("name") or "").strip()
    data_url = str(body.get("dataUrl") or "")
    kind = "image" if str(body.get("kind") or "") == "image" else "doc"
    if not name:
        raise HTTPException(400, "附件名称不能为空")
    header, sep, encoded = data_url.partition(",")
    if not sep or not header.startswith("data:"):
        raise HTTPException(400, "附件内容格式不正确")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except ValueError as exc:
        raise HTTPException(400, "附件内容无法解析") from exc
    if not raw:
        raise HTTPException(400, "附件内容为空")
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(400, "单个附件不能超过 10MB")
    safe_name = re.sub(r"[^\w.\-() （）\[\]【】]+", "_", Path(name).name)[:120] or "attachment"
    uploads = ctx.workspace / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    target = uploads / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:6]}-{safe_name}"
    await asyncio.to_thread(target.write_bytes, raw)
    relative = target.relative_to(ctx.workspace).as_posix()
    mime = header[5:].split(";")[0] or "application/octet-stream"
    await platform.audit.add(
        org_id=ctx.org_id,
        user_id=ctx.user_id,
        session_id=ctx.session_id,
        agent_id=ctx.agent_id,
        event="attachment.upload",
        tool_name="attachment_upload",
        action="create",
        target=relative,
        decision="allow",
        stage="tool",
        ok=True,
        detail=f"{kind} · {len(raw)} bytes",
    )
    return {"path": relative, "name": name, "size": len(raw), "kind": kind, "mime": mime}


@router.post("/agent/approve")
async def approve(request: Request, body: ApproveRequest):
    platform = _platform(request)
    ctx = _ctx(
        request,
        org_id=body.orgId,
        user_id=body.userId,
        session_id=body.sessionId,
    )
    return sse_response(
        platform.runtime.stream_resume(ctx, body.approvalId, body.decision, body.remember)
    )


# ---------------------------------------------------------------------------
# 审批 / 权限
# ---------------------------------------------------------------------------
@router.post("/sessions/plan-mode")
async def set_plan_mode(request: Request, body: dict[str, Any]) -> dict[str, Any]:
    """开启/关闭会话的计划模式；开启时自动创建计划。"""
    platform = _platform(request)
    ctx = _ctx(
        request,
        org_id=str(body.get("orgId") or ""),
        user_id=str(body.get("userId") or ""),
        session_id=str(body.get("sessionId") or ""),
    )
    enabled = bool(body.get("enabled", True))
    result = await platform.plan_service.enable(ctx, enabled)
    await platform.sessions.touch(
        ctx.org_id, ctx.user_id, ctx.session_id, status="idle"
    )
    await platform.audit.add(
        org_id=ctx.org_id,
        user_id=ctx.user_id,
        session_id=ctx.session_id,
        agent_id=ctx.agent_id,
        event="plan.mode",
        action="toggle",
        target="on" if enabled else "off",
        decision="allow",
        stage="plan",
        ok=True,
    )
    return result


@router.get("/sessions/plan")
async def session_plan(request: Request, orgId: str, userId: str, sessionId: str) -> dict[str, Any]:
    """读取会话当前的计划模式与计划内容。"""
    platform = _platform(request)
    _assert_self_or_admin(request, userId)
    ctx = _ctx(request, org_id=orgId, user_id=userId, session_id=sessionId)
    return await platform.plan_service.state(ctx)


@router.get("/plans")
async def list_plans(request: Request, orgId: str, userId: str | None = None) -> list[dict[str, Any]]:
    platform = _platform(request)
    if userId is None:
        userId = str(_principal(request).user_id)
    _assert_self_or_admin(request, userId)
    return await platform.plan_service.plans.list(orgId, userId)


@router.get("/plans/{plan_id}")
async def get_plan(request: Request, plan_id: str, orgId: str) -> dict[str, Any]:
    platform = _platform(request)
    plan = await platform.plan_service.plans.get(plan_id)
    if plan is None or plan["orgId"] != orgId:
        raise HTTPException(404, "计划不存在")
    _assert_self_or_admin(request, plan["userId"])
    return plan


@router.delete("/plans/{plan_id}")
async def delete_plan(request: Request, plan_id: str, orgId: str) -> dict[str, Any]:
    """删除计划；只能删自己的（管理员可删本组织的）。"""
    platform = _platform(request)
    plan = await platform.plan_service.plans.get(plan_id)
    if plan is None or plan["orgId"] != orgId:
        raise HTTPException(404, "计划不存在")
    _assert_self_or_admin(request, plan["userId"])
    await platform.db.execute("DELETE FROM plat_plans WHERE id = ?", (plan_id,))
    return {"deleted": True, "planId": plan_id}


@router.get("/sessions/subagents")
async def list_subagents(
    request: Request, orgId: str, userId: str, sessionId: str
) -> list[dict[str, Any]]:
    """会话内子 Agent 运行记录。"""
    platform = _platform(request)
    _assert_self_or_admin(request, userId)
    return await platform.subagents.list(orgId, userId, sessionId)


@router.get("/approvals")
async def approvals(request: Request, orgId: str, userId: str | None = None) -> list[dict[str, Any]]:
    platform = _platform(request)
    await _require_tenant(platform, orgId)
    if userId is None and not _principal(request).account.is_admin:
        userId = _principal(request).user_id
    elif userId is not None:
        _assert_self_or_admin(request, userId)
    return await platform.approvals.list_pending(orgId, userId)


@router.get("/permissions")
async def permissions(request: Request, orgId: str) -> dict[str, Any]:
    platform = _platform(request)
    await _require_tenant(platform, orgId)
    overview = await platform.permissions.overview(orgId)
    overview["toolNames"] = [
        "Bash",
        "Write",
        "Edit",
        "Read",
        "Glob",
        "Grep",
        "sql_query",
        "skill_save",
    ]
    return overview


@router.put("/permissions")
async def update_mode(request: Request, body: ModeUpdateRequest) -> dict[str, Any]:
    platform = _platform(request)
    _require_org_admin(request, body.orgId)
    await _require_tenant(platform, body.orgId)
    await platform.tenants.set_mode(body.orgId, body.mode)
    return await platform.permissions.overview(body.orgId)


@router.post("/permissions/rules")
async def add_rule(request: Request, body: RuleCreateRequest) -> dict[str, Any]:
    platform = _platform(request)
    _require_org_admin(request, body.orgId)
    await _require_tenant(platform, body.orgId)
    rule = await platform.permissions.add_rule(
        org_id=body.orgId,
        tool_name=body.toolName,
        rule_content=body.ruleContent,
        behavior=body.behavior,
        note=body.note,
        created_by=request.headers.get("x-user-id", "console"),
    )
    return rule


@router.delete("/permissions/rules")
async def delete_rule(request: Request, orgId: str, ruleId: str) -> dict[str, Any]:
    platform = _platform(request)
    _require_org_admin(request, orgId)
    await _require_tenant(platform, orgId)
    return {"deleted": await platform.rules.delete(orgId, ruleId)}


# ---------------------------------------------------------------------------
# 技能
# ---------------------------------------------------------------------------
@router.get("/skills")
async def list_skills(request: Request, orgId: str) -> list[dict[str, Any]]:
    platform = _platform(request)
    await _require_tenant(platform, orgId)
    return await platform.skills.list(orgId)


@router.post("/skills")
async def create_skill(request: Request, body: SkillCreateRequest) -> dict[str, Any]:
    platform = _platform(request)
    _require_org_admin(request, body.orgId)
    await _require_tenant(platform, body.orgId)
    record = await platform.skills.upsert(
        body.orgId, body.name, body.description, body.content, created_by="console"
    )
    return {
        "orgId": record.get("org_id"),
        "name": record.get("name"),
        "description": record.get("description"),
        "content": record.get("content"),
        "version": record.get("version"),
        "updatedAt": record.get("updated_at"),
    }


@router.delete("/skills")
async def delete_skill(request: Request, orgId: str, name: str) -> dict[str, Any]:
    platform = _platform(request)
    _require_org_admin(request, orgId)
    await _require_tenant(platform, orgId)
    return {"deleted": await platform.skills.delete(orgId, name)}


# ---------------------------------------------------------------------------
# 审计 / 指标
# ---------------------------------------------------------------------------
@router.get("/audit")
async def audit(
    request: Request,
    orgId: str,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> list[dict[str, Any]]:
    platform = _platform(request)
    _require_org_admin(request, orgId)
    await _require_tenant(platform, orgId)
    return await platform.audit.list(orgId, limit, offset)


@router.get("/audit/export")
async def export_audit(request: Request, orgId: str) -> StreamingResponse:
    """导出审计 CSV，供 Excel / SIEM 使用。"""
    platform = _platform(request)
    _require_org_admin(request, orgId)
    await _require_tenant(platform, orgId)
    rows = await platform.audit.list(orgId, 5000, 0)

    def generate():
        yield "\ufeff时间,事件,用户,会话,工具,决策,阶段,成功,耗时ms,目标,详情\n"
        for row in reversed(rows):
            values = [
                row["ts"], row["event"], row["userId"], row["sessionId"], row["toolName"],
                row["decision"], row["stage"], "" if row["ok"] is None else str(row["ok"]).lower(),
                "" if row["elapsedMs"] is None else str(row["elapsedMs"]), row["target"], row["detail"],
            ]
            yield ",".join('"' + str(value).replace('"', '""') + '"' for value in values) + "\n"

    filename = f"audit-{orgId}.csv"
    return StreamingResponse(
        generate(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )




# ---------------------------------------------------------------------------
# 团队流水线 / 长期记忆 / 会话导出（控制台展示用）
# ---------------------------------------------------------------------------
@router.get("/sessions/teams")
async def session_teams(
    request: Request, orgId: str, userId: str, sessionId: str
) -> list[dict[str, Any]]:
    """会话内的团队流水线运行记录（步骤、耗时、最终产出）。"""
    platform = _platform(request)
    _assert_self_or_admin(request, userId)
    ctx = _ctx(request, org_id=orgId, user_id=userId, session_id=sessionId)
    return await platform.teams.list_runs(ctx)


@router.get("/teams")
async def list_teams(request: Request, orgId: str, userId: str) -> list[dict[str, Any]]:
    """当前用户可用团队规格（把团队名与角色顺序给前端）。"""
    platform = _platform(request)
    _assert_self_or_admin(request, userId)
    ctx = _ctx(request, org_id=orgId, user_id=userId, session_id="specs")
    platform.teams.ensure_default_specs(ctx)
    return [
        {"name": spec.name, "description": spec.description, "roles": spec.roles}
        for spec in platform.teams.list_specs(ctx)
    ]


@router.get("/agents/memory")
async def read_agent_memory(
    request: Request, orgId: str, userId: str, agentId: str = "default"
) -> dict[str, Any]:
    """读取某个 Agent 的长期记忆（MEMORY.md）。"""
    platform = _platform(request)
    _assert_self_or_admin(request, userId)
    ctx = _ctx(request, org_id=orgId, user_id=userId, session_id="memory", agent_id=agentId)
    content = platform.memory.read_memory(ctx)
    path = platform.memory.memory_path(ctx)
    stat = path.stat() if path.exists() else None
    return {
        "agentId": agentId,
        "content": content,
        "size": stat.st_size if stat else 0,
        "updatedAt": int(stat.st_mtime) if stat else None,
        "limit": 16000,
    }


@router.put("/agents/memory")
async def write_agent_memory(request: Request, body: dict[str, Any]) -> dict[str, Any]:
    """管理员可直接编辑 MEMORY.md（演示与纠偏用）。"""
    platform = _platform(request)
    org_id = str(body.get("orgId") or "")
    user_id = str(body.get("userId") or "")
    agent_id = str(body.get("agentId") or "default")
    _require_org_admin(request, org_id)
    _assert_self_or_admin(request, user_id)
    ctx = _ctx(request, org_id=org_id, user_id=user_id, session_id="memory", agent_id=agent_id)
    platform.memory.write_memory(ctx, str(body.get("content") or ""))
    await platform.audit.add(
        org_id=org_id,
        user_id=user_id,
        session_id="memory",
        agent_id=agent_id,
        event="memory.write",
        action="write",
        target=agent_id,
        decision="allow",
        stage="memory",
        ok=True,
        detail=f"{len(str(body.get('content') or ''))} 字符",
    )
    return await read_agent_memory(request, orgId=org_id, userId=user_id, agentId=agent_id)


@router.get("/sessions/export")
async def export_session(
    request: Request,
    orgId: str,
    userId: str,
    sessionId: str,
    format: str = Query("md", pattern="^(md|json)$"),
) -> Response:
    """把一次会话导出成 Markdown 或 JSON：消息、工具调用、审批、计划、团队运行。"""
    platform = _platform(request)
    _assert_self_or_admin(request, userId)
    messages = await session_messages(request, orgId=orgId, userId=userId, sessionId=sessionId)
    ctx = _ctx(request, org_id=orgId, user_id=userId, session_id=sessionId)
    plan = await platform.plan_service.state(ctx)
    teams = await platform.teams.list_runs(ctx)
    session = await platform.sessions.get(orgId, userId, sessionId) or {}

    if format == "json":
        payload = {
            "session": session,
            "messages": messages,
            "plan": plan,
            "teams": teams,
        }
        return JSONResponse(
            payload,
            headers={"Content-Disposition": f'attachment; filename="{sessionId}.json"'},
        )

    lines: list[str] = [
        f"# {session.get('title') or '会话导出'}",
        "",
        f"- 组织：{orgId}",
        f"- 用户：{userId}",
        f"- 会话：{sessionId}",
        f"- 状态：{session.get('status')}",
        f"- 导出时间：{datetime.now().astimezone().isoformat(timespec='seconds')}",
        "",
    ]
    if plan.get("plan"):
        lines += ["## 计划", "", plan["plan"].get("content") or "（空）", ""]
    lines += ["## 消息", ""]
    for index, message in enumerate(messages, start=1):
        role = "用户" if message["role"] == "user" else "Agent"
        lines.append(f"### {index}. {role} · {message.get('createdAt', '')}")
        if message.get("text"):
            lines.append(message["text"])
        for call in message.get("toolCalls", []):
            lines.append(f"- 调用 `{call['name']}`：`{(call.get('input') or '')[:300]}`")
        for result in message.get("toolResults", []):
            lines.append(f"- 结果 `{result['name']}`（{result['state']}）：{(result.get('output') or '')[:500]}")
        for approval in message.get("approvals", []):
            lines.append(
                f"- 审批 {approval['id']}：{approval['status']}"
                + (f" / {approval.get('decision')}" if approval.get("decision") else "")
            )
        lines.append("")
    if teams:
        lines += ["## 团队流水线", ""]
        for run in teams:
            lines.append(f"### {run['team']} · {run['status']} · {run['id']}")
            for step in run.get("steps", []):
                lines.append(f"- {step.get('index')}. {step.get('role')}（{step.get('status')}，{step.get('elapsedMs')}ms）")
            lines.append("")
    body = "\n".join(lines)
    return Response(
        content=body,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{sessionId}.md"'},
    )


@router.get("/metrics")
async def metrics(request: Request, orgId: str) -> dict[str, Any]:
    platform = _platform(request)
    _require_org_admin(request, orgId)
    await _require_tenant(platform, orgId)
    sessions = await platform.db.fetchval(
        "SELECT COUNT(*) FROM plat_sessions WHERE org_id = ?", (orgId,)
    )
    pending = await platform.db.fetchval(
        "SELECT COUNT(*) FROM plat_approvals WHERE org_id = ? AND status = 'pending'", (orgId,)
    )
    skills = await platform.skills.list(orgId)
    return {
        "orgId": orgId,
        "mode": await platform.tenants.get_mode(orgId),
        "sessions": sessions,
        "pendingApprovals": pending,
        "skills": len(skills),
        "audit": await platform.audit.summary(orgId),
        "limits": {
            "tenantRequestsPerMinute": platform.limiter.limit,
            "rateLimiterBackend": platform.limiter.backend,
        },
    }


# ---------------------------------------------------------------------------
# MCP 注册表
# ---------------------------------------------------------------------------
@router.get("/mcp")
async def list_mcp(request: Request, orgId: str) -> list[dict[str, Any]]:
    platform = _platform(request)
    await _require_tenant(platform, orgId)
    return await platform.mcp.list(orgId)


@router.post("/mcp")
async def add_mcp(request: Request, body: McpCreateRequest) -> dict[str, Any]:
    platform = _platform(request)
    _require_org_admin(request, body.orgId)
    await _require_tenant(platform, body.orgId)
    record = await platform.mcp.add(
        body.orgId, body.name, body.url, body.transport, body.authHeader
    )
    raw = await platform.mcp.get_raw(body.orgId, record["id"]) or record
    tools, error = await probe(raw)
    await platform.mcp.update_check(
        body.orgId, record["id"], "error" if error else "connected", tools, error
    )
    updated = await platform.mcp.get(body.orgId, record["id"])
    return {**(updated or record), "ok": not error, "error": error}


@router.post("/mcp/{server_id}/test")
async def test_mcp(request: Request, server_id: str, orgId: str) -> dict[str, Any]:
    platform = _platform(request)
    _require_org_admin(request, orgId)
    await _require_tenant(platform, orgId)
    server = await platform.mcp.get_raw(orgId, server_id)
    if server is None:
        raise HTTPException(404, "MCP 服务不存在")
    tenant = TenantContext(
        org_id=orgId,
        user_id=request.headers.get("x-user-id", "console"),
        session_id="mcp-test",
        role="admin",
    )
    tools, error = await probe(server, tenant)
    await platform.mcp.update_check(
        orgId, server_id, "error" if error else "connected", tools, error
    )
    return {
        "ok": not error,
        "error": error,
        "tools": tools,
        "server": await platform.mcp.get(orgId, server_id),
    }


@router.delete("/mcp")
async def delete_mcp(request: Request, orgId: str, id: str) -> dict[str, Any]:
    platform = _platform(request)
    _require_org_admin(request, orgId)
    await _require_tenant(platform, orgId)
    server = await platform.mcp.get(orgId, id)
    if server is None:
        return {"deleted": False}
    if server["builtin"]:
        raise HTTPException(400, "内置 MCP 服务由平台维护，不能删除")
    return {"deleted": await platform.mcp.delete(orgId, id)}


# ---------------------------------------------------------------------------
# 工作区检查器
# ---------------------------------------------------------------------------
@router.get("/workspace/tree")
async def workspace_tree(
    request: Request,
    orgId: str,
    userId: str,
    maxDepth: int = Query(2, ge=1, le=4),
    limit: int = Query(200, ge=1, le=500),
) -> dict[str, Any]:
    _assert_self_or_admin(request, userId)
    ctx = _ctx(request, org_id=orgId, user_id=userId, session_id="inspector")
    root = ctx.workspace
    entries: list[dict[str, Any]] = []
    if root.exists():
        for path in sorted(root.rglob("*")):
            rel = path.relative_to(root)
            if any(part.startswith(".") for part in rel.parts):
                continue
            if len(rel.parts) > maxDepth:
                continue
            if len(entries) >= limit:
                break
            stat = path.stat()
            entries.append(
                {
                    "path": str(rel),
                    "type": "dir" if path.is_dir() else "file",
                    "size": 0 if path.is_dir() else stat.st_size,
                    "modifiedAt": int(stat.st_mtime),
                }
            )
    return {"root": str(root), "entries": entries}


@router.get("/workspace/file")
async def workspace_file(request: Request, orgId: str, userId: str, path: str) -> JSONResponse:
    _assert_self_or_admin(request, userId)
    ctx = _ctx(request, org_id=orgId, user_id=userId, session_id="inspector")
    target = (ctx.workspace / path).resolve()
    if not target.is_relative_to(ctx.workspace.resolve()) or not target.is_file():
        raise HTTPException(400, "path escapes tenant workspace or is not a file")
    if target.stat().st_size > 256_000:
        raise HTTPException(413, "file too large to preview")
    return JSONResponse(
        {
            "path": path,
            "content": target.read_text(encoding="utf-8", errors="replace"),
            "size": target.stat().st_size,
        }
    )


@router.post("/workspace/snapshot")
async def workspace_snapshot(request: Request, orgId: str, userId: str) -> dict[str, Any]:
    """把租户工作区打成 tar 包，作为改动前的一次轻量快照。"""
    import asyncio

    _assert_self_or_admin(request, userId)
    ctx = _ctx(request, org_id=orgId, user_id=userId, session_id="inspector")
    from app.config import settings as app_settings

    snapshot_dir = app_settings.snapshot_root / orgId
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    target = snapshot_dir / f"{userId}-{uuid4().hex[:8]}.tar.gz"
    if not ctx.workspace.exists():
        return {"created": False, "reason": "workspace is empty"}
    await asyncio.to_thread(
        shutil.make_archive, str(target.with_suffix("").with_suffix("")), "gztar", str(ctx.workspace)
    )
    return {"created": True, "snapshot": str(target)}