from __future__ import annotations

from app.tools.enterprise import ToolDeps, build_enterprise_tools


async def _call(env, ctx, sql: str) -> str:
    tools = build_enterprise_tools(
        ToolDeps(ctx=ctx, skills=env.skills, audit=env.audit, business_db=env.root / "business.db")
    )
    tool = next(t for t in tools if t.name == "sql_query")
    chunk = await tool.call(sql=sql, purpose="test")
    return "\n".join(getattr(block, "text", "") for block in chunk.content)


async def test_rows_are_tenant_scoped(env) -> None:
    acme = await _call(env, env.ctx("acme", "alice"), "SELECT order_id FROM orders")
    globex = await _call(env, env.ctx("globex", "carol"), "SELECT order_id FROM orders")
    assert "SO-24" in acme
    assert "GO-31" not in acme
    assert "GO-31" in globex
    assert "SO-24" not in globex


async def test_aggregation_still_scoped(env) -> None:
    output = await _call(
        env, env.ctx("acme", "alice"), "SELECT status, COUNT(*) AS c FROM orders GROUP BY status"
    )
    assert "paid" in output
    assert "GO-31001" not in output


async def test_rejects_writes_and_stacked_statements(env) -> None:
    ctx = env.ctx("acme", "alice")
    assert "denied" in await _call(env, ctx, "DELETE FROM orders")
    assert "denied" in await _call(env, ctx, "SELECT 1; DROP TABLE orders")
    assert "denied" in await _call(env, ctx, "ATTACH DATABASE '/tmp/x.db' AS x")
    assert "error" in await _call(env, ctx, "SELECT * FROM missing_table")


async def test_cannot_read_other_tenant_customers(env) -> None:
    output = await _call(env, env.ctx("acme", "alice"), "SELECT customer_id FROM customers")
    assert "c-1001" in output
    assert "g-2001" not in output