"""Harness 运行时：一轮 Agent 对话的完整链路。

单轮主流程：HTTP 请求 → 解析 TenantContext → 租户限流 / 会话锁 → 加载 AgentState
→ 构建 Agent/Toolkit（内置工具 + 企业工具 + MCP + 技能）→ reply_stream 推进 ReAct
并转成 SSE 事件 → 命中权限 ASK 时挂起、写审批单 → 审批通过后从挂起点恢复执行
→ 本轮结束把 AgentState 与会话元数据落盘。

职责边界刻意划得很窄。ReAct 循环、上下文压缩、权限引擎、工具执行和 HITL 挂起
都归 AgentScope。这一层只负责平台必须自己管的部分：租户寻址、状态读写、规则
编译、审批记录、审计日志，以及控制台消费的类型化事件流。
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import traceback
from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone
from typing import Any

from agentscope.agent import Agent, ContextConfig, InjectionConfig, ReActConfig
from agentscope.event import (
    ConfirmResult,
    ExceedMaxItersEvent,
    HintBlockEvent,
    ModelCallEndEvent,
    ReplyEndEvent,
    ReplyStartEvent,
    RequireUserConfirmEvent,
    TextBlockDeltaEvent,
    TextBlockEndEvent,
    ThinkingBlockDeltaEvent,
    ToolCallEndEvent,
    ToolCallStartEvent,
    ToolResultEndEvent,
    ToolResultStartEvent,
    ToolResultTextDeltaEvent,
    UserConfirmResultEvent,
)
from agentscope.mcp import MCPClient
from agentscope.message import Msg, ToolCallBlock, ToolResultBlock, UserMsg
from agentscope.permission import PermissionBehavior, PermissionMode, PermissionRule
from agentscope.skill import LocalSkillLoader
from agentscope.state import AgentState
from agentscope.tool import Toolkit

from app.config import settings
from app.locks import SessionBusy
from app.logging_setup import bind_tenant
from app.mcp_registry import build_client, probe
from app.permission.service import PermissionService
from app.runtime.workspace import WorkspacePool
from app.store.repository import (
    ApprovalRepository,
    AuditRepository,
    McpRepository,
    SessionRepository,
    SkillRepository,
    TenantRepository,
)
from app.store.state import StateStore
from app.tenancy import TenantContext
from app.tools.enterprise import ToolDeps, build_enterprise_tools

logger = logging.getLogger("agentplatform.harness")

AGENT_NAME = "harness"


def wire(event_type: str, **payload: Any) -> dict[str, Any]:
    return {"type": event_type, "ts": datetime.now().astimezone().isoformat(timespec="milliseconds"), **payload}


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + f"\n…（已截断，原始长度 {len(text)} 字符）"


class AgentRuntime:
    def __init__(
        self,
        *,
        model: Any,
        models: Any = None,
        tenants: TenantRepository,
        permissions: PermissionService,
        skills: SkillRepository,
        approvals: ApprovalRepository,
        sessions: SessionRepository,
        audit: AuditRepository,
        mcp: McpRepository,
        locks: Any = None,
        usage: Any = None,
        notifier: Any = None,
        memory: Any = None,
        teams: Any = None,
        vector: Any = None,
        plans: Any,
        subagents: Any,
        org_settings: Any,
        state_store: StateStore,
        workspaces: WorkspacePool,
        rate_limiter: Any,
    ) -> None:
        # model 是测试注入的固定客户端；生产走 models 注册表按租户解析
        self.model = model
        self.models = models
        self.tenants = tenants
        self.permissions = permissions
        self.skills = skills
        self.approvals = approvals
        self.sessions = sessions
        self.audit = audit
        self.mcp = mcp
        self.locks = locks
        self.usage = usage
        self.notifier = notifier
        self.memory = memory
        self.teams = teams
        self.vector = vector
        self.plans = plans
        self.subagents = subagents
        self.org_settings = org_settings
        self.state_store = state_store
        self.workspaces = workspaces
        self.rate_limiter = rate_limiter
        self._locks: dict[str, asyncio.Lock] = {}

    # ------------------------------------------------------------------
    # 对外流式接口
    # ------------------------------------------------------------------
    async def stream_turn(self, ctx: TenantContext, message: str) -> AsyncIterator[dict[str, Any]]:
        message = (message or "").strip()
        if not message:
            yield wire("error", kind="bad_request", message="消息为空。")
            return
        if await self._effective_model(ctx) is None:
            yield wire(
                "error",
                kind="model_not_configured",
                message="模型未配置，无法发起对话。请先让平台管理员在「大模型」里添加并启用一个模型。",
            )
            return
        if not await self.tenants.exists(ctx.org_id, ctx.user_id):
            yield wire("error", kind="unknown_tenant", message="租户或用户不存在。")
            return
        if self.usage is not None:
            quota = await self.usage.check_quota(ctx.org_id)
            if not quota.get("allowed"):
                limit = quota["quota"]
                detail = (
                    f"本月 token 已用 {quota.get('usedTokens', 0)} / {limit.get('monthlyTokenQuota')}"
                    if quota.get("reason") == "token"
                    else f"本月费用已用 {quota.get('usedCost', 0):.4f} / {limit.get('monthlyCostQuota')}"
                )
                yield wire(
                    "error",
                    kind="quota_exceeded",
                    message=f"租户月度配额已用尽（{detail}），请联系管理员调整配额。",
                    quota=quota,
                )
                return
        decision = await self.rate_limiter.check(ctx.org_id)
        if not decision.allowed:
            yield wire(
                "error",
                kind="rate_limited",
                message=f"租户 {ctx.org_id} 达到每分钟调用上限（{decision.limit}）。",
                retryAfter=decision.reset_in,
            )
            return

        bind_tenant(ctx.org_id, ctx.user_id, ctx.session_id)
        handle = await self._acquire_session_lock(ctx)
        if handle is None:
            yield wire("error", kind="session_busy", message="该会话已有一轮对话在运行。")
            return
        try:
            ctx.ensure_dirs()
            existing = await self.sessions.get(ctx.org_id, ctx.user_id, ctx.session_id)
            await self.sessions.ensure(
                ctx.org_id, ctx.user_id, ctx.session_id, ctx.agent_id, title=_title_from(message)
            )
            if existing is None or existing["title"] in ("新会话", ""):
                await self.sessions.touch(
                    ctx.org_id, ctx.user_id, ctx.session_id, title=_title_from(message)
                )
            try:
                workspace = await self.workspaces.acquire(ctx)
                state, exists = await self._load_state(ctx, workspace)
                if state.get_awaiting_tool_calls(AGENT_NAME):
                    yield wire(
                        "error",
                        kind="session_parked",
                        message="该会话正在等待人工审批，请先处理挂起的审批再继续对话。",
                    )
                    return
                agent = await self._build_agent(ctx, workspace, state)
            except Exception as exc:
                logger.exception("failed to prepare agent")
                yield wire("error", kind="setup_failed", message=f"运行环境初始化失败：{exc}")
                return

            model_meta = await self._model_meta(ctx)
            info: dict[str, Any] = {
                "status": "completed",
                "approvalId": None,
                "replyId": None,
                "modelMeta": model_meta,
                "text": "",
                "usage": {"inputTokens": 0, "outputTokens": 0},
                "message": message,
            }
            started = time.monotonic()
            yield wire(
                "turn.start",
                orgId=ctx.org_id,
                userId=ctx.user_id,
                sessionId=ctx.session_id,
                agentId=ctx.agent_id,
                model=getattr(self.model, "model", "unknown"),
                resumed=False,
            )
            try:
                async for event in self._drive(agent, ctx, UserMsg(name=ctx.user_id, content=message), info):
                    yield event
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.error("turn failed: %s\n%s", exc, traceback.format_exc())
                info["status"] = "error"
                yield wire("error", kind="turn_failed", message=f"本轮执行失败：{exc}")
            finally:
                await self._finish(ctx, agent, info, started, message)
            yield wire(
                "turn.end",
                status=info["status"],
                replyId=info.get("replyId"),
                approvalId=info.get("approvalId"),
                durationMs=info.get("durationMs", 0),
                usage=info["usage"],
                context=info.get("context", {}),
                text=_truncate(info.get("text", ""), 8000),
            )
        finally:
            await handle.release()

    async def stream_resume(
        self,
        ctx: TenantContext,
        approval_id: str,
        decision: str,
        remember: bool,
    ) -> AsyncIterator[dict[str, Any]]:
        if await self._effective_model(ctx) is None:
            yield wire(
                "error",
                kind="model_not_configured",
                message="模型未配置，无法恢复本轮执行。",
            )
            return
        approval = await self.approvals.get(approval_id)
        if approval is None:
            yield wire("error", kind="approval_missing", message="审批记录不存在。")
            return
        if approval["orgId"] != ctx.org_id or approval["userId"] != ctx.user_id or approval["sessionId"] != ctx.session_id:
            yield wire("error", kind="approval_tenant_mismatch", message="审批记录不属于当前租户/会话。")
            return
        if approval["status"] != "pending":
            yield wire("error", kind="approval_decided", message="该审批已经处理过。")
            return
        if datetime.fromisoformat(approval["expiresAt"]) <= datetime.now(timezone.utc):
            await self.approvals.decide(approval_id, "expired", False)
            yield wire("error", kind="approval_expired", message="审批已超时，请重新发起请求。")
            return
        if decision not in ("allow", "deny"):
            yield wire("error", kind="bad_request", message="decision 只能是 allow 或 deny。")
            return

        handle = await self._acquire_session_lock(ctx)
        if handle is None:
            yield wire("error", kind="session_busy", message="该会话正忙。")
            return
        try:
            blob = await self.state_store.get(ctx.kv_namespace)
            if blob is None:
                yield wire("error", kind="state_missing", message="会话状态已丢失，无法恢复。")
                return
            try:
                workspace = await self.workspaces.acquire(ctx)
                state = AgentState.model_validate(blob)
                state.permission_context = await self.permissions.context_for(ctx.org_id, ctx.workspace)
                agent = await self._build_agent(ctx, workspace, state)
            except Exception as exc:
                logger.exception("failed to restore agent")
                yield wire("error", kind="resume_failed", message=f"恢复会话失败：{exc}")
                return

            payload_ids = {tc["id"] for tc in approval["payload"].get("toolCalls", [])}
            awaiting = [tc for tc in state.get_awaiting_tool_calls(AGENT_NAME) if tc.id in payload_ids]
            if not awaiting:
                yield wire("error", kind="nothing_awaiting", message="没有待确认的工具调用，可能已经恢复过。")
                return

            rules_to_persist: list[PermissionRule] = []
            confirm_results: list[ConfirmResult] = []
            if decision == "allow" and remember:
                for tc in approval["payload"].get("toolCalls", []):
                    for raw in tc.get("suggestedRules", []):
                        rules_to_persist.append(
                            PermissionRule(
                                tool_name=raw.get("tool_name") or raw.get("toolName") or tc["name"],
                                rule_content=raw.get("rule_content", raw.get("ruleContent")),
                                behavior=PermissionBehavior.ALLOW,
                                source="learned",
                            )
                        )
                rules_to_persist = await self._persist_learned_rules(ctx, rules_to_persist)

            for tc in awaiting:
                confirm_results.append(
                    ConfirmResult(
                        confirmed=decision == "allow",
                        tool_call=tc,
                        rules=rules_to_persist or None,
                    )
                )

            await self.approvals.decide(approval_id, decision, remember)
            yield wire(
                "approval.resolved",
                approvalId=approval_id,
                decision=decision,
                remember=remember,
                learnedRules=[self._rule_public(r) for r in rules_to_persist],
            )
            await self.audit.add(
                org_id=ctx.org_id,
                user_id=ctx.user_id,
                session_id=ctx.session_id,
                agent_id=ctx.agent_id,
                event="approval.allow" if decision == "allow" else "approval.deny",
                tool_name=",".join(tc.name for tc in awaiting)[:120],
                action="approve",
                target=approval_id,
                decision=decision,
                stage="hitl",
                ok=True,
                detail=json.dumps({"remember": remember, "mode": approval["payload"].get("mode")}, ensure_ascii=False),
            )

            info: dict[str, Any] = {
                "status": "completed",
                "approvalId": None,
                "replyId": approval["replyId"],
                "modelMeta": await self._model_meta(ctx),
                "text": "",
                "usage": {"inputTokens": 0, "outputTokens": 0},
                "message": f"approval:{approval_id}",
            }
            started = time.monotonic()
            yield wire(
                "turn.start",
                orgId=ctx.org_id,
                userId=ctx.user_id,
                sessionId=ctx.session_id,
                agentId=ctx.agent_id,
                model=getattr(self.model, "model", "unknown"),
                resumed=True,
            )
            event = UserConfirmResultEvent(reply_id=approval["replyId"], confirm_results=confirm_results)
            try:
                async for item in self._drive(agent, ctx, event, info):
                    yield item
            except Exception as exc:
                logger.error("resume failed: %s\n%s", exc, traceback.format_exc())
                info["status"] = "error"
                yield wire("error", kind="turn_failed", message=f"恢复执行失败：{exc}")
            finally:
                await self._finish(ctx, agent, info, started, info["message"])
            yield wire(
                "turn.end",
                status=info["status"],
                replyId=info.get("replyId"),
                approvalId=info.get("approvalId"),
                durationMs=info.get("durationMs", 0),
                usage=info["usage"],
                context=info.get("context", {}),
                text=_truncate(info.get("text", ""), 8000),
            )
        finally:
            await handle.release()

    # ------------------------------------------------------------------
    # Agent 构造
    # ------------------------------------------------------------------
    async def _load_state(self, ctx: TenantContext, workspace: Any) -> tuple[AgentState, bool]:
        blob = await self.state_store.get(ctx.kv_namespace)
        if blob is not None:
            try:
                state = AgentState.model_validate(blob)
                state.session_id = ctx.session_id
                state.permission_context = await self.permissions.context_for(ctx.org_id, ctx.workspace)
                return state, True
            except Exception as exc:
                logger.warning("dropping unreadable agent state for %s: %s", ctx.kv_namespace, exc)
        state = AgentState(
            session_id=ctx.session_id,
            permission_context=await self.permissions.context_for(ctx.org_id, ctx.workspace),
        )
        return state, False

    async def _build_agent(self, ctx: TenantContext, workspace: Any, state: AgentState) -> Agent:
        builtin = await workspace.list_tools()
        custom = build_enterprise_tools(
            ToolDeps(ctx=ctx, skills=self.skills, audit=self.audit, business_db=settings.business_db_path)
        )

        # 计划模式：强制只读，并把计划工具交给模型
        plan_state = await self.plans.state(ctx)
        plan_mode = bool(plan_state.get("planMode"))
        if plan_mode:
            state.permission_context.mode = PermissionMode.EXPLORE
            custom = list(custom) + await self.plans.build_tools(ctx)

        # 记忆：memory_save / memory_read / memory_search
        if self.memory is not None:
            custom = list(custom) + self.memory.build_tools(ctx)

        # 知识库检索：关键词 + 向量混合
        if self.vector is not None:
            custom = list(custom) + self.vector.build_tools(ctx)

        # 子 Agent：按租户开关挂载编排工具
        org_flags = await self.org_settings.get(ctx.org_id)
        if org_flags.get("subagentEnabled", True) and self.subagents is not None:
            await self.subagents.ensure_default_specs(ctx)
            custom = list(custom) + self.subagents.build_tools(ctx, AGENT_NAME)
            if self.teams is not None:
                self.teams.ensure_default_specs(ctx)
                custom = list(custom) + self.teams.build_tools(ctx)

        skill_dir = await self.skills.skill_dir(ctx.org_id)
        toolkit = Toolkit(
            tools=list(builtin) + custom,
            skills_or_loaders=[LocalSkillLoader(str(skill_dir), scan_subdir=True)],
            mcps=await self._mcp_clients(ctx),
        )
        max_tokens = max(8_000, settings.agent_max_context_tokens)
        trigger = min(0.9, max(0.3, settings.agent_compact_threshold / max_tokens))
        return Agent(
            name=AGENT_NAME,
            system_prompt=await self._system_prompt(ctx),
            model=await self._effective_model(ctx),
            toolkit=toolkit,
            state=state,
            offloader=workspace,
            context_config=ContextConfig(
                trigger_ratio=trigger,
                reserve_ratio=0.1,
                tool_result_limit=settings.tool_result_eviction_chars,
                compression_fallback_to_truncation=True,
            ),
            react_config=ReActConfig(max_iters=settings.agent_max_steps),
            injection_config=InjectionConfig(timezone="Asia/Shanghai", time_format="%Y-%m-%d %H:%M:%S"),
        )

    async def _mcp_clients(self, ctx: TenantContext) -> list[MCPClient]:
        """逐轮探测 MCP 服务；不可达的服务跳过，不影响本轮对话。"""
        clients: list[MCPClient] = []
        try:
            servers = await self.mcp.list(ctx.org_id)
        except Exception as exc:
            logger.warning("MCP 注册表读取失败：%s", exc)
            return clients

        for server in servers:
            if not server["enabled"]:
                continue
            # 探测/构造客户端要用解密后的认证头
            raw = await self.mcp.get_raw(ctx.org_id, server["id"]) or server
            tools, error = await probe(raw, ctx)
            if error:
                await self.mcp.update_check(ctx.org_id, server["id"], "error", [], error)
                logger.warning("MCP 服务不可达 %s: %s", server["name"], error)
                continue
            await self.mcp.update_check(ctx.org_id, server["id"], "connected", tools)
            clients.append(build_client(raw, ctx))
        return clients

    async def _system_prompt(self, ctx: TenantContext) -> str:
        agents_md = ctx.workspace / "AGENTS.md"
        persona = (
            agents_md.read_text(encoding="utf-8")
            if agents_md.exists()
            else "你是一个谨慎的企业级 Agent，遵循最小权限原则，不确定时先查证再行动。"
        )
        mode = await self.tenants.get_mode(ctx.org_id)
        plan_state = await self.plans.state(ctx)
        plan_section = self.plans.system_prompt_section(plan_state.get("plan")) if plan_state.get("planMode") else ""
        notification_section = await self._subagent_notifications(ctx)
        memory_section = self.memory.prompt_section(ctx) if self.memory is not None else ""
        return f"""{persona}

