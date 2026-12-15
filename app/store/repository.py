"""平台侧数据仓储。

Agent 循环和权限引擎归 AgentScope 管；这个模块负责引擎要读的那批持久化表：
租户、规则、技能、审计、审批、会话和 MCP 注册信息。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.config import settings
from app.store.db import Database

DEMO_TENANTS: tuple[dict[str, Any], ...] = (
    {
        "orgId": "acme",
        "name": "Acme 零售（SaaS 租户）",
        "slug": "acme",
        "users": [
            {
                "userId": "alice",
                "name": "Alice Chen",
                "role": "org_admin",
                "email": "alice@acme.local",
                "password": "Alice@123456",
            },
            {
                "userId": "bob",
                "name": "Bob Li",
                "role": "member",
                "email": "bob@acme.local",
                "password": "Bob@123456",
            },
        ],
        "mode": "EXPLORE",
    },
    {
        "orgId": "globex",
        "name": "Globex 制造（SaaS 租户）",
        "slug": "globex",
        "users": [
            {
                "userId": "carol",
                "name": "Carol Wu",
                "role": "org_admin",
                "email": "carol@globex.local",
                "password": "Carol@123456",
            },
        ],
        "mode": "ASK",
    },
    {
        "orgId": "internal",
        "name": "内部研发平台",
        "slug": "internal",
        "users": [
            {
                "userId": "dev",
                "name": "Dev Team",
                "role": "org_admin",
                "email": "dev@internal.local",
                "password": "Dev@123456",
            },
        ],
        "mode": "ACCEPT_EDITS",
    },
    {
        "orgId": "retail-ops",
        "name": "电商零售运营 Demo",
        "slug": "retail-ops",
        "users": [
            {
                "userId": "retail_admin",
                "name": "林岚",
                "role": "org_admin",
                "email": "retail.admin@demo.local",
                "password": "Retail@123456",
            },
            {
                "userId": "retail_ops",
                "name": "周航",
                "role": "member",
                "email": "retail.ops@demo.local",
                "password": "RetailOps@123456",
            },
        ],
        "mode": "ASK",
    },
    {
        "orgId": "finance-compliance",
        "name": "企业费用与财务合规 Demo",
        "slug": "finance-compliance",
        "users": [
            {
                "userId": "finance_admin",
                "name": "陈静",
                "role": "org_admin",
                "email": "finance.admin@demo.local",
                "password": "Finance@123456",
            },
            {
                "userId": "finance_analyst",
                "name": "赵明",
                "role": "member",
                "email": "finance.analyst@demo.local",
                "password": "FinanceOps@123456",
            },
        ],
        "mode": "ASK",
    },
    {
        "orgId": "hr-shared-service",
        "name": "招聘与 HR 共享服务 Demo",
        "slug": "hr-shared-service",
        "users": [
            {
                "userId": "hr_admin",
                "name": "许岚",
                "role": "org_admin",
                "email": "hr.admin@demo.local",
                "password": "Hr@123456",
            },
            {
                "userId": "hr_bp",
                "name": "李昂",
                "role": "member",
                "email": "hr.bp@demo.local",
                "password": "HrOps@123456",
            },
        ],
        "mode": "ASK",
    },
)

DEFAULT_RULES: tuple[dict[str, Any], ...] = (
    {
        "tool_name": "sql_query",
        "rule_content": None,
        "behavior": "allow",
        "note": "只读查询，租户条件由工具注入",
    },
    {
        "tool_name": "skill_save",
        "rule_content": None,
        "behavior": "allow",
        "note": "技能写入目录受控，不需要逐次审批",
    },
    {
        "tool_name": "Bash",
        "rule_content": "git push",
        "behavior": "ask",
        "note": "推送代码到远端需要人工确认",
    },
    {
        "tool_name": "Bash",
        "rule_content": "169.254.169.254",
        "behavior": "deny",
        "note": "云元数据地址禁止访问",
    },
    {
        "tool_name": "Write",
        "rule_content": "**/.ssh/**",
        "behavior": "deny",
        "note": "凭证目录禁止写入",
    },
    # 编排与计划工具由平台控制范围，本身不产生写副作用，默认放行；
    # 真正执行写操作的仍然是子 Agent / 后续轮次里的普通工具。
    *[
        {
            "tool_name": tool,
            "rule_content": None,
            "behavior": "allow",
            "note": "平台编排工具",
        }
        for tool in (
            "agent_list",
            "agent_spawn",
            "agent_send",
            "agent_status",
            "plan_read",
            "plan_write",
            "plan_finish",
        )
    ],
    *[
        {
            "tool_name": f"mcp__builtin_business__{tool}",
            "rule_content": None,
            "behavior": "allow",
            "note": "内置业务 MCP 的只读查询",
        }
        for tool in (
            "order_summary",
            "recent_orders",
            "order_detail",
            "customer_lookup",
            "expense_summary",
            "candidate_summary",
            "service_health",
        )
    ],
)

# 行业审批策略：在默认规则之上按租户追加，seed_defaults 按 (tool, rule, behavior) 幂等写入。
INDUSTRY_RULES: dict[str, tuple[dict[str, Any], ...]] = {
    "retail-ops": (
        {
            "tool_name": "Write",
            "rule_content": "**/retail/**/refund-*.md",
            "behavior": "ask",
            "note": "退款处理建议写入工作区时需运营确认",
        },
        {
            "tool_name": "Bash",
            "rule_content": "order.update",
            "behavior": "deny",
            "note": "禁止直接修改订单系统，统一走人工流程",
        },
    ),
    "finance-compliance": (
        {
            "tool_name": "Write",
            "rule_content": "**/finance/**",
            "behavior": "ask",
            "note": "财务报告落盘必须人工确认",
        },
        {
            "tool_name": "Bash",
            "rule_content": "expense.approve",
            "behavior": "deny",
            "note": "Agent 不得直接审批费用单",
        },
        {
            "tool_name": "mcp__builtin_business__expense_summary",
            "rule_content": None,
            "behavior": "allow",
            "note": "费用流水只读查询",
        },
    ),
    "hr-shared-service": (
        {
            "tool_name": "Write",
            "rule_content": "**/candidates/**",
            "behavior": "ask",
            "note": "候选人信息处理需要先确认脱敏口径",
        },
        {
            "tool_name": "Bash",
            "rule_content": "candidate.export",
            "behavior": "deny",
            "note": "禁止批量导出候选人隐私数据",
        },
        {
            "tool_name": "mcp__builtin_business__candidate_summary",
            "rule_content": None,
            "behavior": "allow",
            "note": "候选人进展只读查询",
        },
        *[
            {
                "tool_name": f"mcp__builtin_business__{tool}",
                "rule_content": None,
                "behavior": "allow",
                "note": "HR 共享服务只读查询",
            }
            for tool in (
                "hr_job_library",
                "hr_resume_library",
                "hr_resume_match",
                "hr_candidate_detail",
                "hr_interview_feedback",
                "hr_onboarding_tasks",
                "hr_employee_handbook",
                "hr_generate_jd",
                "hr_invite_draft",
                "hr_interview_schedule",
                "hr_background_check",
                "hr_talent_pool",
                "hr_document_library",
            )
        ],
        {
            "tool_name": "hr_send_invite",
            "rule_content": None,
            "behavior": "ask",
            "note": "发送面试邀约必须人工确认",
        },
        {
            "tool_name": "hr_send_offer",
            "rule_content": None,
            "behavior": "ask",
            "note": "发送 Offer 必须人工确认",
        },
        {
            "tool_name": "hr_reject_candidate",
            "rule_content": None,
            "behavior": "ask",
            "note": "拒绝候选人必须人工确认",
        },
    ),
}


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


@dataclass(frozen=True, slots=True)
class RuleRecord:
    id: str
    org_id: str
    tool_name: str
    rule_content: str | None
    behavior: str
    source: str
    note: str
    created_by: str
    created_at: str

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "orgId": self.org_id,
            "toolName": self.tool_name,
            "ruleContent": self.rule_content,
            "behavior": self.behavior,
            "source": self.source,
            "note": self.note,
            "createdBy": self.created_by,
            "createdAt": self.created_at,
        }


class TenantRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def ensure_demo(self) -> None:
        """写入演示组织与账号；已存在时只补齐缺失的邮箱/口令，不覆盖改动。"""
        from app.auth.security import hash_password

        for tenant in DEMO_TENANTS:
            await self.db.execute(
                "INSERT INTO plat_tenants (org_id, name, slug, status, plan, created_by, created_at) "
                "VALUES (?, ?, ?, 'active', 'standard', 'seed', ?) "
                "ON CONFLICT (org_id) DO NOTHING",
                (tenant["orgId"], tenant["name"], tenant.get("slug", tenant["orgId"]), _now()),
            )
            for user in tenant["users"]:
                await self.db.execute(
                    "INSERT INTO plat_users "
                    "(org_id, user_id, name, role, email, password_hash, status, "
                    "must_change_password, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'active', 0, ?) "
                    "ON CONFLICT (org_id, user_id) DO NOTHING",
                    (
                        tenant["orgId"],
                        user["userId"],
                        user["name"],
                        user["role"],
                        user.get("email"),
                        hash_password(user["password"]) if user.get("password") else None,
                        _now(),
                    ),
                )
                # 老库升级：补齐邮箱与口令，让演示账号可以直接登录
                if user.get("email") and user.get("password"):
                    await self.db.execute(
                        "UPDATE plat_users SET email = COALESCE(email, ?), "
                        "password_hash = COALESCE(password_hash, ?), "
                        # 老库里的 'admin' 是早期两角色写法，升级时归一成租户管理员
                        "role = CASE WHEN role = 'admin' THEN ? ELSE role END "
                        "WHERE org_id = ? AND user_id = ?",
                        (
                            user["email"],
                            hash_password(user["password"]),
                            user["role"],
                            tenant["orgId"],
                            user["userId"],
                        ),
                    )
            await self.db.execute(
                "INSERT INTO plat_settings (org_id, permission_mode, updated_at) "
                "VALUES (?, ?, ?) ON CONFLICT (org_id) DO NOTHING",
                (tenant["orgId"], tenant.get("mode", "EXPLORE"), _now()),
            )

    async def list(self) -> list[dict[str, Any]]:
        """列出组织及其成员；平台管理员组织单独返回，供管理台使用。"""
        orgs = await self.db.fetch(
            "SELECT t.org_id, t.name, t.slug, t.status, t.plan, t.created_at, s.permission_mode "
            "FROM plat_tenants t LEFT JOIN plat_settings s ON s.org_id = t.org_id "
            "ORDER BY t.org_id"
        )
        users = await self.db.fetch(
            "SELECT org_id, user_id, name, role, email, status, last_login_at, must_change_password "
            "FROM plat_users ORDER BY org_id, created_at"
        )
        by_org: dict[str, list[dict[str, Any]]] = {}
        for user in users:
            by_org.setdefault(user["org_id"], []).append(
                {
                    "userId": user["user_id"],
                    "name": user["name"],
                    "role": user["role"],
                    "email": user.get("email") or "",
                    "status": user.get("status") or "active",
                    "lastLoginAt": user.get("last_login_at"),
                    "mustChangePassword": bool(user.get("must_change_password")),
                }
            )
        return [
            {
                "orgId": row["org_id"],
                "name": row["name"],
                "slug": row.get("slug") or row["org_id"],
                "status": row.get("status") or "active",
                "plan": row.get("plan") or "standard",
                "mode": (row.get("permission_mode") or "EXPLORE"),
                "createdAt": row.get("created_at"),
                "users": by_org.get(row["org_id"], []),
            }
            for row in orgs
        ]

    async def create_org(
        self, org_id: str, name: str, slug: str, created_by: str, mode: str = "EXPLORE"
    ) -> dict[str, Any]:
        """新建组织；org_id 由调用方生成的稳定短标识，slug 用于展示与邀请。"""
        await self.db.execute(
            "INSERT INTO plat_tenants (org_id, name, slug, status, plan, created_by, created_at) "
            "VALUES (?, ?, ?, 'active', 'standard', ?, ?) "
            "ON CONFLICT (org_id) DO UPDATE SET name = excluded.name, slug = excluded.slug",
            (org_id, name, slug, created_by, _now()),
        )
        await self.db.execute(
            "INSERT INTO plat_settings (org_id, permission_mode, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT (org_id) DO NOTHING",
            (org_id, mode, _now()),
        )
        return {
            "orgId": org_id,
            "name": name,
            "slug": slug,
            "status": "active",
            "plan": "standard",
            "mode": mode,
        }

    async def get_org(self, org_id: str) -> dict[str, Any] | None:
        row = await self.db.fetchrow(
            "SELECT t.*, s.permission_mode FROM plat_tenants t "
            "LEFT JOIN plat_settings s ON s.org_id = t.org_id WHERE t.org_id = ?",
            (org_id,),
        )
        if row is None:
            return None
        return {
            "orgId": row["org_id"],
            "name": row["name"],
            "slug": row.get("slug") or row["org_id"],
            "status": row.get("status") or "active",
            "plan": row.get("plan") or "standard",
            "mode": row.get("permission_mode") or "EXPLORE",
            "createdAt": row.get("created_at"),
        }

    async def set_org_status(self, org_id: str, status: str) -> None:
        await self.db.execute(
            "UPDATE plat_tenants SET status = ? WHERE org_id = ?", (status, org_id)
        )

    async def rename_org(self, org_id: str, name: str) -> None:
        await self.db.execute("UPDATE plat_tenants SET name = ? WHERE org_id = ?", (name, org_id))

    async def get_mode(self, org_id: str) -> str:
        row = await self.db.fetchrow(
            "SELECT permission_mode FROM plat_settings WHERE org_id = ?", (org_id,)
        )
        return row["permission_mode"] if row else "EXPLORE"

    async def set_mode(self, org_id: str, mode: str) -> None:
        await self.db.execute(
            "INSERT INTO plat_settings (org_id, permission_mode, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT (org_id) DO UPDATE SET permission_mode = excluded.permission_mode, "
            "updated_at = excluded.updated_at",
            (org_id, mode, _now()),
        )

    async def exists(self, org_id: str, user_id: str | None = None) -> bool:
        if user_id:
            row = await self.db.fetchrow(
                "SELECT 1 AS ok FROM plat_users WHERE org_id = ? AND user_id = ?",
                (org_id, user_id),
            )
        else:
            row = await self.db.fetchrow("SELECT 1 AS ok FROM plat_tenants WHERE org_id = ?", (org_id,))
        return row is not None


class RuleRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def seed_defaults(self, org_id: str) -> None:
        """幂等补齐默认规则，升级时也能把新规则加到老租户上。"""
        existing = await self.list(org_id)
        seen = {(r.tool_name, r.rule_content or "", r.behavior) for r in existing}
        rules = (*DEFAULT_RULES, *INDUSTRY_RULES.get(org_id, ()))
        for rule in rules:
            key = (rule["tool_name"], rule["rule_content"] or "", rule["behavior"])
            if key in seen:
                continue
            await self.add(
                org_id=org_id,
                tool_name=rule["tool_name"],
                rule_content=rule["rule_content"],
                behavior=rule["behavior"],
                source="seed",
                note=rule["note"],
                created_by="system",
            )
            seen.add(key)

    async def add(
        self,
        org_id: str,
        tool_name: str,
        rule_content: str | None,
        behavior: str,
        source: str = "user",
        note: str = "",
        created_by: str = "",
    ) -> RuleRecord:
        record = RuleRecord(
            id=uuid4().hex[:16],
            org_id=org_id,
            tool_name=tool_name,
            rule_content=rule_content,
            behavior=behavior,
            source=source,
            note=note,
            created_by=created_by,
            created_at=_now(),
        )
        await self.db.execute(
            "INSERT INTO plat_permission_rules "
            "(id, org_id, tool_name, rule_content, behavior, source, note, created_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                record.id,
                record.org_id,
                record.tool_name,
                record.rule_content,
                record.behavior,
                record.source,
                record.note,
                record.created_by,
                record.created_at,
            ),
        )
        return record

    async def list(self, org_id: str) -> list[RuleRecord]:
        rows = await self.db.fetch(
            "SELECT * FROM plat_permission_rules WHERE org_id = ? "
            "ORDER BY CASE behavior WHEN 'deny' THEN 0 WHEN 'ask' THEN 1 WHEN 'allow' THEN 2 ELSE 3 END, "
            "tool_name",
            (org_id,),
        )
        return [RuleRecord(**row) for row in rows]

    async def delete(self, org_id: str, rule_id: str) -> bool:
        row = await self.db.fetchrow(
            "SELECT 1 AS ok FROM plat_permission_rules WHERE org_id = ? AND id = ?",
            (org_id, rule_id),
        )
        if row is None:
            return False
        await self.db.execute("DELETE FROM plat_permission_rules WHERE id = ?", (rule_id,))
        return True


class SkillRepository:
    def __init__(self, db: Database, materialized_root) -> None:
        self.db = db
        self._root = materialized_root

    async def upsert(
        self,
        org_id: str,
        name: str,
        description: str,
        content: str,
        created_by: str = "",
    ) -> dict[str, Any]:
        now = _now()
        await self.db.execute(
            "INSERT INTO plat_skills (org_id, name, description, content, version, created_by, updated_at) "
            "VALUES (?, ?, ?, ?, 1, ?, ?) "
            "ON CONFLICT (org_id, name) DO UPDATE SET description = excluded.description, "
            "content = excluded.content, version = plat_skills.version + 1, "
            "updated_at = excluded.updated_at",
            (org_id, name, description, content, created_by, now),
        )
        await self.materialize(org_id, name, description, content)
        row = await self.db.fetchrow(
            "SELECT * FROM plat_skills WHERE org_id = ? AND name = ?", (org_id, name)
        )
        return dict(row or {})

    async def list(self, org_id: str) -> list[dict[str, Any]]:
        rows = await self.db.fetch(
            "SELECT org_id, name, description, content, version, created_by, updated_at "
            "FROM plat_skills WHERE org_id = ? ORDER BY updated_at DESC",
            (org_id,),
        )
        return [
            {
                "orgId": r["org_id"],
                "name": r["name"],
                "description": r["description"],
                "content": r["content"],
                "version": r["version"],
                "createdBy": r["created_by"],
                "updatedAt": r["updated_at"],
            }
            for r in rows
        ]

    async def delete(self, org_id: str, name: str) -> bool:
        row = await self.db.fetchrow(
            "SELECT 1 AS ok FROM plat_skills WHERE org_id = ? AND name = ?", (org_id, name)
        )
        if row is None:
            return False
        await self.db.execute("DELETE FROM plat_skills WHERE org_id = ? AND name = ?", (org_id, name))
        await self._remove_materialized(org_id, name)
        return True

    async def skill_dir(self, org_id: str):
        path = self._root / org_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    async def materialize_all(self, org_id: str) -> None:
        for skill in await self.list(org_id):
            await self.materialize(org_id, skill["name"], skill["description"], skill["content"])

    async def materialize(self, org_id: str, name: str, description: str, content: str) -> None:
        import asyncio

        root = await self.skill_dir(org_id)
        target = root / name
        target.mkdir(parents=True, exist_ok=True)
        safe_desc = description.replace('"', "'").replace("\n", " ")
        body = f"---\nname: {name}\ndescription: \"{safe_desc}\"\n---\n\n{content}\n"
        await asyncio.to_thread((target / "SKILL.md").write_text, body, encoding="utf-8")

    async def _remove_materialized(self, org_id: str, name: str) -> None:
        import shutil

        root = self._root / org_id / name
        if root.exists():
            shutil.rmtree(root, ignore_errors=True)


class AuditRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def add(
        self,
        *,
        org_id: str,
        user_id: str,
        session_id: str,
        agent_id: str,
        event: str,
        tool_name: str = "",
        action: str = "",
        target: str = "",
        decision: str = "",
        stage: str = "",
        ok: bool | None = None,
        elapsed_ms: int | None = None,
        detail: str = "",
    ) -> str:
        audit_id = uuid4().hex[:16]
        await self.db.execute(
            "INSERT INTO plat_audit (id, ts, org_id, user_id, session_id, agent_id, event, tool_name, "
            "action, target, decision, stage, ok, elapsed_ms, detail) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                audit_id,
                _now(),
                org_id,
                user_id,
                session_id,
                agent_id,
                event,
                tool_name,
                action,
                target,
                decision,
                stage,
                None if ok is None else int(ok),
                elapsed_ms,
                detail,
            ),
        )
        return audit_id

    async def list(self, org_id: str, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        rows = await self.db.fetch(
            "SELECT * FROM plat_audit WHERE org_id = ? ORDER BY ts DESC LIMIT ? OFFSET ?",
            (org_id, limit, offset),
        )
        return [
            {
                "id": r["id"],
                "ts": r["ts"],
                "orgId": r["org_id"],
                "userId": r["user_id"],
                "sessionId": r["session_id"],
                "agentId": r["agent_id"],
                "event": r["event"],
                "toolName": r["tool_name"],
                "action": r["action"],
                "target": r["target"],
                "decision": r["decision"],
                "stage": r["stage"],
                "ok": None if r["ok"] is None else bool(r["ok"]),
                "elapsedMs": r["elapsed_ms"],
                "detail": r["detail"],
            }
            for r in rows
        ]

    async def summary(self, org_id: str) -> dict[str, Any]:
        rows = await self.db.fetch(
            "SELECT event, COUNT(*) AS c FROM plat_audit WHERE org_id = ? GROUP BY event", (org_id,)
        )
        decisions = await self.db.fetch(
            "SELECT decision, COUNT(*) AS c FROM plat_audit WHERE org_id = ? AND decision != '' "
            "GROUP BY decision",
            (org_id,),
        )
        tools = await self.db.fetch(
            "SELECT tool_name, COUNT(*) AS c FROM plat_audit WHERE org_id = ? AND tool_name != '' "
            "GROUP BY tool_name ORDER BY c DESC LIMIT 8",
            (org_id,),
        )
        return {
            "events": {r["event"]: r["c"] for r in rows},
            "decisions": {r["decision"]: r["c"] for r in decisions},
            "tools": [{"name": r["tool_name"], "count": r["c"]} for r in tools],
        }


class ApprovalRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def create(
        self,
        *,
        org_id: str,
        user_id: str,
        session_id: str,
        agent_id: str,
        reply_id: str,
        payload: dict[str, Any],
        expires_at: str,
    ) -> str:
        approval_id = uuid4().hex[:20]
        await self.db.execute(
            "INSERT INTO plat_approvals (id, org_id, user_id, session_id, agent_id, reply_id, status, "
            "payload, created_at, expires_at, decision, remember, decided_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, NULL, 0, NULL)",
            (
                approval_id,
                org_id,
                user_id,
                session_id,
                agent_id,
                reply_id,
                json.dumps(payload, ensure_ascii=False),
                _now(),
                expires_at,
            ),
        )
        return approval_id

    async def get(self, approval_id: str) -> dict[str, Any] | None:
        row = await self.db.fetchrow("SELECT * FROM plat_approvals WHERE id = ?", (approval_id,))
        if row is None:
            return None
        return self._public(row)

    async def list_pending(self, org_id: str, user_id: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM plat_approvals WHERE org_id = ? AND status = 'pending'"
        params: list[Any] = [org_id]
        if user_id:
            sql += " AND user_id = ?"
            params.append(user_id)
        sql += " ORDER BY created_at DESC"
        rows = await self.db.fetch(sql, tuple(params))
        return [self._public(r) for r in rows]

    async def list_for_session(
        self, org_id: str, user_id: str, session_id: str
    ) -> list[dict[str, Any]]:
        """会话回放用：包含已处理与仍在等待的审批。"""
        rows = await self.db.fetch(
            "SELECT * FROM plat_approvals WHERE org_id = ? AND user_id = ? AND session_id = ? "
            "ORDER BY created_at",
            (org_id, user_id, session_id),
        )
        return [self._public(row) for row in rows]

    async def decide(self, approval_id: str, decision: str, remember: bool) -> bool:
        row = await self.db.fetchrow("SELECT 1 AS ok FROM plat_approvals WHERE id = ?", (approval_id,))
        if row is None:
            return False
        await self.db.execute(
            "UPDATE plat_approvals SET status = 'decided', decision = ?, remember = ?, decided_at = ? "
            "WHERE id = ?",
            (decision, int(remember), _now(), approval_id),
        )
        return True

    @staticmethod
    def _public(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "orgId": row["org_id"],
            "userId": row["user_id"],
            "sessionId": row["session_id"],
            "agentId": row["agent_id"],
            "replyId": row["reply_id"],
            "status": row["status"],
            "payload": json.loads(row["payload"]),
            "createdAt": row["created_at"],
            "expiresAt": row["expires_at"],
            "decision": row["decision"],
            "remember": bool(row["remember"]),
            "decidedAt": row["decided_at"],
        }


class SessionRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def ensure(
        self,
        org_id: str,
        user_id: str,
        session_id: str,
        agent_id: str = "default",
        title: str = "新会话",
    ) -> None:
        await self.db.execute(
            "INSERT INTO plat_sessions (org_id, user_id, session_id, agent_id, title, status, preview, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'idle', '', ?, ?) "
            "ON CONFLICT (org_id, user_id, session_id) DO NOTHING",
            (org_id, user_id, session_id, agent_id, title, _now(), _now()),
        )

    async def touch(
        self,
        org_id: str,
        user_id: str,
        session_id: str,
        *,
        title: str | None = None,
        preview: str | None = None,
        status: str | None = None,
    ) -> None:
        sets = ["updated_at = ?"]
        params: list[Any] = [_now()]
        if title is not None:
            sets.append("title = ?")
            params.append(title[:120])
        if preview is not None:
            sets.append("preview = ?")
            params.append(preview[:300])
        if status is not None:
            sets.append("status = ?")
            params.append(status)
        params.extend([org_id, user_id, session_id])
        await self.db.execute(
            f"UPDATE plat_sessions SET {', '.join(sets)} WHERE org_id = ? AND user_id = ? AND session_id = ?",
            tuple(params),
        )

    async def set_plan(self, org_id: str, user_id: str, session_id: str, plan_mode: bool, plan_id: str | None) -> None:
        """切换会话的计划模式并记录当前计划。

        会话可能还没被第一轮对话创建，这里先补一条空记录再更新，避免 UPDATE 落空。
        """
        await self.ensure(org_id, user_id, session_id)
        await self.db.execute(
            "UPDATE plat_sessions SET plan_mode = ?, plan_id = ?, updated_at = ? "
            "WHERE org_id = ? AND user_id = ? AND session_id = ?",
            (int(plan_mode), plan_id, _now(), org_id, user_id, session_id),
        )

    async def list(self, org_id: str, user_id: str) -> list[dict[str, Any]]:
        rows = await self.db.fetch(
            "SELECT * FROM plat_sessions WHERE org_id = ? AND user_id = ? ORDER BY updated_at DESC",
            (org_id, user_id),
        )
        return [self._public(r) for r in rows]

    async def get(self, org_id: str, user_id: str, session_id: str) -> dict[str, Any] | None:
        row = await self.db.fetchrow(
            "SELECT * FROM plat_sessions WHERE org_id = ? AND user_id = ? AND session_id = ?",
            (org_id, user_id, session_id),
        )
        return self._public(row) if row else None

    async def delete(self, org_id: str, user_id: str, session_id: str) -> bool:
        row = await self.db.fetchrow(
            "SELECT 1 AS ok FROM plat_sessions WHERE org_id = ? AND user_id = ? AND session_id = ?",
            (org_id, user_id, session_id),
        )
        if row is None:
            return False
        await self.db.execute(
            "DELETE FROM plat_sessions WHERE org_id = ? AND user_id = ? AND session_id = ?",
            (org_id, user_id, session_id),
        )
        return True

    @staticmethod
    def _public(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "orgId": row["org_id"],
            "userId": row["user_id"],
            "sessionId": row["session_id"],
            "agentId": row["agent_id"],
            "title": row["title"],
            "status": row["status"],
            "preview": row["preview"],
            "planMode": bool(row.get("plan_mode", 0)),
            "planId": row.get("plan_id"),
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }


class McpRepository:
    """MCP 服务注册表：内置服务与第三方服务共用一张表。"""

    def __init__(self, db: Database) -> None:
        self.db = db

    async def list(self, org_id: str) -> list[dict[str, Any]]:
        rows = await self.db.fetch(
            "SELECT * FROM plat_mcp_servers WHERE org_id = ? ORDER BY builtin DESC, created_at",
            (org_id,),
        )
        return [self._public(row) for row in rows]

    async def get(self, org_id: str, server_id: str) -> dict[str, Any] | None:
        row = await self.db.fetchrow(
            "SELECT * FROM plat_mcp_servers WHERE org_id = ? AND id = ?", (org_id, server_id)
        )
        return self._public(row) if row else None

    async def get_raw(self, org_id: str, server_id: str) -> dict[str, Any] | None:
        """内部使用：认证头已解密，供探测与客户端构造。"""
        from app.crypto import decrypt

        row = await self.db.fetchrow(
            "SELECT * FROM plat_mcp_servers WHERE org_id = ? AND id = ?", (org_id, server_id)
        )
        if row is None:
            return None
        return {
            **self._public(row),
            "authHeader": decrypt(row.get("auth_header_enc") or row.get("auth_header") or ""),
        }

    async def add(
        self,
        org_id: str,
        name: str,
        url: str,
        transport: str = "http_mcp",
        auth_header: str = "",
        builtin: bool = False,
    ) -> dict[str, Any]:
        server_id = uuid4().hex[:16]
        from app.crypto import encrypt

        await self.db.execute(
            "INSERT INTO plat_mcp_servers "
            "(id, org_id, name, url, transport, auth_header_enc, enabled, builtin, headers_json, "
            "status, tools_json, last_error, last_checked, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 1, ?, '{}', 'unknown', '[]', '', NULL, ?)",
            (server_id, org_id, name, url, transport, encrypt(auth_header), int(builtin), _now()),
        )
        return (await self.get(org_id, server_id)) or {}

    async def ensure_seed(
        self,
        org_id: str,
        name: str,
        url: str,
        auth_header: str = "",
        builtin: bool = False,
    ) -> None:
        """按 (org, name) 幂等写入内置/示例服务，不覆盖用户改过的地址。"""
        existing = await self.db.fetchrow(
            "SELECT 1 AS ok FROM plat_mcp_servers WHERE org_id = ? AND name = ?", (org_id, name)
        )
        if existing:
            return
        await self.add(org_id, name, url, "http_mcp", auth_header, builtin)

    async def update_check(
        self,
        org_id: str,
        server_id: str,
        status: str,
        tools: list[dict[str, Any]] | None = None,
        error: str = "",
    ) -> None:
        await self.db.execute(
            "UPDATE plat_mcp_servers SET status = ?, tools_json = ?, last_error = ?, last_checked = ? "
            "WHERE org_id = ? AND id = ?",
            (
                status,
                json.dumps(tools or [], ensure_ascii=False),
                error[:500],
                _now(),
                org_id,
                server_id,
            ),
        )

    async def delete(self, org_id: str, server_id: str) -> bool:
        row = await self.db.fetchrow(
            "SELECT 1 AS ok FROM plat_mcp_servers WHERE org_id = ? AND id = ?", (org_id, server_id)
        )
        if row is None:
            return False
        await self.db.execute("DELETE FROM plat_mcp_servers WHERE id = ?", (server_id,))
        return True

    @staticmethod
    def _public(row: dict[str, Any]) -> dict[str, Any]:
        from app.crypto import decrypt

        header = decrypt(row.get("auth_header_enc") or row.get("auth_header") or "")
        return {
            "id": row["id"],
            "orgId": row["org_id"],
            "name": row["name"],
            "url": row["url"],
            "transport": row["transport"],
            # 对前端只暴露“是否已配置”，不回明文认证头
            "authHeader": "已配置" if header else "",
            "hasAuthHeader": bool(header),
            "enabled": bool(row["enabled"]),
            "builtin": bool(row.get("builtin", 0)),
            "headers": json.loads(row.get("headers_json") or "{}"),
            "status": row.get("status", "unknown"),
            "tools": json.loads(row.get("tools_json") or "[]"),
            "lastError": row.get("last_error", ""),
            "lastChecked": row.get("last_checked"),
            "createdAt": row["created_at"],
        }


class AccountRepository:
    """账号仓库：plat_users 既是租户成员表，也是登录账号表。"""

    def __init__(self, db: Database) -> None:
        self.db = db

    async def get(self, org_id: str, user_id: str) -> dict[str, Any] | None:
        return await self.db.fetchrow(
            "SELECT * FROM plat_users WHERE org_id = ? AND user_id = ?", (org_id, user_id)
        )

    async def by_email(self, email: str) -> dict[str, Any] | None:
        return await self.db.fetchrow(
            "SELECT * FROM plat_users WHERE LOWER(email) = LOWER(?)", (email.strip(),)
        )

    async def list_by_org(self, org_id: str) -> list[dict[str, Any]]:
        return await self.db.fetch(
            "SELECT * FROM plat_users WHERE org_id = ? ORDER BY created_at", (org_id,)
        )

    async def list_all(self) -> list[dict[str, Any]]:
        return await self.db.fetch(
            "SELECT * FROM plat_users WHERE org_id != ? ORDER BY org_id, created_at", ("platform",)
        )

    async def create(
        self,
        *,
        org_id: str,
        user_id: str,
        name: str,
        role: str,
        email: str,
        password_hash: str,
        must_change_password: bool = False,
    ) -> dict[str, Any]:
        await self.db.execute(
            "INSERT INTO plat_users (org_id, user_id, name, role, email, password_hash, status, "
            "must_change_password, created_at) VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?)",
            (
                org_id,
                user_id,
                name,
                role,
                email.lower().strip(),
                password_hash,
                int(must_change_password),
                _now(),
            ),
        )
        return (await self.get(org_id, user_id)) or {}

    async def set_password(self, org_id: str, user_id: str, password_hash: str) -> None:
        await self.db.execute(
            "UPDATE plat_users SET password_hash = ?, must_change_password = 0 "
            "WHERE org_id = ? AND user_id = ?",
            (password_hash, org_id, user_id),
        )

    async def set_role(self, org_id: str, user_id: str, role: str) -> None:
        await self.db.execute(
            "UPDATE plat_users SET role = ? WHERE org_id = ? AND user_id = ?",
            (role, org_id, user_id),
        )

    async def set_status(self, org_id: str, user_id: str, status: str) -> None:
        await self.db.execute(
            "UPDATE plat_users SET status = ? WHERE org_id = ? AND user_id = ?",
            (status, org_id, user_id),
        )

    async def touch_login(self, org_id: str, user_id: str) -> None:
        await self.db.execute(
            "UPDATE plat_users SET last_login_at = ? WHERE org_id = ? AND user_id = ?",
            (_now(), org_id, user_id),
        )


class TokenRepository:
    """登录令牌仓库：只存摘要，支持按用户批量吊销。"""

    def __init__(self, db: Database) -> None:
        self.db = db

    async def create(
        self,
        token_id: str,
        org_id: str,
        user_id: str,
        token_hash: str,
        expires_at: str,
        user_agent: str,
    ) -> None:
        await self.db.execute(
            "INSERT INTO plat_tokens (id, org_id, user_id, token_hash, created_at, expires_at, "
            "revoked, user_agent) VALUES (?, ?, ?, ?, ?, ?, 0, ?)",
            (token_id, org_id, user_id, token_hash, _now(), expires_at, user_agent[:200]),
        )

    async def by_hash(self, token_hash: str) -> dict[str, Any] | None:
        return await self.db.fetchrow(
            "SELECT * FROM plat_tokens WHERE token_hash = ?", (token_hash,)
        )

    async def revoke(self, token_id: str) -> None:
        await self.db.execute("UPDATE plat_tokens SET revoked = 1 WHERE id = ?", (token_id,))

    async def revoke_user_except(self, org_id: str, user_id: str, keep_token_id: str) -> None:
        """改密时吊销其它会话，保留当前令牌。"""
        await self.db.execute(
            "UPDATE plat_tokens SET revoked = 1 WHERE org_id = ? AND user_id = ? "
            "AND revoked = 0 AND id != ?",
            (org_id, user_id, keep_token_id),
        )

    async def revoke_user(self, org_id: str, user_id: str) -> None:
        await self.db.execute(
            "UPDATE plat_tokens SET revoked = 1 WHERE org_id = ? AND user_id = ? AND revoked = 0",
            (org_id, user_id),
        )

    async def purge_expired(self) -> None:
        await self.db.execute("DELETE FROM plat_tokens WHERE expires_at < ?", (_now(),))


class InviteRepository:
    """邀请码仓库：平台或租户管理员发码，新成员凭码加入组织。"""

    def __init__(self, db: Database) -> None:
        self.db = db

    async def create(
        self, code: str, org_id: str, role: str, created_by: str, expires_at: str
    ) -> None:
        await self.db.execute(
            "INSERT INTO plat_invites (code, org_id, role, created_by, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (code, org_id, role, created_by, _now(), expires_at),
        )

    async def get(self, code: str) -> dict[str, Any] | None:
        return await self.db.fetchrow("SELECT * FROM plat_invites WHERE code = ?", (code,))

    async def consume(self, code: str, used_by: str) -> None:
        await self.db.execute(
            "UPDATE plat_invites SET used_at = ?, used_by = ? WHERE code = ?",
            (_now(), used_by, code),
        )

    async def list_by_org(self, org_id: str) -> list[dict[str, Any]]:
        return await self.db.fetch(
            "SELECT * FROM plat_invites WHERE org_id = ? ORDER BY created_at DESC", (org_id,)
        )


class PlanRepository:
    """计划仓库：Plan Mode 的计划文件同时落库与落盘。"""

    def __init__(self, db: Database) -> None:
        self.db = db

    async def create(
        self, *, org_id: str, user_id: str, session_id: str, title: str = ""
    ) -> dict[str, Any]:
        plan_id = uuid4().hex[:16]
        await self.db.execute(
            "INSERT INTO plat_plans (id, org_id, user_id, session_id, title, status, content, "
            "steps_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'draft', '', '[]', ?, ?)",
            (plan_id, org_id, user_id, session_id, title, _now(), _now()),
        )
        return (await self.get(plan_id)) or {}

    async def get(self, plan_id: str) -> dict[str, Any] | None:
        row = await self.db.fetchrow("SELECT * FROM plat_plans WHERE id = ?", (plan_id,))
        return self._public(row) if row else None

    async def active_for_session(self, org_id: str, user_id: str, session_id: str) -> dict[str, Any] | None:
        row = await self.db.fetchrow(
            "SELECT * FROM plat_plans WHERE org_id = ? AND user_id = ? AND session_id = ? "
            "AND status IN ('draft','active') ORDER BY created_at DESC LIMIT 1",
            (org_id, user_id, session_id),
        )
        return self._public(row) if row else None

    async def list(self, org_id: str, user_id: str | None = None) -> list[dict[str, Any]]:
        if user_id:
            rows = await self.db.fetch(
                "SELECT * FROM plat_plans WHERE org_id = ? AND user_id = ? ORDER BY updated_at DESC",
                (org_id, user_id),
            )
        else:
            rows = await self.db.fetch(
                "SELECT * FROM plat_plans WHERE org_id = ? ORDER BY updated_at DESC", (org_id,)
            )
        return [self._public(row) for row in rows]

    async def update(
        self,
        plan_id: str,
        *,
        title: str | None = None,
        content: str | None = None,
        status: str | None = None,
        steps: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any] | None:
        sets: list[str] = ["updated_at = ?"]
        params: list[Any] = [_now()]
        if title is not None:
            sets.append("title = ?")
            params.append(title[:200])
        if content is not None:
            sets.append("content = ?")
            params.append(content)
        if status is not None:
            sets.append("status = ?")
            params.append(status)
        if steps is not None:
            sets.append("steps_json = ?")
            params.append(json.dumps(steps, ensure_ascii=False))
        params.append(plan_id)
        await self.db.execute(f"UPDATE plat_plans SET {', '.join(sets)} WHERE id = ?", tuple(params))
        return await self.get(plan_id)

    @staticmethod
    def _public(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "orgId": row["org_id"],
            "userId": row["user_id"],
            "sessionId": row["session_id"],
            "title": row["title"],
            "status": row["status"],
            "content": row["content"],
            "steps": json.loads(row.get("steps_json") or "[]"),
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }


class SubagentRepository:
    """子 Agent 运行记录：前台同步与后台异步共用一张表。"""

    def __init__(self, db: Database) -> None:
        self.db = db

    async def create(
        self,
        *,
        subagent_id: str,
        org_id: str,
        user_id: str,
        session_id: str,
        parent_reply_id: str,
        name: str,
        task: str,
    ) -> dict[str, Any]:
        await self.db.execute(
            "INSERT INTO plat_subagents (id, org_id, user_id, session_id, parent_reply_id, name, "
            "task, status, result, error, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'running', '', '', ?)",
            (subagent_id, org_id, user_id, session_id, parent_reply_id, name, task[:2000], _now()),
        )
        return (await self.get(subagent_id)) or {}

    async def get(self, subagent_id: str) -> dict[str, Any] | None:
        row = await self.db.fetchrow("SELECT * FROM plat_subagents WHERE id = ?", (subagent_id,))
        return self._public(row) if row else None

    async def mark_running(self, subagent_id: str, task: str | None = None) -> None:
        """续聊时把已有记录重新置为运行中。"""
        if task is None:
            await self.db.execute(
                "UPDATE plat_subagents SET status = 'running', finished_at = NULL, notified = 0 "
                "WHERE id = ?",
                (subagent_id,),
            )
        else:
            await self.db.execute(
                "UPDATE plat_subagents SET status = 'running', task = ?, finished_at = NULL, "
                "notified = 0, result = '', error = '' WHERE id = ?",
                (task[:2000], subagent_id),
            )

    async def finish(self, subagent_id: str, status: str, result: str = "", error: str = "") -> None:
        await self.db.execute(
            "UPDATE plat_subagents SET status = ?, result = ?, error = ?, finished_at = ? WHERE id = ?",
            (status, result[:8000], error[:2000], _now(), subagent_id),
        )

    async def list(
        self, org_id: str, user_id: str, session_id: str
    ) -> list[dict[str, Any]]:
        rows = await self.db.fetch(
            "SELECT * FROM plat_subagents WHERE org_id = ? AND user_id = ? AND session_id = ? "
            "ORDER BY created_at DESC",
            (org_id, user_id, session_id),
        )
        return [self._public(row) for row in rows]

    async def pending_notifications(
        self, org_id: str, user_id: str, session_id: str
    ) -> list[dict[str, Any]]:
        """取尚未回推给父 Agent 的后台子任务，用于下一轮注入提醒。"""
        rows = await self.db.fetch(
            "SELECT * FROM plat_subagents WHERE org_id = ? AND user_id = ? AND session_id = ? "
            "AND notified = 0 AND status IN ('done','error') ORDER BY finished_at",
            (org_id, user_id, session_id),
        )
        return [self._public(row) for row in rows]

    async def mark_notified(self, subagent_id: str) -> None:
        await self.db.execute(
            "UPDATE plat_subagents SET notified = 1 WHERE id = ?", (subagent_id,)
        )

    @staticmethod
    def _public(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "orgId": row["org_id"],
            "userId": row["user_id"],
            "sessionId": row["session_id"],
            "parentReplyId": row["parent_reply_id"],
            "name": row["name"],
            "task": row["task"],
            "status": row["status"],
            "result": row["result"],
            "error": row["error"],
            "notified": bool(row.get("notified", 0)),
            "createdAt": row["created_at"],
            "finishedAt": row["finished_at"],
        }


class ModelRepository:
    """大模型注册表：一个平台可以配置多个模型，用 is_default 指定默认。"""

    def __init__(self, db: Database) -> None:
        self.db = db

    async def list(self, include_disabled: bool = True) -> list[dict[str, Any]]:
        sql = "SELECT * FROM plat_models"
        if not include_disabled:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY is_default DESC, created_at"
        rows = await self.db.fetch(sql)
        return [self._public(row) for row in rows]

    async def get(self, model_id: str) -> dict[str, Any] | None:
        row = await self.db.fetchrow("SELECT * FROM plat_models WHERE id = ?", (model_id,))
        return self._public(row) if row else None

    async def get_raw(self, model_id: str) -> dict[str, Any] | None:
        """内部使用：含原始密钥，只允许模型注册表调用。"""
        row = await self.db.fetchrow("SELECT * FROM plat_models WHERE id = ?", (model_id,))
        if row is None:
            return None
        return self._raw(row)

    async def default_raw(self) -> dict[str, Any] | None:
        row = await self.db.fetchrow(
            "SELECT * FROM plat_models WHERE enabled = 1 ORDER BY is_default DESC, created_at LIMIT 1"
        )
        return self._raw(row) if row else None

    async def get_by_name(self, name: str) -> dict[str, Any] | None:
        row = await self.db.fetchrow("SELECT * FROM plat_models WHERE name = ?", (name,))
        return self._public(row) if row else None

    async def default_model(self) -> dict[str, Any] | None:
        row = await self.db.fetchrow(
            "SELECT * FROM plat_models WHERE enabled = 1 ORDER BY is_default DESC, created_at LIMIT 1"
        )
        return self._public(row) if row else None

    async def create(
        self,
        *,
        model_id: str,
        name: str,
        provider: str,
        model: str,
        base_url: str,
        api_key: str,
        timeout_seconds: float,
        max_retries: int,
        note: str,
        created_by: str,
        group_name: str = "",
        is_default: bool = False,
    ) -> dict[str, Any]:
        from app.crypto import encrypt

        now = _now()
        await self.db.execute(
            "INSERT INTO plat_models (id, name, provider, model, base_url, api_key_enc, "
            "timeout_seconds, max_retries, enabled, is_default, note, group_name, created_by, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?)",
            (model_id, name, provider, model, base_url, encrypt(api_key), timeout_seconds,
             max_retries, int(is_default), note, group_name, created_by, now, now),
        )
        if is_default:
            await self.set_default(model_id)
        return (await self.get(model_id)) or {}

    async def update(self, model_id: str, **fields: Any) -> dict[str, Any] | None:
        from app.crypto import encrypt

        allowed = {
            "name", "provider", "model", "base_url",
            "timeout_seconds", "max_retries", "enabled", "note", "group_name",
            "price_input_per_mtok", "price_output_per_mtok",
        }
        if fields.get("api_key"):
            # 密钥单独走加密列，避免明文写库
            await self.db.execute(
                "UPDATE plat_models SET api_key_enc = ?, api_key = '', updated_at = ? WHERE id = ?",
                (encrypt(str(fields["api_key"])), _now(), model_id),
            )
        fields.pop("api_key", None)
        sets: list[str] = ["updated_at = ?"]
        params: list[Any] = [_now()]
        for key, value in fields.items():
            if key not in allowed or value is None:
                continue
            sets.append(f"{key} = ?")
            params.append(int(value) if key == "enabled" else value)
        if len(sets) == 1:
            return await self.get(model_id)
        params.append(model_id)
        await self.db.execute(f"UPDATE plat_models SET {', '.join(sets)} WHERE id = ?", tuple(params))
        return await self.get(model_id)

    async def delete(self, model_id: str) -> bool:
        row = await self.db.fetchrow("SELECT 1 AS ok FROM plat_models WHERE id = ?", (model_id,))
        if row is None:
            return False
        await self.db.execute("DELETE FROM plat_models WHERE id = ?", (model_id,))
        await self.db.execute("DELETE FROM plat_model_assignments WHERE model_id = ?", (model_id,))
        # 租户绑定到此模型的，回落到默认模型
        await self.db.execute("UPDATE plat_org_settings SET model_id = NULL WHERE model_id = ?", (model_id,))
        return True

    async def set_default(self, model_id: str) -> None:
        await self.db.execute("UPDATE plat_models SET is_default = 0")
        await self.db.execute(
            "UPDATE plat_models SET is_default = 1, enabled = 1, updated_at = ? WHERE id = ?",
            (_now(), model_id),
        )

    async def count(self) -> int:
        return int(await self.db.fetchval("SELECT COUNT(*) FROM plat_models") or 0)

    # ---- 模型分配：租户只能使用分配给自己的模型 ----------------------
    async def assignments(self, model_id: str) -> list[str]:
        rows = await self.db.fetch(
            "SELECT org_id FROM plat_model_assignments WHERE model_id = ? ORDER BY org_id", (model_id,)
        )
        return [row["org_id"] for row in rows]

    async def set_assignments(self, model_id: str, org_ids: list[str]) -> list[str]:
        """整体替换某个模型的租户分配；`*` 表示全平台可用。"""
        await self.db.execute("DELETE FROM plat_model_assignments WHERE model_id = ?", (model_id,))
        now = _now()
        for org_id in sorted(set(org_ids)):
            await self.db.execute(
                "INSERT INTO plat_model_assignments (id, model_id, org_id, created_at) "
                "VALUES (?, ?, ?, ?)",
                (uuid4().hex[:16], model_id, org_id, now),
            )
        return await self.assignments(model_id)

    async def eligible_for_org(self, org_id: str) -> list[dict[str, Any]]:
        """某租户可用（已分配且启用）的模型，默认模型排最前。"""
        rows = await self.db.fetch(
            "SELECT m.* FROM plat_models m "
            "JOIN plat_model_assignments a ON a.model_id = m.id "
            "WHERE m.enabled = 1 AND (a.org_id = ? OR a.org_id = '*') "
            "GROUP BY m.id ORDER BY m.is_default DESC, m.created_at",
            (org_id,),
        )
        return [self._raw(row) for row in rows]

    async def is_eligible(self, model_id: str, org_id: str) -> bool:
        row = await self.db.fetchrow(
            "SELECT 1 AS ok FROM plat_models m JOIN plat_model_assignments a ON a.model_id = m.id "
            "WHERE m.id = ? AND m.enabled = 1 AND (a.org_id = ? OR a.org_id = '*') LIMIT 1",
            (model_id, org_id),
        )
        return row is not None

    @staticmethod
    def _raw(row: dict[str, Any]) -> dict[str, Any]:
        """裸行：字段名与列名对齐，密钥已解密，仅供内部构造客户端。"""
        from app.crypto import decrypt

        return {
            "id": row["id"],
            "name": row["name"],
            "provider": row["provider"],
            "model": row["model"],
            "baseUrl": row["base_url"],
            "api_key": decrypt(row.get("api_key_enc") or row.get("api_key") or ""),
            "timeoutSeconds": row["timeout_seconds"],
            "maxRetries": row["max_retries"],
            "enabled": bool(row["enabled"]),
            "isDefault": bool(row["is_default"]),
            "note": row.get("note") or "",
            "groupName": row.get("group_name") or "",
            "priceInputPerMtok": row.get("price_input_per_mtok") or 0,
            "priceOutputPerMtok": row.get("price_output_per_mtok") or 0,
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }

    @staticmethod
    def _public(row: dict[str, Any]) -> dict[str, Any]:
        """对外视图不含明文密钥，只给掩码与是否已配置。"""
        from app.crypto import decrypt

        key = decrypt(row.get("api_key_enc") or row.get("api_key") or "")
        masked = "" if not key else (key[:4] + "…" + key[-4:] if len(key) > 8 else "****")
        return {
            "id": row["id"],
            "name": row["name"],
            "provider": row["provider"],
            "model": row["model"],
            "baseUrl": row["base_url"],
            "timeoutSeconds": row["timeout_seconds"],
            "maxRetries": row["max_retries"],
            "enabled": bool(row["enabled"]),
            "isDefault": bool(row["is_default"]),
            "note": row.get("note") or "",
            "groupName": row.get("group_name") or "",
            "priceInputPerMtok": row.get("price_input_per_mtok") or 0,
            "priceOutputPerMtok": row.get("price_output_per_mtok") or 0,
            "hasApiKey": bool(key),
            "apiKeyMasked": masked,
            "createdBy": row.get("created_by") or "",
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }


class OrgSettingsRepository:
    """租户级特性开关（默认计划模式、子 Agent 开关、技能后端）。"""

    def __init__(self, db: Database) -> None:
        self.db = db

    async def get(self, org_id: str) -> dict[str, Any]:
        row = await self.db.fetchrow("SELECT * FROM plat_org_settings WHERE org_id = ?", (org_id,))
        if row is None:
            return {
                "orgId": org_id,
                "planModeDefault": False,
                "subagentEnabled": True,
                "skillBackend": settings.skill_backend,
                "modelId": None,
                "monthlyTokenQuota": settings.default_monthly_token_quota,
                "monthlyCostQuota": settings.default_monthly_cost_quota,
                "notifyWebhook": "",
                "configJson": {"companies": []},
            }
        try:
            config_json = json.loads(row.get("config_json") or "{}")
        except (TypeError, ValueError):
            config_json = {}
        return {
            "orgId": row["org_id"],
            "planModeDefault": bool(row["plan_mode_default"]),
            "subagentEnabled": bool(row["subagent_enabled"]),
            "skillBackend": row["skill_backend"],
            "modelId": row.get("model_id"),
            "monthlyTokenQuota": int(row.get("monthly_token_quota") or 0),
            "monthlyCostQuota": float(row.get("monthly_cost_quota") or 0),
            "notifyWebhook": row.get("notify_webhook") or "",
            "configJson": config_json,
        }

    async def set(
        self,
        org_id: str,
        *,
        plan_mode_default: bool | None = None,
        subagent_enabled: bool | None = None,
        skill_backend: str | None = None,
        model_id: str | None = None,
        clear_model: bool = False,
        monthly_token_quota: int | None = None,
        monthly_cost_quota: float | None = None,
        notify_webhook: str | None = None,
        config_json: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        current = await self.get(org_id)
        plan_mode_default = current["planModeDefault"] if plan_mode_default is None else plan_mode_default
        subagent_enabled = current["subagentEnabled"] if subagent_enabled is None else subagent_enabled
        skill_backend = current["skillBackend"] if skill_backend is None else skill_backend
        model_id = None if clear_model else (current["modelId"] if model_id is None else model_id)
        monthly_token_quota = (
            current["monthlyTokenQuota"] if monthly_token_quota is None else monthly_token_quota
        )
        monthly_cost_quota = (
            current["monthlyCostQuota"] if monthly_cost_quota is None else monthly_cost_quota
        )
        notify_webhook = current["notifyWebhook"] if notify_webhook is None else notify_webhook
        config_json = current["configJson"] if config_json is None else config_json
        await self.db.execute(
            "INSERT INTO plat_org_settings "
            "(org_id, plan_mode_default, subagent_enabled, skill_backend, model_id, "
            "monthly_token_quota, monthly_cost_quota, notify_webhook, config_json, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (org_id) DO UPDATE SET "
            "plan_mode_default = excluded.plan_mode_default, "
            "subagent_enabled = excluded.subagent_enabled, "
            "skill_backend = excluded.skill_backend, "
            "model_id = excluded.model_id, "
            "monthly_token_quota = excluded.monthly_token_quota, "
            "monthly_cost_quota = excluded.monthly_cost_quota, "
            "notify_webhook = excluded.notify_webhook, "
            "config_json = excluded.config_json, updated_at = excluded.updated_at",
            (
                org_id,
                int(plan_mode_default),
                int(subagent_enabled),
                skill_backend,
                model_id,
                int(monthly_token_quota),
                float(monthly_cost_quota),
                notify_webhook,
                json.dumps(config_json, ensure_ascii=False),
                _now(),
            ),
        )
        return await self.get(org_id)
