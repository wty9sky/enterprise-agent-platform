"""鉴权服务：注册、登录、令牌、邀请与账号管理。

所有口令只保存 scrypt 摘要，令牌只保存 sha256 摘要；登录失败按“邮箱+来源”
计数并锁定，避免撞库。服务层不感知 HTTP，路由层只负责收参数、写 Cookie。
"""

from __future__ import annotations

import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from app.auth.models import PLATFORM_ORG_ID, Account, Principal, Role
from app.auth.security import (
    hash_password,
    new_token,
    password_problem,
    token_digest,
    verify_password,
)
from app.config import settings
from app.store.repository import (
    AccountRepository,
    AuditRepository,
    InviteRepository,
    OrgSettingsRepository,
    RuleRepository,
    SkillRepository,
    TenantRepository,
    TokenRepository,
)

_SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AuthError(Exception):
    """鉴权失败的统一异常；状态码由路由层映射。"""

    def __init__(self, message: str, status: int = 401, code: str = "auth_failed") -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _to_account(row: dict[str, Any]) -> Account:
    return Account(
        org_id=row["org_id"],
        user_id=row["user_id"],
        name=row["name"],
        role=Role.parse(row.get("role")),
        email=row.get("email") or "",
        status=row.get("status") or "active",
        must_change_password=bool(row.get("must_change_password")),
        last_login_at=row.get("last_login_at"),
        created_at=row.get("created_at") or "",
    )


class LoginGuard:
    """进程内失败计数；多副本部署时应换 Redis，但语义一致。"""

    def __init__(self) -> None:
        self._failures: dict[str, list[float]] = {}

    def _key(self, email: str, source: str) -> str:
        return f"{email.lower()}|{source}"

    def check(self, email: str, source: str) -> None:
        key = self._key(email, source)
        window_start = time.time() - settings.login_lockout_seconds
        recent = [stamp for stamp in self._failures.get(key, []) if stamp >= window_start]
        self._failures[key] = recent
        if len(recent) >= settings.login_max_failures:
            raise AuthError(
                f"登录失败次数过多，请 {settings.login_lockout_seconds // 60} 分钟后再试",
                status=429,
                code="too_many_attempts",
            )

    def fail(self, email: str, source: str) -> None:
        self._failures.setdefault(self._key(email, source), []).append(time.time())

    def reset(self, email: str, source: str) -> None:
        self._failures.pop(self._key(email, source), None)


