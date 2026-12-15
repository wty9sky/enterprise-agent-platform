"""注册在 AgentScope 内置工具集旁边的企业工具。

两个新增工具承载了平台的数据权限主线：

* ``sql_query`` 每次调用都对业务库做一份只含当前租户数据的副本再执行。
  Agent 拿不到能看见其它租户数据行的连接，且只接受单条 SELECT。
* ``skill_save`` 把可复用的 Markdown 技能写进组织技能库，落盘后由
  AgentScope 的 ``LocalSkillLoader`` 在下一轮加载。
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agentscope.tool import FunctionTool

from app import hr_service
from app.store.repository import AuditRepository, SkillRepository
from app.tenancy import TenantContext

_ALLOWED_START = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)
_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|attach|detach|pragma|vacuum)\b",
    re.IGNORECASE,
)
_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")

MAX_ROWS = 60
MAX_CELL = 80
MAX_OUTPUT = 12_000


@dataclass(slots=True)
class ToolDeps:
    ctx: TenantContext
    skills: SkillRepository
    audit: AuditRepository
    business_db: Path = Path("data/business.db")


def build_enterprise_tools(deps: ToolDeps) -> list[FunctionTool]:
    async def sql_query(sql: str, purpose: str = "") -> str:
        """在当前租户的业务数据上执行一条只读 SQL 查询。

        平台不改写 SQL，也不信任模型：查询跑在只包含调用方租户数据的内存快照上，
        其它租户的行根本不存在于这次连接里。

        Args:
            sql (str): 单条 SELECT / WITH 语句，可查询 `orders` / `customers`。
            purpose (str): 查询用途的简短说明，会记入审计日志。
        """
        cleaned = sql.strip().rstrip(";")
        if ";" in cleaned:
            return "[denied] 只允许单条语句。"
        if not _ALLOWED_START.match(cleaned):
            return "[denied] 只允许 SELECT / WITH 只读查询。"
        if _FORBIDDEN.search(cleaned):
            return "[denied] SQL 中出现了写操作或管理关键字。"
        if not deps.business_db.exists():
            return "[error] 业务库尚未初始化。"
        try:
            headers, rows = _run_scoped_query(deps.business_db, deps.ctx.org_id, cleaned)
        except sqlite3.Error as exc:
            return f"[error] SQL 执行失败：{exc}"
        await deps.audit.add(
            org_id=deps.ctx.org_id,
            user_id=deps.ctx.user_id,
            session_id=deps.ctx.session_id,
            agent_id=deps.ctx.agent_id,
            event="tool.sql",
            tool_name="sql_query",
            action="query",
            target=purpose or "business",
            decision="allow",
            stage="tool",
            ok=True,
            detail=cleaned[:600],
        )
        return _render_table(headers, rows)

    async def skill_save(name: str, description: str, content: str) -> str:
        """把一套可复用的做法沉淀为 Markdown 技能，归当前组织所有。

        Args:
            name (str): kebab-case 技能名，例如 `order-status-report`。
            description (str): 一句话说明什么场景下使用这个技能。
            content (str): Markdown 正文，写清具体步骤。
        """
        if not _NAME_RE.match(name):
            return "[denied] 技能名必须是小写字母/数字/连字符，长度 2-64。"
        if not content.strip():
            return "[denied] 技能内容为空。"
        record = await deps.skills.upsert(
            deps.ctx.org_id,
            name,
            description.strip() or name,
            content.strip(),
            created_by=f"{deps.ctx.user_id}/{deps.ctx.role}",
        )
        await deps.audit.add(
            org_id=deps.ctx.org_id,
            user_id=deps.ctx.user_id,
            session_id=deps.ctx.session_id,
            agent_id=deps.ctx.agent_id,
            event="skill.save",
            tool_name="skill_save",
            action="write",
            target=name,
            decision="allow",
            stage="tool",
            ok=True,
            detail=description[:300],
        )
        return (
            f"技能 `{name}` 已保存（版本 {record.get('version', 1)}）。"
            f"下一轮会话会被 LocalSkillLoader 加载，可用 skill_viewer 查看。"
        )

    async def _hr_write(action: str, candidate_ids: str, scheduled_at: str = "") -> str:
        try:
            result = hr_service.apply_action(
                deps.business_db, deps.ctx.org_id, action, candidate_ids, scheduled_at
            )
        except ValueError as exc:
            return f"[denied] {exc}"
        tool_name = {
            "invite": "hr_send_invite",
            "offer": "hr_send_offer",
            "reject": "hr_reject_candidate",
            "shortlist": "hr_add_shortlist",
        }[action]
        await deps.audit.add(
            org_id=deps.ctx.org_id,
            user_id=deps.ctx.user_id,
            session_id=deps.ctx.session_id,
            agent_id=deps.ctx.agent_id,
            event="hr.action",
            tool_name=tool_name,
            action=action,
            target=",".join(result["candidateIds"]),
            decision="allow",
            stage="tool",
            ok=True,
            detail=json.dumps(result, ensure_ascii=False)[:600],
        )
        return (
            f"已完成{result['label']}：{', '.join(result['candidateIds'])}。"
            f"时间：{result['scheduledAt']}。操作已写入审计。"
        )

    async def hr_send_invite(candidate_ids: str, scheduled_at: str = "") -> str:
        """发送面试邀约。高风险写操作，调用前必须取得人工确认。

        Args:
            candidate_ids (str): 候选人 ID，逗号分隔；`top2` 表示匹配度前两位。
            scheduled_at (str): 面试时间，格式 YYYY-MM-DD HH:MM。
        """
        return await _hr_write("invite", candidate_ids, scheduled_at)

    async def hr_send_offer(candidate_ids: str, scheduled_at: str = "") -> str:
        """发送 Offer。高风险写操作，调用前必须取得人工确认。"""
        return await _hr_write("offer", candidate_ids, scheduled_at)

    async def hr_reject_candidate(candidate_ids: str, scheduled_at: str = "") -> str:
        """拒绝候选人。高风险写操作，调用前必须取得人工确认。"""
        return await _hr_write("reject", candidate_ids, scheduled_at)

    return [
        FunctionTool(sql_query, name="sql_query", is_read_only=True, is_concurrency_safe=True),
        FunctionTool(skill_save, name="skill_save", is_read_only=False, is_concurrency_safe=False),
        FunctionTool(hr_send_invite, name="hr_send_invite", is_read_only=False, is_concurrency_safe=False),
        FunctionTool(hr_send_offer, name="hr_send_offer", is_read_only=False, is_concurrency_safe=False),
        FunctionTool(hr_reject_candidate, name="hr_reject_candidate", is_read_only=False, is_concurrency_safe=False),
    ]


def _run_scoped_query(
    db_path: Path, org_id: str, sql: str, params: tuple[Any, ...] = ()
) -> tuple[list[str], list[tuple[Any, ...]]]:
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("ATTACH DATABASE ? AS src", (str(db_path),))
        tables = conn.execute(
            "SELECT name FROM src.sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        for (table,) in tables:
            columns = conn.execute(f'PRAGMA src.table_info("{table}")').fetchall()
            names = [col[1] for col in columns]
            if "org_id" in names:
                conn.execute(
                    f'CREATE TEMP TABLE "{table}" AS '
                    f'SELECT * FROM src."{table}" WHERE org_id = ?',
                    (org_id,),
                )
            else:
                conn.execute(f'CREATE TEMP TABLE "{table}" AS SELECT * FROM src."{table}"')
        conn.execute("DETACH DATABASE src")
        conn.execute("PRAGMA query_only = ON")
        cursor = conn.execute(sql, params)
        headers = [d[0] for d in cursor.description or []]
        rows = cursor.fetchmany(MAX_ROWS)
        return headers, rows
    finally:
        conn.close()


def _render_table(headers: list[str], rows: list[tuple[Any, ...]]) -> str:
    if not headers:
        return "查询完成，没有返回列。"
    if not rows:
        return f"查询完成，但没有数据（列：{', '.join(headers)}）。"
    rendered: list[str] = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    for row in rows:
        cells = []
        for value in row:
            text = "" if value is None else str(value)
            text = text.replace("|", "\\|").replace("\n", " ")
            if len(text) > MAX_CELL:
                text = text[:MAX_CELL] + "…"
            cells.append(text)
        rendered.append("| " + " | ".join(cells) + " |")
    body = "\n".join(rendered)
    suffix = f"\n\n（最多展示 {MAX_ROWS} 行）" if len(rows) >= MAX_ROWS else ""
    output = body + suffix
    return output[:MAX_OUTPUT]