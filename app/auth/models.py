"""鉴权领域模型：账号、角色、令牌、邀请与登录主体。

这里只放数据结构与角色判断，不碰数据库和 HTTP，方便被服务层、路由层和
测试同时引用。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from app.config import settings


class Role(StrEnum):
    """平台内的三种角色，权限从高到低。"""

    PLATFORM_ADMIN = "platform_admin"
    """平台管理员：管理所有租户、平台级配置（模型、全局 MCP）、查看全局审计。"""

    ORG_ADMIN = "org_admin"
    """租户管理员：管理本租户的用户、权限规则、技能、MCP 与模式。"""

    MEMBER = "member"
    """普通成员：只能对话与查看自己的会话。"""

    @classmethod
    def parse(cls, value: str | None) -> "Role":
        try:
            return cls(str(value or "member").lower())
        except ValueError:
            return cls.MEMBER


PLATFORM_ORG_ID = "platform"
"""平台管理员所属的虚拟组织，不参与业务数据隔离。"""


@dataclass(frozen=True, slots=True)
class Account:
    """一条账号记录（对应 plat_users 表）。"""

    org_id: str
    user_id: str
    name: str
    role: Role
    email: str
    status: str = "active"
    must_change_password: bool = False
    last_login_at: str | None = None
    created_at: str = ""

    @property
    def is_platform_admin(self) -> bool:
        return self.role is Role.PLATFORM_ADMIN

    @property
    def is_org_admin(self) -> bool:
        return self.role is Role.ORG_ADMIN

    @property
    def is_admin(self) -> bool:
        return self.role in (Role.PLATFORM_ADMIN, Role.ORG_ADMIN)

    @property
    def is_active(self) -> bool:
        return self.status == "active"

    def public(self) -> dict[str, Any]:
        return {
            "orgId": self.org_id,
            "userId": self.user_id,
            "name": self.name,
            "role": self.role.value,
            "email": self.email,
            "status": self.status,
            "mustChangePassword": self.must_change_password,
            "lastLoginAt": self.last_login_at,
            "createdAt": self.created_at,
        }


@dataclass(frozen=True, slots=True)
class Principal:
    """一次已认证的请求主体，携带令牌 id 便于登出与审计。"""

    account: Account
    token_id: str
    expires_at: str
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def org_id(self) -> str:
        return self.account.org_id

    @property
    def user_id(self) -> str:
        return self.account.user_id

    @property
    def role(self) -> Role:
        return self.account.role

    @property
    def is_platform_admin(self) -> bool:
        return self.account.is_platform_admin

    def can_access_org(self, org_id: str) -> bool:
        """平台管理员可以跨租户；Demo 开关只放开预置行业租户。"""
        if self.is_platform_admin:
            return True
        if self._is_demo_industry(org_id):
            return True
        return org_id == self.account.org_id

    def can_manage_org(self, org_id: str) -> bool:
        if self.is_platform_admin:
            return True
        if self._is_demo_industry(org_id) and self.account.is_admin:
            return True
        return self.account.is_org_admin and org_id == self.account.org_id

    @staticmethod
    def _is_demo_industry(org_id: str) -> bool:
        return settings.demo_industry_switch and org_id in settings.demo_industry_org_id_set

    def public(self) -> dict[str, Any]:
        return {
            **self.account.public(),
            "tokenId": self.token_id,
            "expiresAt": self.expires_at,
            "isPlatformAdmin": self.is_platform_admin,
        }