class AuthService:
    """账号与令牌的领域服务。"""

    def __init__(
        self,
        *,
        accounts: AccountRepository,
        tokens: TokenRepository,
        invites: InviteRepository,
        tenants: TenantRepository,
        rules: RuleRepository,
        skills: SkillRepository,
        org_settings: OrgSettingsRepository,
        audit: AuditRepository,
    ) -> None:
        self.accounts = accounts
        self.tokens = tokens
        self.invites = invites
        self.tenants = tenants
        self.rules = rules
        self.skills = skills
        self.org_settings = org_settings
        self.audit = audit
        self.guard = LoginGuard()

    # ---- 注册与登录 ----------------------------------------------------
    async def register_org(
        self,
        *,
        org_name: str,
        slug: str,
        email: str,
        password: str,
        display_name: str,
        source: str,
    ) -> tuple[Account, str]:
        """自助注册：建组织 + 首个租户管理员，并直接登录。"""
        slug = (slug or "").strip().lower()
        if not _SLUG_RE.match(slug):
            raise AuthError("组织标识只能用小写字母、数字和连字符，2-32 位", 400, "bad_slug")
        if await self.tenants.get_org(slug):
            raise AuthError("该组织标识已被占用", 409, "slug_taken")
        problem = password_problem(password)
        if problem:
            raise AuthError(problem, 400, "weak_password")

        org_id = slug
        await self.tenants.create_org(org_id, org_name.strip()[:80] or slug, slug, created_by=email)
        await self.rules.seed_defaults(org_id)
        await self.org_settings.get(org_id)
        account_row = await self._create_account(
            org_id=org_id,
            user_id=self._user_id_from_email(email),
            name=display_name.strip() or email.split("@")[0],
            role=Role.ORG_ADMIN,
            email=email,
            password=password,
            must_change=False,
        )
        await self._audit(org_id, account_row["user_id"], "auth.register_org", org_id)
        token = await self._issue_token(account_row, source)
        return _to_account(account_row), token

    async def join_org(
        self,
        *,
        code: str,
        email: str,
        password: str,
        display_name: str,
        source: str,
    ) -> tuple[Account, str]:
        """凭邀请码加入既有组织。"""
        invite = await self.invites.get(code.strip())
        if invite is None:
            raise AuthError("邀请码无效", 400, "bad_invite")
        if invite.get("used_at"):
            raise AuthError("邀请码已被使用", 409, "invite_used")
        if datetime.fromisoformat(invite["expires_at"]) <= datetime.now(timezone.utc):
            raise AuthError("邀请码已过期", 410, "invite_expired")
        problem = password_problem(password)
        if problem:
            raise AuthError(problem, 400, "weak_password")

        org_id = invite["org_id"]
        account_row = await self._create_account(
            org_id=org_id,
            user_id=self._user_id_from_email(email),
            name=display_name.strip() or email.split("@")[0],
            role=Role.parse(invite["role"]),
            email=email,
            password=password,
            must_change=False,
        )
        await self.invites.consume(code.strip(), f"{org_id}/{account_row['user_id']}")
        await self._audit(org_id, account_row["user_id"], "auth.join_org", org_id)
        token = await self._issue_token(account_row, source)
        return _to_account(account_row), token

    async def login(self, *, email: str, password: str, source: str) -> tuple[Account, str]:
        email = (email or "").strip().lower()
        if not _EMAIL_RE.match(email):
            raise AuthError("邮箱格式不正确", 400, "bad_email")
        self.guard.check(email, source)
        row = await self.accounts.by_email(email)
        if row is None or not row.get("password_hash") or not verify_password(password, row["password_hash"]):
            self.guard.fail(email, source)
            raise AuthError("邮箱或口令不正确", 401, "bad_credentials")
        account = _to_account(row)
        if not account.is_active:
            raise AuthError("账号已被禁用，请联系管理员", 403, "account_disabled")
        org = await self.tenants.get_org(account.org_id)
        if org is None or org.get("status") != "active":
            raise AuthError("所属组织已被停用", 403, "org_disabled")
        self.guard.reset(email, source)
        await self.accounts.touch_login(account.org_id, account.user_id)
        token = await self._issue_token(row, source)
        await self._audit(account.org_id, account.user_id, "auth.login", "")
        return account, token

    async def logout(self, principal: Principal) -> None:
        await self.tokens.revoke(principal.token_id)
        await self._audit(principal.org_id, principal.user_id, "auth.logout", "")

    async def authenticate(self, token: str) -> Principal:
        """校验令牌并返回请求主体；过期、吊销、停用一律拒绝。"""
        if not token:
            raise AuthError("未登录", 401, "unauthenticated")
        row = await self.tokens.by_hash(token_digest(token))
        if row is None or row.get("revoked"):
            raise AuthError("登录已失效，请重新登录", 401, "token_invalid")
        if datetime.fromisoformat(row["expires_at"]) <= datetime.now(timezone.utc):
            raise AuthError("登录已过期，请重新登录", 401, "token_expired")
        account_row = await self.accounts.get(row["org_id"], row["user_id"])
        if account_row is None:
            raise AuthError("账号不存在", 401, "account_missing")
        account = _to_account(account_row)
        if not account.is_active:
            raise AuthError("账号已被禁用", 403, "account_disabled")
        return Principal(
            account=account,
            token_id=row["id"],
            expires_at=row["expires_at"],
        )

    async def change_password(
        self, principal: Principal, old_password: str, new_password: str
    ) -> None:
        row = await self.accounts.get(principal.org_id, principal.user_id)
        if row is None or not row.get("password_hash"):
            raise AuthError("账号不存在", 404, "account_missing")
        if not verify_password(old_password, row["password_hash"]):
            raise AuthError("原口令不正确", 400, "bad_old_password")
        problem = password_problem(new_password)
        if problem:
            raise AuthError(problem, 400, "weak_password")
        if old_password == new_password:
            raise AuthError("新口令不能与原口令相同", 400, "same_password")
        await self.accounts.set_password(
            principal.org_id, principal.user_id, hash_password(new_password)
        )
        # 改密后吊销其它会话，只保留当前令牌，避免把自己踢下线
        await self.tokens.revoke_user_except(
            principal.org_id, principal.user_id, principal.token_id
        )
        await self._audit(principal.org_id, principal.user_id, "auth.change_password", "")

    # ---- 管理操作 ------------------------------------------------------
    async def create_user(
        self,
        *,
        actor: Principal,
        org_id: str,
        email: str,
        name: str,
        role: Role,
        password: str | None = None,
    ) -> dict[str, Any]:
        if not actor.can_manage_org(org_id):
            raise AuthError("没有管理该组织的权限", 403, "forbidden")
        if role is Role.PLATFORM_ADMIN and not actor.is_platform_admin:
            raise AuthError("只有平台管理员可以授予平台管理员角色", 403, "forbidden")
        if await self.accounts.by_email(email):
            raise AuthError("邮箱已存在", 409, "email_taken")
        temp_password = password or secrets.token_urlsafe(9) + "aA1"
        row = await self._create_account(
            org_id=org_id,
            user_id=self._user_id_from_email(email),
            name=name.strip() or email.split("@")[0],
            role=role,
            email=email,
            password=temp_password,
            must_change=True,
        )
        await self._audit(org_id, actor.user_id, "admin.create_user", email)
        return {"account": _to_account(row).public(), "initialPassword": temp_password}

    async def set_role(self, *, actor: Principal, org_id: str, user_id: str, role: Role) -> None:
        if not actor.can_manage_org(org_id):
            raise AuthError("没有管理该组织的权限", 403, "forbidden")
        if role is Role.PLATFORM_ADMIN and not actor.is_platform_admin:
            raise AuthError("只有平台管理员可以授予平台管理员角色", 403, "forbidden")
        if org_id == PLATFORM_ORG_ID and not actor.is_platform_admin:
            raise AuthError("没有权限修改平台账号", 403, "forbidden")
        await self.accounts.set_role(org_id, user_id, role.value)
        await self.tokens.revoke_user(org_id, user_id)
        await self._audit(org_id, actor.user_id, "admin.set_role", f"{user_id}->{role.value}")

    async def set_status(self, *, actor: Principal, org_id: str, user_id: str, status: str) -> None:
        if not actor.can_manage_org(org_id):
            raise AuthError("没有管理该组织的权限", 403, "forbidden")
        if status not in ("active", "disabled"):
            raise AuthError("状态只能是 active 或 disabled", 400, "bad_status")
        if user_id == actor.user_id:
            raise AuthError("不能禁用自己的账号", 400, "self_disable")
        await self.accounts.set_status(org_id, user_id, status)
        if status == "disabled":
            await self.tokens.revoke_user(org_id, user_id)
        await self._audit(org_id, actor.user_id, "admin.set_status", f"{user_id}->{status}")

    async def create_invite(
        self, *, actor: Principal, org_id: str, role: Role, ttl_hours: int = 72
    ) -> dict[str, Any]:
        if not actor.can_manage_org(org_id):
            raise AuthError("没有管理该组织的权限", 403, "forbidden")
        if role is Role.PLATFORM_ADMIN and not actor.is_platform_admin:
            raise AuthError("邀请不能授予平台管理员角色", 403, "forbidden")
        code = secrets.token_urlsafe(12)
        expires = (datetime.now(timezone.utc) + timedelta(hours=max(1, min(ttl_hours, 720)))).isoformat(
            timespec="seconds"
        )
        await self.invites.create(code, org_id, role.value, actor.user_id, expires)
        await self._audit(org_id, actor.user_id, "admin.create_invite", role.value)
        return {"code": code, "orgId": org_id, "role": role.value, "expiresAt": expires}

    async def list_invites(self, actor: Principal, org_id: str) -> list[dict[str, Any]]:
        if not actor.can_manage_org(org_id):
            raise AuthError("没有管理该组织的权限", 403, "forbidden")
        rows = await self.invites.list_by_org(org_id)
        return [
            {
                "code": row["code"],
                "orgId": row["org_id"],
                "role": row["role"],
                "createdBy": row["created_by"],
                "createdAt": row["created_at"],
                "expiresAt": row["expires_at"],
                "usedAt": row.get("used_at"),
                "usedBy": row.get("used_by"),
            }
            for row in rows
        ]

    async def bootstrap_platform_admin(self) -> dict[str, Any] | None:
        """首次启动创建平台管理员，口令写入 data/bootstrap-credentials.txt。"""
        existing = await self.accounts.by_email(settings.bootstrap_admin_email)
        if existing is not None:
            return None
        org = await self.tenants.get_org(PLATFORM_ORG_ID)
        if org is None:
            await self.tenants.create_org(
                PLATFORM_ORG_ID, "平台管理", PLATFORM_ORG_ID, created_by="system", mode="EXPLORE"
            )
        password = settings.bootstrap_admin_password or secrets.token_urlsafe(12) + "aA1"
        row = await self._create_account(
            org_id=PLATFORM_ORG_ID,
            user_id="admin",
            name="平台管理员",
            role=Role.PLATFORM_ADMIN,
            email=settings.bootstrap_admin_email,
            password=password,
            must_change=True,
        )
        await self._audit(PLATFORM_ORG_ID, "admin", "auth.bootstrap_admin", settings.bootstrap_admin_email)
        return {"email": row["email"], "password": password}

    # ---- 内部工具 ------------------------------------------------------
    async def _create_account(
        self,
        *,
        org_id: str,
        user_id: str,
        name: str,
        role: Role,
        email: str,
        password: str,
        must_change: bool,
    ) -> dict[str, Any]:
        return await self.accounts.create(
            org_id=org_id,
            user_id=user_id,
            name=name,
            role=role.value,
            email=email,
            password_hash=hash_password(password),
            must_change_password=must_change,
        )

    async def _issue_token(self, account_row: dict[str, Any], source: str) -> str:
        token = new_token()
        expires = (
            datetime.now(timezone.utc) + timedelta(seconds=settings.auth_token_ttl_seconds)
        ).isoformat(timespec="seconds")
        await self.tokens.create(
            token_id=uuid4().hex[:20],
            org_id=account_row["org_id"],
            user_id=account_row["user_id"],
            token_hash=token_digest(token),
            expires_at=expires,
            user_agent=source,
        )
        return token

    async def _audit(self, org_id: str, user_id: str, event: str, detail: str) -> None:
        try:
            await self.audit.add(
                org_id=org_id,
                user_id=user_id,
                session_id="-",
                agent_id="auth",
                event=event,
                action="auth",
                target=detail[:200],
                decision="allow",
                stage="auth",
                ok=True,
                detail=detail[:500],
            )
        except Exception:
            # 审计失败不应阻断登录；真正的告警交给上层日志
            pass

    @staticmethod
    def _user_id_from_email(email: str) -> str:
        local = re.sub(r"[^a-z0-9]+", "-", email.split("@")[0].lower()).strip("-") or "user"
        return f"{local[:24]}-{uuid4().hex[:4]}"