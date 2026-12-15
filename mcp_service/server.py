"""内置业务 MCP 服务端。

独立进程运行，通过 Streamable HTTP 暴露只读业务查询。租户身份来自
`X-Org-Id` 请求头，由平台侧 MCP 客户端在每轮注入，模型无法篡改。
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations
from starlette.requests import Request
from starlette.responses import JSONResponse

from app import hr_service
from app.tools.enterprise import _render_table, _run_scoped_query

SERVER_VERSION = "1.0.0"
_STARTED_AT = time.time()
_ORDER_ID = re.compile(r"^[A-Za-z0-9-]{1,32}$")


def _business_db() -> Path:
    return Path(os.environ.get("BUSINESS_DB_PATH", "data/business.db")).resolve()


def _headers(ctx: Context) -> dict[str, str]:
    return {str(k).lower(): str(v) for k, v in (ctx.headers or {}).items()}


def _tenant(ctx: Context) -> str:
    org = _headers(ctx).get("x-org-id", "")
    if not org:
        raise PermissionError("缺少 X-Org-Id：内置 MCP 只接受带租户上下文的服务调用")
    return org


def _query(org: str, sql: str, params: tuple[Any, ...] = ()) -> str:
    headers, rows = _run_scoped_query(_business_db(), org, sql, params)
    return f"租户：{org}\n\n" + _render_table(headers, rows)


def _literal(value: str) -> str:
    return value.replace("'", "''")[:80]


server = MCPServer(
    "builtin-business-tools",
    version=SERVER_VERSION,
    instructions="通用与垂直行业租户的业务数据只读查询。所有调用都带 X-Org-Id。",
)


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="按订单状态汇总当前租户的单量与金额")
def order_summary(ctx: Context) -> str:
    try:
        org = _tenant(ctx)
    except PermissionError as exc:
        return f"[denied] {exc}"
    return _query(
        org,
        "SELECT status, COUNT(*) AS count, SUM(amount) AS amount "
        "FROM orders GROUP BY status ORDER BY count DESC",
    )


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="列出当前租户最近的订单")
def recent_orders(limit: int = 5, ctx: Context | None = None) -> str:
    if ctx is None:
        return "[error] missing context"
    try:
        org = _tenant(ctx)
    except PermissionError as exc:
        return f"[denied] {exc}"
    safe_limit = max(1, min(int(limit), 20))
    return _query(
        org,
        "SELECT order_id, customer_id, status, amount, created_at FROM orders "
        f"ORDER BY created_at DESC LIMIT {safe_limit}",
    )


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="按订单号查询当前租户的订单详情")
def order_detail(order_id: str, ctx: Context | None = None) -> str:
    if ctx is None:
        return "[error] missing context"
    if not _ORDER_ID.match(order_id or ""):
        return "[denied] 订单号格式不合法"
    try:
        org = _tenant(ctx)
    except PermissionError as exc:
        return f"[denied] {exc}"
    return _query(
        org,
        "SELECT order_id, customer_id, status, amount, currency, created_at "
        f"FROM orders WHERE order_id = '{_literal(order_id)}'",
    )


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="按客户名称或客户号模糊查询当前租户的客户")
def customer_lookup(query: str, ctx: Context | None = None) -> str:
    if ctx is None:
        return "[error] missing context"
    if not query or len(query) > 40:
        return "[denied] 查询词为空或过长"
    try:
        org = _tenant(ctx)
    except PermissionError as exc:
        return f"[denied] {exc}"
    like = _literal(query)
    return _query(
        org,
        "SELECT customer_id, name, tier FROM customers "
        f"WHERE customer_id LIKE '%{like}%' OR name LIKE '%{like}%' LIMIT 10",
    )


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="按部门汇总当前租户的费用单据")
def expense_summary(ctx: Context | None = None) -> str:
    if ctx is None:
        return "[error] missing context"
    try:
        org = _tenant(ctx)
    except PermissionError as exc:
        return f"[denied] {exc}"
    return _query(
        org,
        "SELECT customer_id AS department, status, COUNT(*) AS count, SUM(amount) AS amount "
        "FROM orders GROUP BY customer_id, status ORDER BY amount DESC",
    )


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="按岗位汇总当前租户的候选人进展")
def candidate_summary(ctx: Context | None = None) -> str:
    if ctx is None:
        return "[error] missing context"
    try:
        org = _tenant(ctx)
    except PermissionError as exc:
        return f"[denied] {exc}"
    return _query(
        org,
        "SELECT j.title AS position, r.status, COUNT(*) AS count "
        "FROM resumes r JOIN job_descriptions j ON j.org_id = r.org_id AND j.job_id = r.job_id "
        "WHERE r.org_id = ? GROUP BY j.title, r.status ORDER BY count DESC",
        (org,),
    )


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="岗位库：列出当前租户的招聘 JD")
def hr_job_library(ctx: Context | None = None) -> str:
    if ctx is None:
        return "[error] missing context"
    try:
        org = _tenant(ctx)
    except PermissionError as exc:
        return f"[denied] {exc}"
    return _query(
        org,
        "SELECT job_id, title, department, level, headcount, owner, status "
        "FROM job_descriptions WHERE org_id = ? ORDER BY created_at DESC",
        (org,),
    )


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="简历库：列出岗位收集到的简历")
def hr_resume_library(job_title: str = "", ctx: Context | None = None) -> str:
    if ctx is None:
        return "[error] missing context"
    try:
        org = _tenant(ctx)
    except PermissionError as exc:
        return f"[denied] {exc}"
    like = _literal(job_title)
    where = "WHERE r.org_id = ?"
    params: tuple[Any, ...] = (org,)
    if like:
        where += " AND j.title LIKE ?"
        params += (f"%{like}%",)
    sql = (
        "SELECT r.resume_id, r.name, j.title AS job_title, r.years, r.education, "
        "r.current_company, r.skills, r.status FROM resumes r "
        "JOIN job_descriptions j ON j.org_id = r.org_id AND j.job_id = r.job_id "
        f"{where} ORDER BY r.submitted_at DESC LIMIT 20"
    )
    headers, rows = _run_scoped_query(_business_db(), org, sql, params)
    return f"租户：{org}\n\n" + _render_table(headers, rows)


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="按 JD 匹配度筛选简历并输出评分表与依据")
def hr_resume_match(job_title: str = "", limit: int = 10, ctx: Context | None = None) -> str:
    if ctx is None:
        return "[error] missing context"
    try:
        org = _tenant(ctx)
    except PermissionError as exc:
        return f"[denied] {exc}"
    return hr_service.resume_match_table(_business_db(), org, job_title, limit)


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="查看候选人详情、匹配风险与面试反馈")
def hr_candidate_detail(resume_id: str, ctx: Context | None = None) -> str:
    if ctx is None:
        return "[error] missing context"
    try:
        org = _tenant(ctx)
    except PermissionError as exc:
        return f"[denied] {exc}"
    record = hr_service.candidate_detail(_business_db(), org, resume_id)
    if record is None:
        return "没有找到该候选人。"
    return json.dumps(
        {
            "resumeId": record["resume_id"],
            "name": record["name"],
            "jobTitle": record.get("job_title"),
            "years": record["years"],
            "education": record["education"],
            "currentCompany": record["current_company"],
            "skills": record["skills"],
            "matchScore": record["match_score"],
            "matchBasis": record["match_basis"],
            "matchRisk": record["match_risk"],
            "feedback": record["feedback"],
        },
        ensure_ascii=False,
        indent=2,
    )


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="面试反馈汇总")
def hr_interview_feedback(ctx: Context | None = None) -> str:
    if ctx is None:
        return "[error] missing context"
    try:
        org = _tenant(ctx)
    except PermissionError as exc:
        return f"[denied] {exc}"
    return _query(
        org,
        "SELECT f.resume_id, r.name AS candidate_name, f.interviewer, f.score, "
        "f.recommendation, f.notes FROM interview_feedback f "
        "JOIN resumes r ON r.org_id = f.org_id AND r.resume_id = f.resume_id "
        "WHERE f.org_id = ? ORDER BY f.created_at DESC LIMIT 20",
        (org,),
    )


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="入职待办与负责人")
def hr_onboarding_tasks(ctx: Context | None = None) -> str:
    if ctx is None:
        return "[error] missing context"
    try:
        org = _tenant(ctx)
    except PermissionError as exc:
        return f"[denied] {exc}"
    return _query(
        org,
        "SELECT task_id, employee_name, task, owner, due_at, status "
        "FROM onboarding_tasks WHERE org_id = ? ORDER BY due_at, task_id LIMIT 20",
        (org,),
    )


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="员工手册与面试评价口径")
def hr_employee_handbook(ctx: Context | None = None) -> str:
    if ctx is None:
        return "[error] missing context"
    try:
        _tenant(ctx)
    except PermissionError as exc:
        return f"[denied] {exc}"
    return (
        "# 员工手册（HR 共享服务节选）\n\n"
        "- 候选人信息最小化使用，仅展示岗位、阶段与评分依据。\n"
        "- 邀约、Offer、拒绝属于高风险写操作，必须人工确认。\n"
        "- 面试反馈按专业能力、协作能力、岗位匹配三个维度记录，必须附证据。\n"
        "- 入职材料齐全后方可开启系统权限，证件信息不进入 Agent 回答。\n"
    )


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="按岗位生成 JD 草稿")
def hr_generate_jd(job_title: str = "产品经理", ctx: Context | None = None) -> str:
    if ctx is None:
        return "[error] missing context"
    try:
        _tenant(ctx)
    except PermissionError as exc:
        return f"[denied] {exc}"
    return hr_service.generate_jd(job_title)


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="为筛选出的候选人生成面试邀约邮件草稿")
def hr_invite_draft(candidate_ids: str = "top2", scheduled_at: str = "", ctx: Context | None = None) -> str:
    if ctx is None:
        return "[error] missing context"
    try:
        org = _tenant(ctx)
    except PermissionError as exc:
        return f"[denied] {exc}"
    return hr_service.invite_draft(_business_db(), org, candidate_ids, scheduled_at)


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="面试日程与风险提示")
def hr_interview_schedule(ctx: Context | None = None) -> str:
    if ctx is None:
        return "[error] missing context"
    try:
        org = _tenant(ctx)
    except PermissionError as exc:
        return f"[denied] {exc}"
    return _query(
        org,
        "SELECT i.interview_id, r.name AS candidate_name, i.scheduled_at, i.interviewer, "
        "i.status, i.risk FROM interviews i "
        "LEFT JOIN resumes r ON r.org_id = i.org_id AND r.resume_id = i.resume_id "
        "WHERE i.org_id = ? ORDER BY i.scheduled_at LIMIT 20",
        (org,),
    )


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="候选人背景调查状态")
def hr_background_check(ctx: Context | None = None) -> str:
    if ctx is None:
        return "[error] missing context"
    try:
        org = _tenant(ctx)
    except PermissionError as exc:
        return f"[denied] {exc}"
    return _query(
        org,
        "SELECT b.check_id, r.name AS candidate_name, b.vendor, b.status, b.risk, b.result "
        "FROM background_checks b LEFT JOIN resumes r ON r.org_id = b.org_id AND r.resume_id = b.resume_id "
        "WHERE b.org_id = ? ORDER BY b.created_at DESC LIMIT 20",
        (org,),
    )


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="人才库：进入清单或 Offer 阶段的候选人")
def hr_talent_pool(ctx: Context | None = None) -> str:
    if ctx is None:
        return "[error] missing context"
    try:
        org = _tenant(ctx)
    except PermissionError as exc:
        return f"[denied] {exc}"
    return _query(
        org,
        "SELECT resume_id, name, current_company, years, status FROM resumes "
        "WHERE org_id = ? AND status IN ('shortlisted','interview_invited','offer_sent','hired') "
        "ORDER BY updated_at DESC LIMIT 20",
        (org,),
    )


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="HR 图文知识库文档清单")
def hr_document_library(ctx: Context | None = None) -> str:
    if ctx is None:
        return "[error] missing context"
    try:
        org = _tenant(ctx)
    except PermissionError as exc:
        return f"[denied] {exc}"
    return _query(
        org,
        "SELECT doc_id, title, kind, chunk_count, image_count, updated_at "
        "FROM hr_documents WHERE org_id = ? ORDER BY updated_at DESC LIMIT 20",
        (org,),
    )


@server.tool(annotations=ToolAnnotations(read_only_hint=True), description="内置 MCP 服务自身的运行状态")
def service_health(ctx: Context | None = None) -> str:
    headers = _headers(ctx) if ctx else {}
    db = _business_db()
    db_ok = db.exists()
    if db_ok:
        try:
            conn = sqlite3.connect(db)
            conn.execute("SELECT 1 FROM orders LIMIT 1").fetchone()
            conn.close()
        except Exception:
            db_ok = False
    return json.dumps(
        {
            "service": "builtin-business-tools",
            "version": SERVER_VERSION,
            "uptimeSeconds": round(time.time() - _STARTED_AT, 1),
            "org": headers.get("x-org-id", ""),
            "businessDb": str(db),
            "businessDbReady": db_ok,
            "tools": [
                "order_summary",
                "recent_orders",
                "order_detail",
                "customer_lookup",
                "expense_summary",
                "candidate_summary",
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
                "service_health",
            ],
        },
        ensure_ascii=False,
    )


@server.custom_route("/healthz", methods=["GET"])
async def healthz(request: Request) -> JSONResponse:
    return JSONResponse(
        {
            "status": "ok",
            "service": "builtin-business-tools",
            "version": SERVER_VERSION,
            "uptimeSeconds": round(time.time() - _STARTED_AT, 1),
            "tools": 20,
        }
    )