<tenant>
org_id: {ctx.org_id}
user_id: {ctx.user_id}
role: {ctx.role}
agent_id: {ctx.agent_id}
session_id: {ctx.session_id}
permission_mode: {mode}
data_scope: org_id={ctx.org_id}
</tenant>

<operating-rules>
- 所有工作区路径都在 {ctx.workspace} 下；不要尝试访问其他租户目录。
- 业务数据只能通过 sql_query 读取，工具会自动注入当前租户过滤条件，不要声称能看到其他租户的数据。
- 写文件、执行 shell、修改数据库等操作会经过权限引擎；被拒绝时如实说明，不要绕过。
- 需要人工确认时，停下来说明将要执行什么，等待审批结果。
- 完成任务后给出简短结论，关键数字要保留来源（工具名或文件路径）。
- 需要并行调研或专项审阅时，用 agent_spawn 启动子 Agent；后台任务的结果会在后续轮次以系统提醒的形式回推。
- 值得跨会话记住的事实（客户偏好、口径约定、踩过的坑）用 memory_save 写进 MEMORY.md；回忆旧事用 memory_search。
</operating-rules>{plan_section}{notification_section}{memory_section}"""

    async def _record_fact(self, ctx: TenantContext, info: dict[str, Any]) -> None:
        """把本轮写进事实流水账，供 memory_search 检索。"""
        if self.memory is None:
            return
        try:
            await self.memory.record_turn(
                ctx,
                user_message=str(info.get("message") or ""),
                assistant_text=str(info.get("text") or ""),
                tools=[],
            )
        except Exception:
            logger.exception("事实流水账写入失败（不影响本轮）")

    async def _record_usage(self, ctx: TenantContext, info: dict[str, Any]) -> None:
        """把本轮 token 用量写进用量表，金额按模型单价换算。"""
        if self.usage is None:
            return
        input_tokens = int(info.get("usage", {}).get("inputTokens", 0))
        output_tokens = int(info.get("usage", {}).get("outputTokens", 0))
        if input_tokens <= 0 and output_tokens <= 0:
            return
        model_id, model_name, price_in, price_out = info.get("modelMeta") or (None, "", 0.0, 0.0)
        try:
            await self.usage.record(
                ctx,
                model_id=model_id,
                model_name=model_name,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                price_input_per_mtok=price_in,
                price_output_per_mtok=price_out,
            )
        except Exception:
            logger.exception("用量记账失败（不影响本轮结果）")

    async def _acquire_session_lock(self, ctx: TenantContext) -> Any | None:
        """有分布式锁管理器就用它，没有则退回进程内 asyncio 锁。"""
        if self.locks is not None:
            try:
                return await self.locks.acquire(ctx.kv_namespace)
            except SessionBusy:
                return None
        lock = self._locks.setdefault(ctx.kv_namespace, asyncio.Lock())
        if lock.locked():
            return None
        await lock.acquire()
        return _LocalHandle(self, ctx.kv_namespace)

    async def _model_meta(self, ctx: TenantContext) -> tuple[Any, str, float, float]:
        """当前模型 id/名称/单价，用于用量计价；注入模型时返回空元数据。"""
        if self.model is not None or self.models is None:
            return None, "injected", 0.0, 0.0
        record = await self.models.resolve(ctx.org_id)
        if not record:
            return None, "", 0.0, 0.0
        return (
            record["id"],
            record["model"],
            float(record.get("priceInputPerMtok") or 0),
            float(record.get("priceOutputPerMtok") or 0),
        )

    async def _effective_model(self, ctx: TenantContext) -> Any | None:
        """优先用注入的固定客户端（测试），否则按租户从注册表解析。"""
        if self.model is not None:
            return self.model
        if self.models is None:
            return None
        return await self.models.client(ctx.org_id)

    async def _subagent_notifications(self, ctx: TenantContext) -> str:
        """把已完成的子 Agent 结果以系统提醒注入，实现后台终态反向推送。"""
        if self.subagents is None:
            return ""
        try:
            pending = await self.subagents.runs.pending_notifications(
                ctx.org_id, ctx.user_id, ctx.session_id
            )
        except Exception:
            return ""
        if not pending:
            return ""
        lines = ["\n\n<subagent-results>以下是后台子 Agent 已完成的结果，请据此继续："]
        for run in pending:
            summary = (run.get("result") or run.get("error") or "")[:1200]
            lines.append(f"[{run['name']} · {run['id']} · {run['status']}] {summary}")
            await self.subagents.runs.mark_notified(run["id"])
        lines.append("</subagent-results>")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # 事件泵
    # ------------------------------------------------------------------
    async def _drive(
        self,
        agent: Agent,
        ctx: TenantContext,
        inputs: Any,
        info: dict[str, Any],
    ) -> AsyncIterator[dict[str, Any]]:
        tool_names: dict[str, str] = {}
        tool_started: dict[str, float] = {}
        tool_output: dict[str, str] = {}
        text_blocks: dict[str, str] = {}
        reply_id: str | None = None

        async for item in agent.reply_stream(inputs, yield_final_msg=True):
            if isinstance(item, Msg):
                if item.get_text_content() and not info["text"]:
                    text_blocks.setdefault("final", item.get_text_content() or "")
                continue

            if isinstance(item, ReplyStartEvent):
                reply_id = item.reply_id
                info["replyId"] = reply_id
                yield wire("turn.reply.start", replyId=reply_id, sessionId=item.session_id)

            elif isinstance(item, TextBlockDeltaEvent):
                text_blocks[item.block_id] = text_blocks.get(item.block_id, "") + item.delta
                yield wire("text.delta", replyId=item.reply_id, blockId=item.block_id, delta=item.delta)

            elif isinstance(item, TextBlockEndEvent):
                if item.text and not text_blocks.get(item.block_id):
                    text_blocks[item.block_id] = item.text
                yield wire("text.end", blockId=item.block_id, text=_truncate(text_blocks.get(item.block_id, ""), 4000))

            elif isinstance(item, ThinkingBlockDeltaEvent):
                yield wire("thinking.delta", replyId=item.reply_id, blockId=item.block_id, delta=item.delta)

            elif isinstance(item, HintBlockEvent):
                hint = item.hint if isinstance(item.hint, str) else json.dumps(item.hint, ensure_ascii=False, default=str)
                if "<system-reminder>" in hint or "Runtime State" in str(item.source or ""):
                    # 运行时内部注入的状态，控制台不需要把它渲染成
                    # 用户可见的进度。
                    pass
                else:
                    yield wire("hint", text=_truncate(hint, 2000), source=item.source)

            elif isinstance(item, ToolCallStartEvent):
                tool_names[item.tool_call_id] = item.tool_call_name
                tool_started[item.tool_call_id] = time.monotonic()
                yield wire("tool.call.start", toolCallId=item.tool_call_id, name=item.tool_call_name)

            elif isinstance(item, ToolCallEndEvent):
                block = self._find_tool_call(agent, item.tool_call_id)
                target = _summarize_input(block.input if block else "")
                yield wire(
                    "tool.call.end",
                    toolCallId=item.tool_call_id,
                    name=tool_names.get(item.tool_call_id, ""),
                    input=block.input if block else "",
                    target=target,
                )

            elif isinstance(item, ToolResultStartEvent):
                tool_output[item.tool_call_id] = ""
                block = self._find_tool_call(agent, item.tool_call_id)
                name = item.tool_call_name or tool_names.get(item.tool_call_id, "") or (block.name if block else "")
                if name:
                    tool_names[item.tool_call_id] = name
                yield wire(
                    "tool.result.start",
                    toolCallId=item.tool_call_id,
                    name=name,
                    input=block.input if block else "",
                    target=_summarize_input(block.input if block else ""),
                )

            elif isinstance(item, ToolResultTextDeltaEvent):
                tool_output[item.tool_call_id] = tool_output.get(item.tool_call_id, "") + item.delta
                yield wire("tool.result.delta", toolCallId=item.tool_call_id, delta=item.delta)

            elif isinstance(item, ToolResultEndEvent):
                block = self._find_tool_call(agent, item.tool_call_id)
                name = tool_names.get(item.tool_call_id, "") or (block.name if block else "")
                output = tool_output.get(item.tool_call_id) or self._find_tool_result(agent, item.tool_call_id)
                elapsed = int((time.monotonic() - tool_started.get(item.tool_call_id, time.monotonic())) * 1000)
                yield wire(
                    "tool.result.end",
                    toolCallId=item.tool_call_id,
                    name=name,
                    state=item.state.value if hasattr(item.state, "value") else str(item.state),
                    output=_truncate(output, 6000),
                    elapsedMs=elapsed,
                )
                await self._audit_tool_result(agent, ctx, item, name, output, elapsed)
                tool_names.setdefault(item.tool_call_id, name)

            elif isinstance(item, ModelCallEndEvent):
                info["usage"]["inputTokens"] += item.input_tokens
                info["usage"]["outputTokens"] += item.output_tokens
                yield wire(
                    "model.usage",
                    replyId=item.reply_id,
                    inputTokens=item.input_tokens,
                    outputTokens=item.output_tokens,
                )

            elif isinstance(item, RequireUserConfirmEvent):
                approval_id = await self._park(agent, ctx, item, info)
                yield wire(
                    "approval.required",
                    approvalId=approval_id,
                    replyId=item.reply_id,
                    toolCalls=[
                        {
                            "id": tc.id,
                            "name": tc.name,
                            "input": tc.input,
                            "target": _summarize_input(tc.input),
                            "suggestedRules": [self._rule_public(r) for r in (tc.suggested_rules or [])],
                        }
                        for tc in item.tool_calls
                    ],
                    expiresAt=info.get("expiresAt"),
                )

            elif isinstance(item, ReplyEndEvent):
                info["finishedReason"] = item.finished_reason.value if hasattr(item.finished_reason, "value") else str(item.finished_reason)

            elif isinstance(item, ExceedMaxItersEvent):
                yield wire(
                    "error",
                    kind="max_iters",
                    message=f"Agent 达到最大推理步数（{settings.agent_max_steps}），本轮提前结束。",
                )

        info["text"] = "\n".join(v for k, v in text_blocks.items() if k != "final" and v) or text_blocks.get("final", "")
        if info["status"] == "awaiting_approval":
            # 挂起时这一轮的最终消息是 AgentScope 的占位文案
            # （"waiting for your permission"），不属于回答内容。
            info["text"] = ""

    async def _park(
        self,
        agent: Agent,
        ctx: TenantContext,
        event: RequireUserConfirmEvent,
        info: dict[str, Any],
    ) -> str:
        expires = datetime.now(timezone.utc) + timedelta(seconds=settings.approval_ttl_seconds)
        payload = {
            "replyId": event.reply_id,
            "mode": await self.tenants.get_mode(ctx.org_id),
            "toolCalls": [
                {
                    "id": tc.id,
                    "name": tc.name,
                    "input": tc.input,
                    "target": _summarize_input(tc.input),
                    "suggestedRules": [self._rule_public(r) for r in (tc.suggested_rules or [])],
                }
                for tc in event.tool_calls
            ],
        }
        approval_id = await self.approvals.create(
            org_id=ctx.org_id,
            user_id=ctx.user_id,
            session_id=ctx.session_id,
            agent_id=ctx.agent_id,
            reply_id=event.reply_id,
            payload=payload,
            expires_at=expires.isoformat(),
        )
        info["status"] = "awaiting_approval"
        info["approvalId"] = approval_id
        info["expiresAt"] = expires.isoformat()
        if self.notifier is not None:
            # 通知放后台，不阻塞审批挂起
            self.notifier.approval_required_background(
                org_id=ctx.org_id,
                user_id=ctx.user_id,
                session_id=ctx.session_id,
                approval={
                    "id": approval_id,
                    "replyId": event.reply_id,
                    "expiresAt": expires.isoformat(),
                    "payload": payload,
                },
            )
        await self.audit.add(
            org_id=ctx.org_id,
            user_id=ctx.user_id,
            session_id=ctx.session_id,
            agent_id=ctx.agent_id,
            event="permission.ask",
            tool_name=",".join(tc.name for tc in event.tool_calls)[:120],
            action="confirm",
            target=approval_id,
            decision="ask",
            stage="engine",
            ok=None,
            detail=json.dumps(payload, ensure_ascii=False)[: settings.audit_payload_preview_chars * 4],
        )
        return approval_id

    async def _finish(
        self,
        ctx: TenantContext,
        agent: Agent,
        info: dict[str, Any],
        started: float,
        message: str,
    ) -> None:
        status = info["status"]
        text = info.get("text") or ""
        try:
            blob = agent.state.model_dump(mode="json")
            await self.state_store.put(ctx.kv_namespace, blob)
        except Exception:
            logger.exception("failed to persist agent state")
        try:
            if status == "awaiting_approval":
                await self.sessions.touch(
                    ctx.org_id, ctx.user_id, ctx.session_id,
                    status="awaiting_approval",
                    preview=text[:200] if text else "等待人工审批",
                )
            else:
                await self.sessions.touch(
                    ctx.org_id, ctx.user_id, ctx.session_id,
                    status="idle" if status == "completed" else "error",
                    preview=text[:200] if text else message[:200],
                )
        except Exception:
            logger.exception("failed to update session metadata")

        context_metrics = {"messages": len(agent.state.context), "approxTokens": 0, "maxTokens": settings.agent_max_context_tokens, "compacted": bool(agent.state.summary)}
        try:
            context_metrics["approxTokens"] = await agent.model.count_tokens(agent.state.context)
        except Exception:
            pass
        duration = int((time.monotonic() - started) * 1000)
        info["durationMs"] = duration
        info["context"] = context_metrics
        await self._record_usage(ctx, info)
        await self._record_fact(ctx, info)
        await self.audit.add(
            org_id=ctx.org_id,
            user_id=ctx.user_id,
            session_id=ctx.session_id,
            agent_id=ctx.agent_id,
            event="turn.end",
            decision="",
            ok=status == "completed",
            elapsed_ms=duration,
            detail=json.dumps({"status": status, "usage": info["usage"], "messages": context_metrics["messages"]}, ensure_ascii=False),
        )

    async def _audit_tool_result(
        self,
        agent: Agent,
        ctx: TenantContext,
        event: ToolResultEndEvent,
        name: str,
        output: str,
        elapsed: int,
    ) -> None:
        block = self._find_tool_call(agent, event.tool_call_id)
        state = event.state.value if hasattr(event.state, "value") else str(event.state)
        denied = state == "denied"
        await self.audit.add(
            org_id=ctx.org_id,
            user_id=ctx.user_id,
            session_id=ctx.session_id,
            agent_id=ctx.agent_id,
            event="permission.deny" if denied else "tool.result",
            tool_name=name,
            action="execute",
            target=_summarize_input(block.input if block else ""),
            decision="deny" if denied else "allow",
            stage="engine" if denied else "tool",
            ok=state == "success",
            elapsed_ms=elapsed,
            detail=_truncate(output, settings.audit_payload_preview_chars),
        )

    async def _persist_learned_rules(
        self, ctx: TenantContext, rules: list[PermissionRule]
    ) -> list[PermissionRule]:
        existing = await self.permissions.rules.list(ctx.org_id)
        seen = {(r.tool_name, r.rule_content or "", r.behavior) for r in existing}
        persisted: list[PermissionRule] = []
        for rule in rules:
            key = (rule.tool_name, rule.rule_content or "", rule.behavior.value)
            if key in seen:
                persisted.append(rule)
                continue
            await self.permissions.add_rule(
                org_id=ctx.org_id,
                tool_name=rule.tool_name,
                rule_content=rule.rule_content,
                behavior=rule.behavior.value,
                note="用户在审批中记住的规则",
                created_by=ctx.user_id,
                source="learned",
            )
            seen.add(key)
            persisted.append(rule)
        return persisted

    # ------------------------------------------------------------------
    # 辅助函数
    # ------------------------------------------------------------------
    @staticmethod
    def _find_tool_call(agent: Agent, tool_call_id: str) -> ToolCallBlock | None:
        for msg in reversed(agent.state.context):
            for block in msg.get_content_blocks("tool_call"):
                if isinstance(block, ToolCallBlock) and block.id == tool_call_id:
                    return block
        return None

    @staticmethod
    def _find_tool_result(agent: Agent, tool_call_id: str) -> str:
        for msg in reversed(agent.state.context):
            for block in msg.get_content_blocks("tool_result"):
                if isinstance(block, ToolResultBlock) and block.id == tool_call_id:
                    output = block.output
                    if isinstance(output, list):
                        return "\n".join(getattr(b, "text", str(b)) for b in output)
                    return str(output or "")
        return ""

    @staticmethod
    def _rule_public(rule: PermissionRule) -> dict[str, Any]:
        behavior = rule.behavior.value if hasattr(rule.behavior, "value") else str(rule.behavior)
        return {
            "toolName": rule.tool_name,
            "ruleContent": rule.rule_content,
            "behavior": behavior,
            "source": rule.source,
        }


class _LocalHandle:
    """进程内锁的句柄，接口与 LockHandle 对齐。"""

    def __init__(self, runtime: "AgentRuntime", key: str) -> None:
        self._runtime = runtime
        self._key = key

    async def release(self) -> None:
        lock = self._runtime._locks.get(self._key)
        if lock is not None and lock.locked():
            lock.release()


def _title_from(message: str) -> str:
    line = message.strip().splitlines()[0] if message.strip() else "新会话"
    return line[:40]


def _summarize_input(raw: str) -> str:
    if not raw:
        return ""
    try:
        parsed = json.loads(raw)
    except Exception:
        return _truncate(raw, 160)
    for key in ("file_path", "path", "command", "sql", "url", "name"):
        if isinstance(parsed, dict) and parsed.get(key):
            return _truncate(str(parsed[key]), 160)
    return _truncate(json.dumps(parsed, ensure_ascii=False), 160)