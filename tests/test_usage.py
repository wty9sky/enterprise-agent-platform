"""用量记账与配额：明细、聚合、金额换算与拦截。"""

from __future__ import annotations

from app.usage import UsageService


async def test_record_and_aggregate(env) -> None:
    usage = UsageService(env.db, env.org_settings)
    ctx = env.ctx("acme", "alice", "s-usage")
    await usage.record(
        ctx, model_id="m-1", model_name="deepseek-chat",
        input_tokens=1_000_000, output_tokens=500_000,
        price_input_per_mtok=2.0, price_output_per_mtok=8.0,
    )
    month = await usage.month_totals("acme")
    assert month["requests"] == 1
    assert month["inputTokens"] == 1_000_000
    # 1M * 2 + 0.5M * 8 = 2 + 4 = 6 元
    assert abs(month["cost"] - 6.0) < 1e-6
    assert month["byModel"][0]["modelName"] == "deepseek-chat"

    await usage.record(ctx, model_id="m-1", model_name="deepseek-chat", input_tokens=10, output_tokens=10)
    month = await usage.month_totals("acme")
    assert month["requests"] == 2  # 同一模型同一天聚合到一行
    series = await usage.daily_series("acme", 7)
    assert len(series) == 1 and series[0]["requests"] == 2


async def test_quota_blocks_when_exceeded(env) -> None:
    usage = UsageService(env.db, env.org_settings)
    ctx = env.ctx("globex", "carol", "s-quota")
    await env.org_settings.set("globex", monthly_token_quota=1000)
    allowed = await usage.check_quota("globex")
    assert allowed["allowed"] is True

    await usage.record(ctx, model_id="m", model_name="m", input_tokens=800, output_tokens=400)
    blocked = await usage.check_quota("globex")
    assert blocked["allowed"] is False
    assert blocked["reason"] == "token"

    summary = await usage.summary("globex")
    assert summary["quota"]["exceeded"] == "token"
    assert summary["quota"]["usedTokens"] == 1200


async def test_cost_quota(env) -> None:
    usage = UsageService(env.db, env.org_settings)
    ctx = env.ctx("internal", "dev", "s-cost")
    await env.org_settings.set("internal", monthly_cost_quota=1.0)
    await usage.record(
        ctx, model_id="m", model_name="m", input_tokens=1_000_000, output_tokens=0,
        price_input_per_mtok=2.0,
    )
    blocked = await usage.check_quota("internal")
    assert blocked["allowed"] is False
    assert blocked["reason"] == "cost"


async def test_harness_records_usage(env) -> None:
    from tests.conftest import collect

    ctx = env.ctx("acme", "alice", "s-usage-turn")
    events = await collect(env.runtime.stream_turn(ctx, "帮我查一下最近的订单"))
    end = next(e for e in events if e["type"] == "turn.end")
    assert end["status"] == "completed"
    usage = UsageService(env.db, env.org_settings)
    month = await usage.month_totals("acme")
    assert month["requests"] >= 1
    assert month["inputTokens"] > 0


async def test_harness_blocks_on_quota(env) -> None:
    from tests.conftest import collect

    await env.org_settings.set("acme", monthly_token_quota=1)
    usage = UsageService(env.db, env.org_settings)
    ctx = env.ctx("acme", "alice", "s-first")
    await usage.record(ctx, model_id="m", model_name="m", input_tokens=10, output_tokens=10)

    ctx2 = env.ctx("acme", "alice", "s-blocked")
    events = await collect(env.runtime.stream_turn(ctx2, "帮我查一下最近的订单"))
    assert any(e["type"] == "error" and e.get("kind") == "quota_exceeded" for e in events)
