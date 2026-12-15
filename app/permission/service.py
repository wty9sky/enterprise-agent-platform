"""平台规则表与 AgentScope 权限引擎之间的适配层。

AgentScope 已经实现了平台对外承诺的判定顺序：deny 规则 → ask 规则 → 工具
安全检查 → allow 规则 → 按模式兜底。平台这边只存规则和模式，并构造引擎
消费的 ``PermissionContext``，不重复实现这套引擎。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agentscope.permission import (
    AdditionalWorkingDirectory,
    PermissionBehavior,
    PermissionContext,
    PermissionMode,
    PermissionRule,
)

from app.store.repository import RuleRecord

PLATFORM_MODES: tuple[dict[str, str], ...] = (
    {"id": "EXPLORE", "label": "只读探索", "description": "读操作放行，所有写操作与危险命令直接拒绝。"},
    {"id": "ASK", "label": "逐次确认", "description": "未命中 allow 规则的操作一律挂起，等人工审批。"},
    {"id": "DONT_ASK", "label": "无人值守", "description": "工作区内编辑自动放行，其余未授权操作直接拒绝。"},
    {"id": "ACCEPT_EDITS", "label": "工作区内放行", "description": "工作区内的文件编辑自动放行，越界仍拦。"},
)

_MODE_MAP = {
    "EXPLORE": PermissionMode.EXPLORE,
    "ASK": PermissionMode.DEFAULT,
    "DEFAULT": PermissionMode.DEFAULT,
    "DONT_ASK": PermissionMode.DONT_ASK,
    "ACCEPT_EDITS": PermissionMode.ACCEPT_EDITS,
    "BYPASS": PermissionMode.BYPASS,
}

_BEHAVIOR_MAP = {
    "allow": PermissionBehavior.ALLOW,
    "deny": PermissionBehavior.DENY,
    "ask": PermissionBehavior.ASK,
}


def to_agentscope_mode(mode_name: str) -> PermissionMode:
    if mode_name not in _MODE_MAP:
        raise ValueError(f"unsupported permission mode: {mode_name}")
    return _MODE_MAP[mode_name]


def to_permission_context(
    mode_name: str,
    rules: list[RuleRecord],
    workspace: Path,
) -> PermissionContext:
    context = PermissionContext(
        mode=to_agentscope_mode(mode_name),
        working_directories={
            str(workspace): AdditionalWorkingDirectory(path=str(workspace), source="tenant"),
        },
    )
    for rule in rules:
        behavior = _BEHAVIOR_MAP.get(rule.behavior.lower())
        if behavior is None:
            continue
        permission_rule = PermissionRule(
            tool_name=rule.tool_name,
            rule_content=rule.rule_content,
            behavior=behavior,
            source=rule.source,
        )
        target = {
            PermissionBehavior.ALLOW: context.allow_rules,
            PermissionBehavior.DENY: context.deny_rules,
            PermissionBehavior.ASK: context.ask_rules,
        }[behavior]
        target.setdefault(rule.tool_name, []).append(permission_rule)
    return context


@dataclass(slots=True)
class PermissionService:
    """读取租户的模式与规则，并把判定理由解释给前端。"""

    tenants: Any
    rules: Any

    async def context_for(self, org_id: str, workspace: Path) -> PermissionContext:
        mode = await self.tenants.get_mode(org_id)
        rows = await self.rules.list(org_id)
        return to_permission_context(mode, rows, workspace)

    async def overview(self, org_id: str) -> dict[str, Any]:
        mode = await self.tenants.get_mode(org_id)
        rows = await self.rules.list(org_id)
        return {
            "orgId": org_id,
            "mode": mode,
            "modes": list(PLATFORM_MODES),
            "rules": [r.public() for r in rows],
        }

    async def add_rule(
        self,
        org_id: str,
        tool_name: str,
        rule_content: str | None,
        behavior: str,
        note: str = "",
        created_by: str = "",
        source: str = "user",
    ) -> dict[str, Any]:
        record = await self.rules.add(
            org_id=org_id,
            tool_name=tool_name,
            rule_content=rule_content or None,
            behavior=behavior,
            source=source,
            note=note,
            created_by=created_by,
        )
        return record.public()