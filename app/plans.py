"""Plan Mode：先计划、后执行。

计划模式开启后：

1. 会话的权限模式被强制降级为只读（EXPLORE），写操作一律被权限引擎拒绝；
2. 系统提示里注入计划编写规则，Agent 只能产出计划、不能动文件；
3. 计划同时落库（`plat_plans`）与落盘（`workspace/plans/{id}.md`），
   退出计划模式后计划仍然可查，执行阶段可以对照打勾。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agentscope.tool import FunctionTool

from app.store.repository import PlanRepository, SessionRepository
from app.tenancy import TenantContext

_STEP_RE = re.compile(r"^\s*(?:[-*]|\d+[.)])\s+(.*)$", re.MULTILINE)


@dataclass(slots=True)
class PlanService:
    plans: PlanRepository
    sessions: SessionRepository

    async def enable(self, ctx: TenantContext, enabled: bool) -> dict[str, Any]:
        """开启/关闭计划模式；开启时若没有计划就新建一份。"""
        plan = await self.plans.active_for_session(ctx.org_id, ctx.user_id, ctx.session_id)
        if enabled and plan is None:
            plan = await self.plans.create(
                org_id=ctx.org_id,
                user_id=ctx.user_id,
                session_id=ctx.session_id,
                title="待规划任务",
            )
        await self.sessions.set_plan(
            ctx.org_id, ctx.user_id, ctx.session_id, enabled, (plan or {}).get("id")
        )
        return {"planMode": enabled, "plan": plan}

    async def state(self, ctx: TenantContext) -> dict[str, Any]:
        session = await self.sessions.get(ctx.org_id, ctx.user_id, ctx.session_id)
        plan = await self.plans.active_for_session(ctx.org_id, ctx.user_id, ctx.session_id)
        return {
            "planMode": bool(session and session.get("planMode")),
            "plan": plan,
        }

    async def write_plan_file(self, ctx: TenantContext, plan: dict[str, Any]) -> Path:
        """把计划写成 Markdown，放在工作区 plans/ 下。"""
        ctx.plans_dir.mkdir(parents=True, exist_ok=True)
        path = ctx.plans_dir / f"{plan['id']}.md"
        path.write_text(
            f"# {plan.get('title') or '未命名计划'}\n\n"
            f"- 状态：{plan.get('status')}\n"
            f"- 会话：{plan.get('sessionId')}\n"
            f"- 更新时间：{plan.get('updatedAt')}\n\n"
            f"{plan.get('content') or ''}\n",
            encoding="utf-8",
        )
        return path

    async def build_tools(self, ctx: TenantContext) -> list[FunctionTool]:
        """计划模式下暴露给 Agent 的四个工具。"""

        async def plan_read() -> str:
            """读取当前计划全文。"""
            state = await self.state(ctx)
            plan = state.get("plan")
            if plan is None:
                return "当前会话没有计划。先调用 plan_write 写一份。"
            return json.dumps(
                {"title": plan["title"], "status": plan["status"], "content": plan["content"]},
                ensure_ascii=False,
            )

        async def plan_write(title: str, content: str) -> str:
            """写入或更新当前计划。

            Args:
                title: 计划标题，一句话。
                content: 计划正文，Markdown；用 "- [ ] 步骤" 表示待办。
            """
            state = await self.state(ctx)
            plan = state.get("plan")
            if plan is None:
                plan = await self.plans.create(
                    org_id=ctx.org_id,
                    user_id=ctx.user_id,
                    session_id=ctx.session_id,
                    title=title,
                )
            steps = [{"text": match.strip(), "done": False} for match in _STEP_RE.findall(content)]
            updated = await self.plans.update(
                plan["id"],
                title=title,
                content=content,
                status="active",
                steps=steps,
            )
            assert updated is not None
            await self.write_plan_file(ctx, updated)
            await self.sessions.set_plan(ctx.org_id, ctx.user_id, ctx.session_id, True, updated["id"])
            return f"计划已保存（{len(steps)} 个步骤）。执行阶段可以对照这份计划推进。"

        async def plan_finish(summary: str) -> str:
            """把计划标记为完成。"""
            state = await self.state(ctx)
            plan = state.get("plan")
            if plan is None:
                return "当前没有进行中的计划。"
            updated = await self.plans.update(plan["id"], status="done", content=plan["content"])
            assert updated is not None
            await self.write_plan_file(ctx, updated)
            return f"计划已标记完成：{summary[:200]}"

        # 计划工具只写平台自己的计划表与 plans/ 文档，不碰租户业务数据。
        # 声明为只读是为了在 EXPLORE（计划模式强制只读）下仍可用：
        # AgentScope 的 EXPLORE 策略会拒绝一切非只读工具，且不受 allow 规则影响。
        return [
            FunctionTool(plan_read, name="plan_read", is_read_only=True),
            FunctionTool(plan_write, name="plan_write", is_read_only=True, is_concurrency_safe=False),
            FunctionTool(plan_finish, name="plan_finish", is_read_only=True, is_concurrency_safe=False),
        ]

    @staticmethod
    def system_prompt_section(plan: dict[str, Any] | None) -> str:
        """计划模式注入给模型的规则段落。"""
        body = ""
        if plan and plan.get("content"):
            body = f"\n当前计划（{plan['title']}）：\n{plan['content'][:2000]}"
        return f"""
<plan-mode>
你当前处于「计划模式」：只读。不要尝试写文件、改数据库或执行破坏性命令，权限引擎会拒绝。
先用 plan_write 产出一份可执行计划：目标、约束、步骤（每条以 "- [ ] " 开头）、验收标准。
拿到用户确认后再退出计划模式执行。{body}
</plan-mode>"""

    @staticmethod
    def enforce_read_only(context: Any) -> None:
        """把权限模式压到只读；返回时由调用方决定是否还原。"""
        from agentscope.permission import PermissionMode

        context.mode = PermissionMode.EXPLORE
