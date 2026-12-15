"""团队流水线：规格、顺序执行、步骤留痕、失败处理。"""

from __future__ import annotations



async def test_default_team_specs(env) -> None:
    ctx = env.ctx("acme", "alice", "s-team")
    env.teams.ensure_default_specs(ctx)
    specs = env.teams.list_specs(ctx)
    names = {spec.name for spec in specs}
    assert {"research_report", "review_board", "quick_lookup"} <= names
    report = next(spec for spec in specs if spec.name == "research_report")
    assert report.roles == ["researcher", "writer", "reviewer"]


async def test_sequential_run_passes_material(env) -> None:
    ctx = env.ctx("acme", "alice", "s-team-run")
    await env.runtime.subagents.ensure_default_specs(ctx)
    env.teams.ensure_default_specs(ctx)
    outcome = await env.teams.run(ctx, "research_report", "整理最近订单状态给运营")
    assert outcome["status"] == "done"
    assert [step["role"] for step in outcome["steps"]] == ["researcher", "writer", "reviewer"]
    assert all(step["status"] == "done" for step in outcome["steps"])
    assert outcome["result"], "最后一步应该有产出"

    runs = await env.teams.list_runs(ctx)
    assert runs and runs[0]["team"] == "research_report"
    assert len(runs[0]["steps"]) == 3


async def test_unknown_team_raises(env) -> None:
    import pytest

    ctx = env.ctx("acme", "alice", "s-team-bad")
    env.teams.ensure_default_specs(ctx)
    with pytest.raises(ValueError):
        await env.teams.run(ctx, "not-exists", "x")


async def test_team_tools_registered(env) -> None:
    ctx = env.ctx("acme", "alice", "s-team-tools")
    env.teams.ensure_default_specs(ctx)
    tools = env.teams.build_tools(ctx)
    assert {tool.name for tool in tools} == {"team_list", "team_run"}
    assert all(tool.is_read_only for tool in tools)


async def test_harness_mounts_team_tools(env) -> None:
    ctx = env.ctx("acme", "alice", "s-team-mount")
    workspace = env.runtime.workspaces._build(ctx)
    await workspace.initialize()
    try:
        await env.runtime.subagents.ensure_default_specs(ctx)
        agent = await env.runtime._build_agent(ctx, workspace, __import__("agentscope.state", fromlist=["AgentState"]).AgentState(session_id="s-team-mount"))
        schemas = await agent.toolkit.get_tool_schemas()
        names = {item["function"]["name"] for item in schemas}
        assert {"team_run", "team_list", "agent_spawn", "memory_search"} <= names
    finally:
        await workspace.close()
