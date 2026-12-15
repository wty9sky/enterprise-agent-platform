"""子 Agent 编排。

规格来自工作区的 Markdown（`workspace/subagents/*.md`），运行时按需装配一个
独立的 Agent：独立工作区、独立 AgentState、独立技能目录，权限继承父级但在
无人值守场景下降级为 DONT_ASK（写操作只允许落在子 Agent 自己的工作区）。

三种用法：
- 前台：`agent_spawn` 同步等待子 Agent 完成并返回摘要，父 Agent 立刻用结果继续推理；
- 后台：`agent_spawn(background=true)` 立即返回 id，子 Agent 在后台跑；
  完成后写入 `plat_subagents`，父 Agent 下一轮通过 system-reminder 收到结果；
- 续聊：`agent_send` 复用同一个子 Agent 的状态继续对话。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml
from agentscope.agent import Agent, ContextConfig, InjectionConfig, ReActConfig
from agentscope.message import UserMsg
from agentscope.permission import PermissionContext, PermissionMode
from agentscope.skill import LocalSkillLoader
from agentscope.state import AgentState
from agentscope.tool import FunctionTool, Toolkit
from agentscope.workspace import LocalWorkspace

from app.config import settings
from app.store.repository import SubagentRepository
from app.store.state import StateStore
from app.tenancy import TenantContext
from app.tools.enterprise import ToolDeps, build_enterprise_tools

logger = logging.getLogger("agentplatform.subagents")

_NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")

DEFAULT_SPECS: dict[str, dict[str, Any]] = {
    "researcher": {
        "description": "只读调研：查业务库、查知识库，输出结构化发现",
        "read_only": True,
        "max_iters": 6,
        "body": (
            "你是调研子 Agent。只做只读查询：sql_query、MCP 业务工具、知识库检索。\n"
            "输出结构：结论 / 依据（含数字与来源） / 未确认项。不要写文件、不要执行 shell。\n"
        ),
    },
    "writer": {
        "description": "写作与落盘：把结论整理成 Markdown 文件写入自己的工作区",
        "read_only": False,
        "max_iters": 8,
        "body": (
            "你是写作子 Agent。可以把 Markdown 报告写进自己的工作区（reports/ 目录）。\n"
            "输出结构：文件路径 / 摘要 / 需要人工补充的点。\n"
        ),
    },
    "reviewer": {
        "description": "审阅与挑错：只读检查父 Agent 的产出，给出具体问题清单",
        "read_only": True,
        "max_iters": 6,
        "body": (
            "你是审阅子 Agent。只读，不修改任何文件。逐条列出问题：位置 / 问题 / 建议改法。\n"
            "没有问题就明确说“未发现问题”，不要编造。\n"
        ),
    },
    "hr-screener": {
        "description": "HR 筛选专员：按 JD 匹配度整理候选人短名单",
        "read_only": True,
        "max_iters": 6,
        "body": (
            "你是 HR 筛选子 Agent。只读取岗位库、简历库与知识库，按匹配度百分比排序。\n"
            "输出：候选人 / 匹配度 / 命中能力 / 缺失风险 / 建议动作。不得发送邀约或拒绝候选人。\n"
        ),
    },
    "hr-evaluator": {
        "description": "HR 评价专员：结合面试反馈与背调给出评价",
        "read_only": True,
        "max_iters": 6,
        "body": (
            "你是 HR 评价子 Agent。只读分析面试反馈、背景调查与知识库规则。\n"
            "输出：候选人画像 / 证据 / 风险 / 是否进入下一轮。所有结论必须可追溯。\n"
        ),
    },
    "hr-reviewer": {
        "description": "HR 复核专员：检查短名单、评价与高风险动作合规性",
        "read_only": True,
        "max_iters": 6,
        "body": (
            "你是 HR 复核子 Agent。只读检查筛选与评价结果是否遗漏关键风险。\n"
            "输出：发现的问题 / 需要补充的证据 / 是否允许进入人工审批。不得直接执行写操作。\n"
        ),
    },
}


@dataclass(slots=True)
class SubagentSpec:
    name: str
    description: str
    body: str
    read_only: bool = True
    max_iters: int = 6
    tools_allow: list[str] = field(default_factory=list)


@dataclass(slots=True)
class SubagentResult:
    subagent_id: str
    name: str
    status: str
    text: str
    tool_calls: list[dict[str, Any]]
    elapsed_ms: int


class SubagentService:
    """负责规格读取、子 Agent 构建与运行。"""

    def __init__(
        self,
        *,
        model: Any = None,
        models: Any = None,
        state_store: StateStore,
        runs: SubagentRepository,
        skills: Any,
        audit: Any,
        permissions: Any,
    ) -> None:
        # model 为测试注入；models 为生产用的注册表，按租户解析
        self.model = model
        self.models = models
        self.state_store = state_store
        self.runs = runs
        self.skills = skills
        self.audit = audit
        self.permissions = permissions
        self._tasks: dict[str, asyncio.Task[Any]] = {}

    # ---- 规格 ----------------------------------------------------------
    def specs_dir(self, ctx: TenantContext) -> Path:
        return ctx.workspace / "subagents"

    async def ensure_default_specs(self, ctx: TenantContext) -> None:
        """首次使用时写入三个内置规格，之后以磁盘文件为准。"""
        root = self.specs_dir(ctx)
        root.mkdir(parents=True, exist_ok=True)
        for name, spec in DEFAULT_SPECS.items():
            path = root / f"{name}.md"
            if path.exists():
                continue
            front = {"name": name, "description": spec["description"], "read_only": spec["read_only"], "max_iters": spec["max_iters"]}
            path.write_text(
                "---\n" + yaml.safe_dump(front, allow_unicode=True, sort_keys=False) + "---\n\n" + spec["body"],
                encoding="utf-8",
            )

    def list_specs(self, ctx: TenantContext) -> list[SubagentSpec]:
        root = self.specs_dir(ctx)
        specs: list[SubagentSpec] = []
        if not root.exists():
            return specs
        for path in sorted(root.glob("*.md")):
            spec = _parse_spec(path)
            if spec is not None:
                specs.append(spec)
        return specs

    def get_spec(self, ctx: TenantContext, name: str) -> SubagentSpec | None:
        for spec in self.list_specs(ctx):
            if spec.name == name:
                return spec
        return None

    # ---- 工具 ----------------------------------------------------------
    def build_tools(self, ctx: TenantContext, parent_agent: str) -> list[FunctionTool]:
        """把 spawn/send/status/list 暴露成父 Agent 的工具。"""

        async def agent_list() -> str:
            """列出当前租户可用的子 Agent 规格与最近运行状态。"""
            specs = self.list_specs(ctx)
            runs = await self.runs.list(ctx.org_id, ctx.user_id, ctx.session_id)
            spec_lines = [f"- {s.name}：{s.description}（{'只读' if s.read_only else '可写'}，最多 {s.max_iters} 步）" for s in specs]
            run_lines = [
                f"- {r['id']} · {r['name']} · {r['status']} · {r['task'][:40]}"
                for r in runs[:10]
            ]
            return (
                "可用子 Agent：\n" + ("\n".join(spec_lines) or "（无）") +
                "\n\n最近运行：\n" + ("\n".join(run_lines) or "（无）")
            )

        async def agent_spawn(name: str, task: str, background: bool = False) -> str:
            """启动一个子 Agent 执行任务。

            Args:
                name: 规格名，例如 researcher / writer / reviewer。
                task: 交给子 Agent 的完整任务描述，要自包含。
                background: true 时立即返回，子 Agent 在后台运行，结果下一轮回推。
            """
            spec = self.get_spec(ctx, name)
            if spec is None:
                return f"[error] 未找到子 Agent 规格 `{name}`，可先调用 agent_list 查看。"
            if background:
                run = await self.spawn_background(ctx, spec, task, parent_agent)
                return f"已在后台启动子 Agent {spec.name}，运行 id：{run['id']}。完成后结果会在下一轮回推。"
            result = await self._run_blocking(ctx, spec, task, parent_agent)
            return _format_result(result)

        async def agent_send(subagent_id: str, message: str) -> str:
            """给已存在的子 Agent 追加一轮对话，复用它的状态。"""
            run = await self.runs.get(subagent_id)
            if run is None or run["sessionId"] != ctx.session_id:
                return "[error] 找不到该子 Agent 运行记录。"
            spec = self.get_spec(ctx, run["name"])
            if spec is None:
                return f"[error] 子 Agent 规格 `{run['name']}` 已不存在。"
            result = await self._run_blocking(ctx, spec, message, parent_agent, subagent_id=subagent_id)
            return _format_result(result)

        async def agent_status(subagent_id: str) -> str:
            """查询子 Agent 运行状态与结果。"""
            run = await self.runs.get(subagent_id)
            if run is None:
                return "[error] 找不到该运行记录。"
            return json.dumps(run, ensure_ascii=False)[:6000]

        # 编排工具对父 Agent 是“只读”的：它们只负责启动/查询子 Agent，
        # 真正的写操作发生在子 Agent 自己的权限上下文里（无人值守，DONT_ASK）。
        # 这样在 EXPLORE 模式下也能委派调研任务，而不会因此获得写权限。
        return [
            FunctionTool(agent_list, name="agent_list", is_read_only=True),
            FunctionTool(agent_spawn, name="agent_spawn", is_read_only=True, is_concurrency_safe=False),
            FunctionTool(agent_send, name="agent_send", is_read_only=True, is_concurrency_safe=False),
            FunctionTool(agent_status, name="agent_status", is_read_only=True),
        ]

    # ---- 运行 ----------------------------------------------------------
    async def _start(
        self,
        ctx: TenantContext,
        spec: SubagentSpec,
        task: str,
        parent_agent: str,
    ) -> dict[str, Any]:
        """创建一条运行记录；后台任务与前台调用都从这里起步。"""
        sid = f"sub-{uuid4().hex[:10]}"
        run = await self.runs.create(
            subagent_id=sid,
            org_id=ctx.org_id,
            user_id=ctx.user_id,
            session_id=ctx.session_id,
            parent_reply_id="",
            name=spec.name,
            task=task,
        )
        return run

    async def _run_blocking(
        self,
        ctx: TenantContext,
        spec: SubagentSpec,
        task: str,
        parent_agent: str,
        *,
        subagent_id: str | None = None,
    ) -> SubagentResult:
        if subagent_id:
            await self.runs.mark_running(subagent_id, task)
            run = await self.runs.get(subagent_id) or {}
        else:
            run = await self._start(ctx, spec, task, parent_agent)
        return await self._execute(ctx, spec, run["id"], task, parent_agent)

    async def spawn_background(
        self, ctx: TenantContext, spec: SubagentSpec, task: str, parent_agent: str
    ) -> dict[str, Any]:
        """供工具层调用：建记录 + 起后台任务。"""
        run = await self._start(ctx, spec, task, parent_agent)
        task_obj = asyncio.create_task(
            self._execute(ctx, spec, run["id"], task, parent_agent),
            name=f"subagent-{run['id']}",
        )
        self._tasks[run["id"]] = task_obj
        task_obj.add_done_callback(lambda _: self._tasks.pop(run["id"], None))
        return run

    async def _execute(
        self,
        ctx: TenantContext,
        spec: SubagentSpec,
        subagent_id: str,
        task: str,
        parent_agent: str,
    ) -> SubagentResult:
        started = time.monotonic()
        # 子 Agent 固定用本地工作区（路径 jail），不跟随父级的 Docker 后端：
        # 子任务是短生命周期的只读/写作，容器化收益低而冷启动成本高。
        child_dir = ctx.agent_workspace / "subagents" / subagent_id
        child_dir.mkdir(parents=True, exist_ok=True)
        state_key = f"{ctx.kv_namespace}:sub:{subagent_id}"
        workspace = LocalWorkspace(workdir=str(child_dir), workspace_id=f"{ctx.agent_id}:{subagent_id}")
        try:
            await workspace.initialize()
            blob = await self.state_store.get(state_key)
            state = AgentState.model_validate(blob) if blob else AgentState(session_id=subagent_id)
            state.permission_context = await self._permission_context(ctx, spec)
            toolkit = await self._build_toolkit(ctx, spec, workspace)
            child_model = self.model
            if child_model is None and self.models is not None:
                child_model = await self.models.client(ctx.org_id)
            if child_model is None:
                raise RuntimeError("没有可用模型，子 Agent 无法运行")
            agent = Agent(
                name=f"{spec.name}-{subagent_id[-4:]}",
                system_prompt=self._system_prompt(ctx, spec),
                model=child_model,
                toolkit=toolkit,
                state=state,
                offloader=workspace,
                context_config=ContextConfig(
                    trigger_ratio=0.75,
                    tool_result_limit=settings.tool_result_eviction_chars,
                ),
                react_config=ReActConfig(max_iters=spec.max_iters),
                injection_config=InjectionConfig(timezone="Asia/Shanghai"),
            )
            final = await asyncio.wait_for(
                agent.reply(UserMsg(name=ctx.user_id, content=task)),
                timeout=settings.subagent_timeout_seconds,
            )
            text = final.get_text_content() or ""
            tool_calls = _summarize_tool_calls(state)
            await self.state_store.put(state_key, agent.state.model_dump(mode="json"))
            await self.runs.finish(subagent_id, "done", text)
            await self._audit(ctx, spec, subagent_id, "done", text)
            return SubagentResult(
                subagent_id=subagent_id,
                name=spec.name,
                status="done",
                text=text,
                tool_calls=tool_calls,
                elapsed_ms=int((time.monotonic() - started) * 1000),
            )
        except asyncio.TimeoutError:
            message = f"子 Agent 超过 {settings.subagent_timeout_seconds}s 未完成"
            await self.runs.finish(subagent_id, "error", "", message)
            await self._audit(ctx, spec, subagent_id, "error", message)
            return SubagentResult(subagent_id, spec.name, "error", message, [], int((time.monotonic() - started) * 1000))
        except Exception as exc:  # 子 Agent 失败不能拖垮父轮次
            logger.exception("子 Agent 运行失败")
            message = f"{type(exc).__name__}: {exc}"
            await self.runs.finish(subagent_id, "error", "", message)
            await self._audit(ctx, spec, subagent_id, "error", message)
            return SubagentResult(subagent_id, spec.name, "error", message, [], int((time.monotonic() - started) * 1000))
        finally:
            try:
                await workspace.close()
            except Exception:
                pass

    async def run_background(
        self, ctx: TenantContext, spec: SubagentSpec, subagent_id: str, task: str, parent_agent: str
    ) -> None:
        await self._execute(ctx, spec, subagent_id, task, parent_agent)

    async def _build_toolkit(
        self, ctx: TenantContext, spec: SubagentSpec, workspace: LocalWorkspace
    ) -> Toolkit:
        tools = await workspace.list_tools()
        custom = build_enterprise_tools(
            ToolDeps(ctx=ctx, skills=self.skills, audit=self.audit, business_db=settings.business_db_path)
        )
        if spec.read_only:
            tools = [tool for tool in tools if tool.name in ("Read", "Glob", "Grep")]
            custom = [tool for tool in custom if tool.name == "sql_query"]
        skill_dir = await self.skills.skill_dir(ctx.org_id)
        return Toolkit(
            tools=[*tools, *custom],
            skills_or_loaders=[LocalSkillLoader(str(skill_dir), scan_subdir=True)],
        )

    async def _permission_context(self, ctx: TenantContext, spec: SubagentSpec) -> PermissionContext:
        """子 Agent 无人值守：ASK 降级为 DONT_ASK，只读规格直接 EXPLORE。"""
        context = await self.permissions.context_for(ctx.org_id, ctx.workspace)
        if spec.read_only or context.mode is PermissionMode.DEFAULT:
            context.mode = PermissionMode.EXPLORE if spec.read_only else PermissionMode.DONT_ASK
        return context

    def _system_prompt(self, ctx: TenantContext, spec: SubagentSpec) -> str:
        return f"""{spec.body}

