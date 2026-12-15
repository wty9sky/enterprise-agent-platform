"""FastAPI 鉴权依赖：从 Cookie 取令牌、校验 CSRF、装配请求主体。

约定：
- 令牌放在 HttpOnly Cookie 里，JS 读不到，降低 XSS 风险；
- 另发一个可读的 CSRF Cookie，前端在写操作里回填到 `X-CSRF-Token` 头；
- 读取类请求（GET/HEAD）不校验 CSRF，写操作必须带。
"""

from __future__ import annotations

import hmac
import secrets

from fastapi import Depends, HTTPException, Request, Response

from app.auth.models import Account, Principal, Role
from app.auth.service import AuthError, AuthService
from app.config import settings

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def auth_service(request: Request) -> AuthService:
    service = getattr(request.app.state, "auth", None)
    if service is None:  # pragma: no cover - 生命周期里一定已装配
        raise HTTPException(503, "鉴权服务未就绪")
    return service


def _token_from(request: Request) -> str:
    token = request.cookies.get(settings.auth_cookie_name, "")
    if token:
        return token
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return ""


def _client_source(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def require_csrf(request: Request) -> None:
    """写操作做双提交校验：Cookie 与请求头必须一致。"""
    if request.method in SAFE_METHODS:
        return
    cookie = request.cookies.get(settings.csrf_cookie_name, "")
    header = request.headers.get("x-csrf-token", "")
    if not cookie or not header or not hmac.compare_digest(cookie, header):
        raise HTTPException(403, "CSRF 校验失败，请刷新页面后重试")


LOCAL_PRINCIPAL = Principal(
    account=Account(
        org_id="local",
        user_id="local",
        name="本地调试管理员",
        role=Role.PLATFORM_ADMIN,
        email="local@localhost",
        status="active",
        created_at="",
    ),
    token_id="local",
    expires_at="",
)


async def get_principal(
    request: Request,
    auth: AuthService = Depends(auth_service),
) -> Principal:
    """解析登录主体；失败抛 401/403，由全局异常处理转成统一 JSON。

    `AUTH_ENABLED=false` 时（仅本机调试）直接放行成本地管理员，启动日志会告警。
    """
    if not settings.auth_enabled:
        request.state.principal = LOCAL_PRINCIPAL
        return LOCAL_PRINCIPAL
    token = _token_from(request)
    try:
        principal = await auth.authenticate(token)
    except AuthError as exc:
        raise HTTPException(exc.status, exc.message) from exc
    require_csrf(request)
    request.state.principal = principal
    return principal


async def optional_principal(
    request: Request,
    auth: AuthService = Depends(auth_service),
) -> Principal | None:
    """未登录返回 None，用于首页判断是否展示登录页。"""
    token = _token_from(request)
    if not token:
        return None
    try:
        principal = await auth.authenticate(token)
    except AuthError:
        return None
    request.state.principal = principal
    return principal


def require_platform_admin(principal: Principal = Depends(get_principal)) -> Principal:
    if principal.role is not Role.PLATFORM_ADMIN:
        raise HTTPException(403, "需要平台管理员权限")
    return principal


def require_admin(principal: Principal = Depends(get_principal)) -> Principal:
    if not principal.account.is_admin:
        raise HTTPException(403, "需要管理员权限")
    return principal


def set_session_cookies(response: Response, token: str) -> str:
    """写入登录与 CSRF Cookie，返回 CSRF 值供前端读取。"""
    csrf = secrets.token_urlsafe(24)
    response.set_cookie(
        settings.auth_cookie_name,
        token,
        max_age=settings.auth_token_ttl_seconds,
        httponly=True,
        samesite="lax",
        secure=settings.auth_cookie_secure,
        path="/",
    )
    response.set_cookie(
        settings.csrf_cookie_name,
        csrf,
        max_age=settings.auth_token_ttl_seconds,
        httponly=False,
        samesite="lax",
        secure=settings.auth_cookie_secure,
        path="/",
    )
    return csrf


def clear_session_cookies(response: Response) -> None:
    response.delete_cookie(settings.auth_cookie_name, path="/")
    response.delete_cookie(settings.csrf_cookie_name, path="/")