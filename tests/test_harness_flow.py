from __future__ import annotations

from tests.conftest import collect


async def test_sql_turn_streams_and_scopes(env) -> None:
    ctx = env.ctx("acme", "alice", "s-sql")
    events = await collect(env.runtime.stream_turn(ctx, "帮我查一下最近的订单"))
    kinds = [e["type"] for e in events]
    assert "turn.start" in kinds
    assert "tool.call.start" in kinds
    assert "turn.end" in kinds

    results = [e for e in events if e["type"] == "tool.result.end"]
    assert results and results[0]["name"] == "sql_query"
    assert results[0]["state"] == "success"
    assert "SO-24" in results[0]["output"]
    assert "GO-31" not in results[0]["output"]

    end = next(e for e in events if e["type"] == "turn.end")
    assert end["status"] == "completed"
    assert end["context"]["messages"] >= 1


async def test_explore_mode_denies_write(env) -> None:
    ctx = env.ctx("acme", "alice", "s-explore")
    events = await collect(env.runtime.stream_turn(ctx, "帮我写一个报告到文件里"))
    results = [e for e in events if e["type"] == "tool.result.end"]
    assert results and results[0]["name"] == "Write"
    assert results[0]["state"] == "denied"
    assert not (ctx.workspace / "reports" / "session-note.md").exists()


async def test_ask_mode_parks_then_resume_writes_and_learns(env) -> None:
    await env.tenants.set_mode("globex", "ASK")
    ctx = env.ctx("globex", "carol", "s-hitl")
    events = await collect(env.runtime.stream_turn(ctx, "帮我写一个报告到文件里"))

    approval = next((e for e in events if e["type"] == "approval.required"), None)
    assert approval is not None
    assert approval["toolCalls"][0]["name"] == "Write"
    assert approval["toolCalls"][0]["suggestedRules"]
    end = next(e for e in events if e["type"] == "turn.end")
    assert end["status"] == "awaiting_approval"

    reports_dir = ctx.workspace / "reports"
    before = set(reports_dir.glob("session-note-*.md")) if reports_dir.exists() else set()

    resumed = await collect(
        env.runtime.stream_resume(ctx, approval["approvalId"], "allow", True)
    )
    assert any(e["type"] == "approval.resolved" and e["decision"] == "allow" for e in resumed)
    results = [e for e in resumed if e["type"] == "tool.result.end"]
    assert results and results[0]["state"] == "success"
    written = set(reports_dir.glob("session-note-*.md")) - before
    assert written, "approved write produced no report"
    rules = await env.rules.list("globex")
    assert any(r.source == "learned" and r.tool_name == "Write" for r in rules)

    # 学到的规则必须让下一次写入自动放行，不再挂起。
    again = await collect(env.runtime.stream_turn(ctx, "再写一个报告到文件里"))
    assert not any(e["type"] == "approval.required" for e in again)
    assert [e["state"] for e in again if e["type"] == "tool.result.end"] == ["success"]


async def test_dont_ask_never_prompts_and_allows_workspace_edits(env) -> None:
    await env.tenants.set_mode("globex", "DONT_ASK")
    ctx = env.ctx("globex", "carol", "s-dont-ask")
    events = await collect(env.runtime.stream_turn(ctx, "帮我写一个报告到文件里"))
    assert not any(e["type"] == "approval.required" for e in events)
    assert [e["state"] for e in events if e["type"] == "tool.result.end"] == ["success"]


async def test_parked_session_rejects_new_message(env) -> None:
    await env.tenants.set_mode("globex", "ASK")
    ctx = env.ctx("globex", "carol", "s-parked")
    first = await collect(env.runtime.stream_turn(ctx, "帮我写一个报告到文件里"))
    assert any(e["type"] == "approval.required" for e in first)
    second = await collect(env.runtime.stream_turn(ctx, "你好"))
    assert any(e["type"] == "error" and e["kind"] == "session_parked" for e in second)


async def test_audit_rows_written(env) -> None:
    ctx = env.ctx("acme", "alice", "s-audit")
    await collect(env.runtime.stream_turn(ctx, "帮我查一下最近的订单"))
    rows = await env.audit.list("acme", 50)
    events = {row["event"] for row in rows}
    assert "tool.result" in events
    assert "turn.end" in events

async def test_unconfigured_model_blocks_chat(env) -> None:
    ctx = env.ctx("acme", "alice", "s-no-model")
    original = env.runtime.model
    env.runtime.model = None
    try:
        events = await collect(env.runtime.stream_turn(ctx, "帮我查一下最近的订单"))
    finally:
        env.runtime.model = original
    assert any(event["type"] == "error" and event["kind"] == "model_not_configured" for event in events)
    assert not any(event["type"] == "turn.start" for event in events)