<tenant>
org_id: {ctx.org_id}
user_id: {ctx.user_id}
role: {ctx.role}
parent_agent: {ctx.agent_id}
</tenant>

<rules>
- 你只能在自己的工作区里活动；不要尝试访问父 Agent 或其它租户的目录。
- 无人值守执行：被权限拒绝时如实说明，不要尝试绕过。
- 完成后用结构化短文本回答，不要复述任务原文。
</rules>"""

    async def _audit(
        self, ctx: TenantContext, spec: SubagentSpec, subagent_id: str, status: str, detail: str
    ) -> None:
        try:
            await self.audit.add(
                org_id=ctx.org_id,
                user_id=ctx.user_id,
                session_id=ctx.session_id,
                agent_id=ctx.agent_id,
                event="subagent.finish" if status == "done" else "subagent.error",
                tool_name="agent_spawn",
                action="spawn",
                target=f"{spec.name}:{subagent_id}",
                decision="allow",
                stage="subagent",
                ok=status == "done",
                detail=detail[:600],
            )
        except Exception:
            logger.debug("子 Agent 审计写入失败", exc_info=True)

    async def shutdown(self) -> None:
        for task in list(self._tasks.values()):
            task.cancel()


def _parse_spec(path: Path) -> SubagentSpec | None:
    """解析带 YAML frontmatter 的规格文件。"""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    front: dict[str, Any] = {}
    body = text
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            try:
                front = yaml.safe_load(parts[1]) or {}
            except yaml.YAMLError:
                front = {}
            body = parts[2].strip()
    name = str(front.get("name") or path.stem)
    if not _NAME_RE.match(name):
        return None
    return SubagentSpec(
        name=name,
        description=str(front.get("description") or ""),
        body=body,
        read_only=bool(front.get("read_only", True)),
        max_iters=int(front.get("max_iters", 6)),
        tools_allow=list(front.get("tools") or []),
    )


def _format_result(result: SubagentResult) -> str:
    if result.status != "done":
        return f"[error] 子 Agent {result.name} 失败：{result.text}"
    calls = ", ".join(f"{c['name']}({c['state']})" for c in result.tool_calls[-6:]) or "无工具调用"
    return (
        f"子 Agent {result.name} 完成（{result.elapsed_ms}ms，{calls}）：\n\n{result.text}"
    )


def _summarize_tool_calls(state: AgentState) -> list[dict[str, Any]]:
    """从子 Agent 上下文里抠出工具调用结论，用于父级展示。"""
    calls: list[dict[str, Any]] = []
    for message in state.context:
        for block in message.get_content_blocks("tool_call"):
            calls.append(
                {
                    "id": getattr(block, "id", ""),
                    "name": getattr(block, "name", ""),
                    "state": getattr(getattr(block, "state", None), "value", str(getattr(block, "state", ""))),
                }
            )
    return calls


def clean_subagent_workspace(ctx: TenantContext, subagent_id: str) -> None:
    """删除子 Agent 的工作目录（会话清理时调用）。"""
    target = ctx.agent_workspace / "subagents" / subagent_id
    if target.exists():
        shutil.rmtree(target, ignore_errors=True)