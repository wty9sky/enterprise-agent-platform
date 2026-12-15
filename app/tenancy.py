"""租户上下文：驱动所有隔离边界的唯一键。

一个不可变对象从 HTTP 入口一路传到沙箱、状态存储和每一次 tool call。
workspace 路径 / KV 命名空间 / snapshot 槽位都由它派生，所谓「多租户隔离」
是地址方案自身的属性，而不是散落各处的检查。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.config import settings

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


class TenantError(ValueError):
    """调用方给出了无法安全寻址的 id 时抛出。"""


def _validate_id(kind: str, value: str) -> str:
    if not isinstance(value, str) or not _ID_RE.match(value) or ".." in value.split("."):
        raise TenantError(f"invalid {kind}: {value!r} (expected [A-Za-z0-9_.-]{{1,64}})")
    if ".." in value:
        raise TenantError(f"invalid {kind}: {value!r} must not contain '..'")
    return value


@dataclass(frozen=True, slots=True)
class TenantContext:
    org_id: str
    user_id: str
    session_id: str
    agent_id: str = "default"
    role: str = "member"
    data_scope: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "org_id", _validate_id("org_id", self.org_id))
        object.__setattr__(self, "user_id", _validate_id("user_id", self.user_id))
        object.__setattr__(self, "session_id", _validate_id("session_id", self.session_id))
        object.__setattr__(self, "agent_id", _validate_id("agent_id", self.agent_id))
        object.__setattr__(self, "role", _validate_id("role", self.role or "member"))

    # ---- 地址派生 ------------------------------------------------------
    @property
    def workspace(self) -> Path:
        """租户工作区：该 org/user 下所有会话共用。"""
        return settings.workspace_root / self.org_id / self.user_id

    @property
    def agent_workspace(self) -> Path:
        """单 Agent 的私有区（from_workspace/skills、MEMORY.md、plans）。"""
        return self.workspace / "agents" / self.agent_id

    @property
    def session_dir(self) -> Path:
        return self.workspace / "sessions" / self.session_id

    @property
    def skills_dir(self) -> Path:
        return self.agent_workspace / "skills"

    @property
    def plans_dir(self) -> Path:
        return self.agent_workspace / "plans"

    @property
    def llm_workspace(self) -> Path:
        """沙箱挂载为 /workspace、工具被限定访问的目录。"""
        return self.session_dir

    @property
    def kv_namespace(self) -> str:
        return f"agent:{self.org_id}:{self.user_id}:{self.agent_id}:{self.session_id}"

    @property
    def snapshot_slot(self) -> str:
        return f"{self.org_id}/{self.user_id}/{self.session_id}"

    @property
    def skill_key_prefix(self) -> str:
        return f"{self.org_id}/{self.agent_id}"

    @property
    def effective_data_scope(self) -> dict[str, Any]:
        scope: dict[str, Any] = {"org_id": self.org_id, "user_id": self.user_id}
        scope.update(self.data_scope or {})
        return scope

    @property
    def audit_actor(self) -> str:
        return f"{self.org_id}/{self.user_id}/{self.role}"

    def ensure_dirs(self) -> None:
        for path in (self.workspace, self.agent_workspace, self.session_dir, self.skills_dir, self.plans_dir):
            path.mkdir(parents=True, exist_ok=True)

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "orgId": self.org_id,
            "userId": self.user_id,
            "sessionId": self.session_id,
            "agentId": self.agent_id,
            "role": self.role,
            "workspace": str(self.workspace),
            "dataScope": dict(self.effective_data_scope),
        }

    @classmethod
    def from_mapping(
        cls,
        payload: Mapping[str, Any],
        *,
        default_agent: str = "default",
        data_scope: Mapping[str, Any] | None = None,
    ) -> "TenantContext":
        return cls(
            org_id=str(payload.get("orgId") or payload.get("org_id") or ""),
            user_id=str(payload.get("userId") or payload.get("user_id") or ""),
            session_id=str(payload.get("sessionId") or payload.get("session_id") or ""),
            agent_id=str(payload.get("agentId") or payload.get("agent_id") or default_agent),
            role=str(payload.get("role") or "member"),
            data_scope=data_scope or payload.get("dataScope") or {},
        )