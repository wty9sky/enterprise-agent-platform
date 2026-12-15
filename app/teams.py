"""多角色团队流水线。

子 Agent 解决"一个任务交给一个专家"，团队流水线解决"一个任务按角色接力"：

    researcher（查证） → writer（成稿） → reviewer（挑错）

每个角色仍是独立工作区与独立 `AgentState` 的子 Agent，前一步的输出作为
下一步的输入材料。规格写在 `workspace/teams/*.md` 的 frontmatter 里：

    name: research_report
    description: 调研并成稿，最后审阅
    roles: [researcher, writer, reviewer]
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml
from agentscope.tool import FunctionTool

from app.tenancy import TenantContext

logger = logging.getLogger("agentplatform.teams")

_NAME_RE = None  # 延迟导入正则，避免和 subagents 循环依赖

DEFAULT_TEAMS: dict[str, dict[str, Any]] = {
    "research_report": {
        "description": "调研 → 成稿 → 审阅",
        "roles": ["researcher", "writer", "reviewer"],
    },
    "review_board": {
        "description": "调研 → 审阅（不加写）",
        "roles": ["researcher", "reviewer"],
    },
    "quick_lookup": {
        "description": "单角色快速查证",
        "roles": ["researcher"],
    },
    "hr_recruiting": {
        "description": "HR 招聘协作：筛选 → 评价 → 复核",
        "roles": ["hr-screener", "hr-evaluator", "hr-reviewer"],
    },
}


@dataclass(slots=True)
class TeamSpec:
    name: str
    description: str
    roles: list[str] = field(default_factory=list)


class TeamService:
    """顺序编排：前一步输出拼进下一步任务。"""

    def __init__(self, db: Any, subagents: Any) -> None:
        self.db = db
        self.subagents = subagents

    # ---- 规格 ----------------------------------------------------------
    def teams_dir(self, ctx: TenantContext) -> Path:
        return ctx.workspace / "teams"

    def ensure_default_specs(self, ctx: TenantContext) -> None:
        root = self.teams_dir(ctx)
        root.mkdir(parents=True, exist_ok=True)
        for name, spec in DEFAULT_TEAMS.items():
            path = root / f"{name}.md"
            if path.exists():
                continue
            front = {"name": name, "description": spec["description"], "roles": spec["roles"]}
            path.write_text(
                "---\n" + yaml.safe_dump(front, allow_unicode=True, sort_keys=False) + "---\n\n"
                f"# {name}\n\n按角色顺序执行：{' → '.join(spec['roles'])}。\n",
                encoding="utf-8",
            )

    def list_specs(self, ctx: TenantContext) -> list[TeamSpec]:
        root = self.teams_dir(ctx)
        if not root.exists():
            return []
        specs: list[TeamSpec] = []
        for path in sorted(root.glob("*.md")):
            text = path.read_text(encoding="utf-8")
            front: dict[str, Any] = {}
            if text.startswith("---"):
                parts = text.split("---", 2)
                if len(parts) >= 3:
                    try:
                        front = yaml.safe_load(parts[1]) or {}
                    except yaml.YAMLError:
                        front = {}
            roles = [str(role) for role in (front.get("roles") or []) if str(role).strip()]
            if not roles:
                continue
            specs.append(
                TeamSpec(
                    name=str(front.get("name") or path.stem),
                    description=str(front.get("description") or ""),
                    roles=roles,
                )
            )
        return specs

    def get_spec(self, ctx: TenantContext, name: str) -> TeamSpec | None:
        return next((spec for spec in self.list_specs(ctx) if spec.name == name), None)

    # ---- 运行 ----------------------------------------------------------
    async def run(
        self,
        ctx: TenantContext,
        team_name: str,
        task: str,
        spec: TeamSpec | None = None,
    ) -> dict[str, Any]:
        spec = spec or self.get_spec(ctx, team_name)
        if spec is None:
            raise ValueError(f"未找到团队规格 `{team_name}`")
        run_id = f"team-{uuid4().hex[:10]}"
        await self.db.execute(
            "INSERT INTO plat_team_runs (id, org_id, user_id, session_id, team, task, status, "
            "steps_json, result, error, created_at) VALUES (?, ?, ?, ?, ?, ?, 'running', '[]', '', '', ?)",
            (run_id, ctx.org_id, ctx.user_id, ctx.session_id, team_name, task[:2000], _now()),
        )
        steps: list[dict[str, Any]] = []
        material = task
        try:
            for index, role in enumerate(spec.roles, start=1):
                role_spec = self.subagents.get_spec(ctx, role)
                if role_spec is None:
                    steps.append({"role": role, "status": "skipped", "error": "规格不存在"})
                    continue
                step_task = self._compose(task, material, role, index, len(spec.roles))
                result = await self.subagents._execute(
                    ctx, role_spec, f"{run_id}-{index}", step_task, "team"
                )
                steps.append(
                    {
                        "index": index,
                        "role": role,
                        "status": result.status,
                        "elapsedMs": result.elapsed_ms,
                        "output": result.text[:4000],
                        "toolCalls": result.tool_calls,
                    }
                )
                if result.status != "done":
                    await self._finish(run_id, "error", steps, "", result.text)
                    return {"id": run_id, "team": team_name, "status": "error", "steps": steps, "result": result.text}
                material = result.text
            final = material
            await self._finish(run_id, "done", steps, final, "")
            return {"id": run_id, "team": team_name, "status": "done", "steps": steps, "result": final}
        except Exception as exc:  # 团队失败不拖垮父轮次
            logger.exception("团队流水线失败")
            await self._finish(run_id, "error", steps, "", f"{type(exc).__name__}: {exc}")
            return {"id": run_id, "team": team_name, "status": "error", "steps": steps, "error": str(exc)}

    @staticmethod
    def _compose(task: str, material: str, role: str, index: int, total: int) -> str:
        """给每个角色的输入：原始任务 + 上游产出。"""
        head = f"原始任务：{task}\n\n你在团队流水线里是第 {index}/{total} 个角色：{role}。"
        if index == 1:
            return f"{head}\n请独立完成这一步，输出可直接交给下一个角色使用的材料。"
        return (
            f"{head}\n\n上游产出：\n{material}\n\n"
            "基于上游产出继续你的职责；不要复述原文，补齐缺失、修正错误。"
        )

    async def _finish(self, run_id: str, status: str, steps: list[dict[str, Any]], result: str, error: str) -> None:
        await self.db.execute(
            "UPDATE plat_team_runs SET status = ?, steps_json = ?, result = ?, error = ?, "
            "finished_at = ? WHERE id = ?",
            (
                status,
                json.dumps(steps, ensure_ascii=False),
                result[:8000],
                error[:2000],
                _now(),
                run_id,
            ),
        )

    async def list_runs(self, ctx: TenantContext, limit: int = 20) -> list[dict[str, Any]]:
        rows = await self.db.fetch(
            "SELECT * FROM plat_team_runs WHERE org_id = ? AND user_id = ? AND session_id = ? "
            "ORDER BY created_at DESC LIMIT ?",
            (ctx.org_id, ctx.user_id, ctx.session_id, max(1, min(limit, 100))),
        )
        return [
            {
                "id": row["id"],
                "team": row["team"],
                "task": row["task"],
                "status": row["status"],
                "steps": json.loads(row["steps_json"] or "[]"),
                "result": row["result"],
                "error": row["error"],
                "createdAt": row["created_at"],
                "finishedAt": row["finished_at"],
            }
            for row in rows
        ]

    # ---- 工具 ---------------------------------------------------------
    def build_tools(self, ctx: TenantContext) -> list[FunctionTool]:
        async def team_list() -> str:
            """列出可用的团队流水线与角色顺序。"""
            specs = self.list_specs(ctx)
            if not specs:
                return "（还没有团队规格）"
            return "\n".join(f"- {spec.name}：{spec.description}（{' → '.join(spec.roles)}）" for spec in specs)

        async def team_run(team: str = "", roles: str = "", task: str = "") -> str:
            """按角色顺序跑一条团队流水线。

            Args:
                team: 预置团队名，例如 research_report；与 roles 二选一。
                roles: 由大模型自动分配的多个智能体角色，逗号/顿号分隔。
                task: 自包含的任务描述。
            """
            selected = [
                item.strip()
                for item in (roles or "").replace("，", ",").replace("、", ",").replace(" ", ",").split(",")
                if item.strip()
            ]
            team_name = team or "ad_hoc"
            spec = TeamSpec(
                name=team_name,
                description="对话中临时选择的智能体合作",
                roles=selected,
            ) if selected else None
            try:
                outcome = await self.run(ctx, team_name, task, spec)
            except ValueError as exc:
                return f"[error] {exc}"
            if outcome["status"] != "done":
                return f"[error] 团队 {team_name} 失败：{outcome.get('error') or outcome.get('result')}"
            trail = "\n".join(
                f"{step['index']}. {step['role']}（{step['status']}，{step['elapsedMs']}ms）"
                for step in outcome["steps"]
            )
            return f"团队 {team_name} 完成，运行 id {outcome['id']}：\n{trail}\n\n最终产出：\n{outcome['result']}"

        return [
            FunctionTool(team_list, name="team_list", is_read_only=True),
            FunctionTool(team_run, name="team_run", is_read_only=True, is_concurrency_safe=False),
        ]


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
