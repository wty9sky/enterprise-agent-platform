"""计划模式：只读约束、计划落库/落盘、退出后仍可查。"""

from __future__ import annotations

from tests.conftest import collect


async def test_plan_mode_blocks_writes_and_saves_plan(env) -> None:
    ctx = env.ctx("acme", "alice", "s-plan")
    enabled = await env.runtime.plans.enable(ctx, True)
    assert enabled["planMode"] is True
    plan_id = enabled["plan"]["id"]

    events = await collect(env.runtime.stream_turn(ctx, "先规划一下订单核对的步骤"))
    names = [event.get("name") for event in events if event["type"] == "tool.result.end"]
    assert "plan_write" in names
    assert "Write" not in names and "Bash" not in names

    plan = await env.plans.get(plan_id)
    assert plan is not None
    assert "步骤" in plan["content"]
    assert plan["status"] == "active"
    assert plan["steps"], "计划步骤应被解析出来"
    plan_file = ctx.plans_dir / f"{plan_id}.md"
    assert plan_file.exists()
    assert "目标" in plan_file.read_text(encoding="utf-8")


async def test_plan_mode_is_read_only_even_if_mode_would_allow(env) -> None:
    await env.tenants.set_mode("globex", "ACCEPT_EDITS")
    ctx = env.ctx("globex", "carol", "s-plan-ro")
    await env.runtime.plans.enable(ctx, True)
    events = await collect(env.runtime.stream_turn(ctx, "帮我写一个报告到文件里"))
    # 计划模式下模型只写计划；就算它要求写文件也会被权限引擎拒绝
    result_states = {e["name"]: e["state"] for e in events if e["type"] == "tool.result.end"}
    assert result_states.get("Write") != "success"


async def test_plan_survives_session_switch(env) -> None:
    ctx = env.ctx("acme", "alice", "s-plan-2")
    await env.runtime.plans.enable(ctx, True)
    await collect(env.runtime.stream_turn(ctx, "先规划一下"))
    state = await env.runtime.plans.state(ctx)
    assert state["planMode"] is True
    assert state["plan"]["content"]

    await env.runtime.plans.enable(ctx, False)
    state = await env.runtime.plans.state(ctx)
    assert state["planMode"] is False
    # 计划仍然保留，方便执行阶段对照
    assert state["plan"]["id"]