"""子 Agent 编排：同步委派、后台运行与结果回推。"""

from __future__ import annotations

import asyncio

from tests.conftest import collect


async def test_specs_are_materialized(env) -> None:
    ctx = env.ctx("acme", "alice", "s-spec")
    await env.runtime.subagents.ensure_default_specs(ctx)
    specs = env.runtime.subagents.list_specs(ctx)
    names = {spec.name for spec in specs}
    assert {"researcher", "writer", "reviewer"} <= names
    researcher = next(spec for spec in specs if spec.name == "researcher")
    assert researcher.read_only is True


async def test_sync_spawn_returns_result(env) -> None:
    ctx = env.ctx("acme", "alice", "s-spawn")
    events = await collect(env.runtime.stream_turn(ctx, "把调研委派给子 Agent"))
    results = [e for e in events if e["type"] == "tool.result.end"]
    spawn = next((e for e in results if e["name"] == "agent_spawn"), None)
    assert spawn is not None, "父 Agent 应调用 agent_spawn"
    assert spawn["state"] == "success", spawn["output"][:200]

    runs = await env.subagent_runs.list("acme", "alice", "s-spawn")
    assert runs and runs[0]["status"] == "done"
    assert runs[0]["name"] == "researcher"
    # 子 Agent 有独立工作区
    child_dir = env.runtime.workspaces and ctx.agent_workspace / "subagents" / runs[0]["id"]
    assert child_dir.exists()


async def test_background_spawn_pushes_result_next_turn(env) -> None:
    ctx = env.ctx("acme", "alice", "s-bg")
    await env.runtime.subagents.ensure_default_specs(ctx)
    spec = env.runtime.subagents.get_spec(ctx, "reviewer")
    assert spec is not None
    run = await env.runtime.subagents.spawn_background(ctx, spec, "审阅一下订单报表", "harness")
    assert run["status"] == "running"

    # 等待后台任务完成
    for _ in range(60):
        current = await env.subagent_runs.get(run["id"])
        if current and current["status"] in ("done", "error"):
            break
        await asyncio.sleep(0.05)
    current = await env.subagent_runs.get(run["id"])
    assert current is not None and current["status"] == "done"

    pending = await env.subagent_runs.pending_notifications("acme", "alice", "s-bg")
    assert len(pending) == 1

    await collect(env.runtime.stream_turn(ctx, "你好"))
    pending_after = await env.subagent_runs.pending_notifications("acme", "alice", "s-bg")
    assert pending_after == [], "结果应在下一轮被注入并标记已通知"


async def test_read_only_spec_has_no_write_tools(env) -> None:
    ctx = env.ctx("acme", "alice", "s-tools")
    await env.runtime.subagents.ensure_default_specs(ctx)
    spec = env.runtime.subagents.get_spec(ctx, "researcher")
    assert spec is not None
    workspace = env.runtime.workspaces._build(ctx)
    await workspace.initialize()
    try:
        toolkit = await env.runtime.subagents._build_toolkit(ctx, spec, workspace)
        schemas = await toolkit.get_tool_schemas()
        names = {item["function"]["name"] for item in schemas}
        assert "Write" not in names
        assert "Bash" not in names
        assert "sql_query" in names
    finally:
        await workspace.close()