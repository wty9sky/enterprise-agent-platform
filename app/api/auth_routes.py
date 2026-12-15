"""鉴权与账号管理接口。

公开接口（无 Cookie 也可访问）：会话探测、登录、注册组织、凭邀请码加入。
受保护接口：登出、当前账号、改密、账号/邀请管理（需管理员）。

所有写操作都要求 `X-CSRF-Token`，前端从 `GET /api/auth/session` 返回的
`csrfToken`（或同名 Cookie）取值回填。
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.auth.deps import (
    clear_session_cookies,
    get_principal,
    optional_principal,
    set_session_cookies,
)
from app.auth.models import Principal, Role
from app.auth.service import AuthError, AuthService
from app.config import settings

public_router = APIRouter()
router = APIRouter()


def _auth(request: Request) -> AuthService:
    return request.app.state.auth


async def _ensure_csrf_cookie(request: Request, response: Response) -> str:
    """确保 CSRF Cookie 存在并返回其值，供前端写操作回填。"""
    import secrets

    existing = request.cookies.get(settings.csrf_cookie_name, "")
    if existing:
        return existing
    value = secrets.token_urlsafe(24)
    response.set_cookie(
        settings.csrf_cookie_name,
        value,
        max_age=settings.auth_token_ttl_seconds,
        httponly=False,
        samesite="lax",
        secure=settings.auth_cookie_secure,
        path="/",
    )
    return value


class LoginBody(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=1, max_length=200)


class RegisterBody(BaseModel):
    orgName: str = Field(min_length=2, max_length=80)
    slug: str = Field(pattern=r"^[a-z][a-z0-9-]{1,31}$")
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=10, max_length=200)
    displayName: str = Field(default="", max_length=80)


class JoinBody(BaseModel):
    code: str = Field(min_length=4, max_length=120)
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=10, max_length=200)
    displayName: str = Field(default="", max_length=80)


class PasswordBody(BaseModel):
    oldPassword: str = Field(min_length=1, max_length=200)
    newPassword: str = Field(min_length=10, max_length=200)


class CreateAccountBody(BaseModel):
    orgId: str | None = None
    email: str = Field(min_length=3, max_length=200)
    name: str = Field(default="", max_length=80)
    role: Literal["org_admin", "member", "platform_admin"] = "member"
    password: str | None = Field(default=None, max_length=200)


class UpdateAccountBody(BaseModel):
    role: Literal["org_admin", "member", "platform_admin"] | None = None
    status: Literal["active", "disabled"] | None = None


class InviteBody(BaseModel):
    orgId: str | None = None
    role: Literal["org_admin", "member"] = "member"
    ttlHours: int = Field(default=72, ge=1, le=720)


@public_router.get("/auth/session")
async def session_state(
    request: Request,
    response: Response,
    principal: Principal | None = Depends(optional_principal),
) -> dict[str, Any]:
    """前端启动时调用：返回登录状态与 CSRF 令牌。"""
    csrf = await _ensure_csrf_cookie(request, response)
    if principal is None:
        return {"authenticated": False, "csrfToken": csrf, "authEnabled": settings.auth_enabled}
    return {
        "authenticated": True,
        "csrfToken": csrf,
        "authEnabled": settings.auth_enabled,
        "account": principal.public(),
    }


@public_router.post("/auth/login")
async def login(request: Request, response: Response, body: LoginBody) -> dict[str, Any]:
    auth = _auth(request)
    source = request.client.host if request.client else "unknown"
    try:
        account, token = await auth.login(email=body.email, password=body.password, source=source)
    except AuthError as exc:
        raise HTTPException(exc.status, exc.message) from exc
    csrf = set_session_cookies(response, token)
    return {"authenticated": True, "csrfToken": csrf, "account": _principal_public(account, token)}


@public_router.post("/auth/register")
async def register(request: Request, response: Response, body: RegisterBody) -> dict[str, Any]:
    auth = _auth(request)
    source = request.client.host if request.client else "unknown"
    try:
        account, token = await auth.register_org(
            org_name=body.orgName,
            slug=body.slug,
            email=body.email,
            password=body.password,
            display_name=body.displayName,
            source=source,
        )
    except AuthError as exc:
        raise HTTPException(exc.status, exc.message) from exc
    csrf = set_session_cookies(response, token)
    return {"authenticated": True, "csrfToken": csrf, "account": _principal_public(account, token)}


@public_router.post("/auth/join")
async def join(request: Request, response: Response, body: JoinBody) -> dict[str, Any]:
    auth = _auth(request)
    source = request.client.host if request.client else "unknown"
    try:
        account, token = await auth.join_org(
            code=body.code,
            email=body.email,
            password=body.password,
            display_name=body.displayName,
            source=source,
        )
    except AuthError as exc:
        raise HTTPException(exc.status, exc.message) from exc
    csrf = set_session_cookies(response, token)
    return {"authenticated": True, "csrfToken": csrf, "account": _principal_public(account, token)}


@router.post("/auth/logout")
async def logout(
    request: Request,
    response: Response,
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    await _auth(request).logout(principal)
    clear_session_cookies(response)
    return {"ok": True}


@router.get("/auth/me")
async def me(principal: Principal = Depends(get_principal)) -> dict[str, Any]:
    return principal.public()


@router.post("/auth/password")
async def change_password(
    request: Request,
    body: PasswordBody,
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    try:
        await _auth(request).change_password(principal, body.oldPassword, body.newPassword)
    except AuthError as exc:
        raise HTTPException(exc.status, exc.message) from exc
    return {"ok": True, "note": "其它会话已失效，当前会话保持登录"}


@router.get("/auth/accounts")
async def list_accounts(
    request: Request,
    orgId: str | None = None,
    principal: Principal = Depends(get_principal),
) -> list[dict[str, Any]]:
    platform = request.app.state.platform
    if principal.is_platform_admin:
        if not orgId:
            rows = await platform.accounts.list_all()
            return [_account_public(row) for row in rows]
    elif not principal.can_manage_org(principal.org_id):
        raise HTTPException(403, "需要管理员权限")
    target = orgId or principal.org_id
    if not principal.can_manage_org(target):
        raise HTTPException(403, "没有管理该组织的权限")
    rows = await platform.accounts.list_by_org(target)
    return [_account_public(row) for row in rows]


@router.post("/auth/accounts")
async def create_account(
    request: Request,
    body: CreateAccountBody,
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    target = body.orgId or principal.org_id
    try:
        result = await _auth(request).create_user(
            actor=principal,
            org_id=target,
            email=body.email,
            name=body.name,
            role=Role.parse(body.role),
            password=body.password,
        )
    except AuthError as exc:
        raise HTTPException(exc.status, exc.message) from exc
    return result


@router.patch("/auth/accounts/{user_id}")
async def update_account(
    request: Request,
    user_id: str,
    body: UpdateAccountBody,
    orgId: str | None = None,
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    target = orgId or principal.org_id
    auth = _auth(request)
    try:
        if body.role is not None:
            await auth.set_role(actor=principal, org_id=target, user_id=user_id, role=Role.parse(body.role))
        if body.status is not None:
            await auth.set_status(actor=principal, org_id=target, user_id=user_id, status=body.status)
    except AuthError as exc:
        raise HTTPException(exc.status, exc.message) from exc
    platform = request.app.state.platform
    row = await platform.accounts.get(target, user_id)
    if row is None:
        raise HTTPException(404, "账号不存在")
    return _account_public(row)


@router.get("/auth/invites")
async def list_invites(
    request: Request,
    orgId: str | None = None,
    principal: Principal = Depends(get_principal),
) -> list[dict[str, Any]]:
    try:
        return await _auth(request).list_invites(principal, orgId or principal.org_id)
    except AuthError as exc:
        raise HTTPException(exc.status, exc.message) from exc


@router.post("/auth/invites")
async def create_invite(
    request: Request,
    body: InviteBody,
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    try:
        return await _auth(request).create_invite(
            actor=principal,
            org_id=body.orgId or principal.org_id,
            role=Role.parse(body.role),
            ttl_hours=body.ttlHours,
        )
    except AuthError as exc:
        raise HTTPException(exc.status, exc.message) from exc


def _account_public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "orgId": row["org_id"],
        "userId": row["user_id"],
        "name": row["name"],
        "role": row["role"],
        "email": row.get("email") or "",
        "status": row.get("status") or "active",
        "mustChangePassword": bool(row.get("must_change_password")),
        "lastLoginAt": row.get("last_login_at"),
        "createdAt": row.get("created_at"),
    }


def _principal_public(account: Any, token: str) -> dict[str, Any]:
    return {
        **account.public(),
        "tokenId": "-",
        "expiresAt": "",
        "isPlatformAdmin": account.is_platform_admin,
    }