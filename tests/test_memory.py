"""三层记忆：MEMORY.md 追加/覆盖/裁剪、系统提示注入、事实流水账检索。"""

from __future__ import annotations

from tests.conftest import collect


async def test_memory_save_and_read(env) -> None:
    ctx = env.ctx("acme", "alice", "s-mem")
    ctx.ensure_dirs()
    msg = env.memory.remember(ctx, "退款口径", "金额超过 5000 必须财务复核")
    assert "已记住" in msg
    text = env.memory.read_memory(ctx)
    assert "退款口径" in text and "5000" in text

    # 同名覆盖
    env.memory.remember(ctx, "退款口径", "金额超过 8000 必须财务复核")
    text = env.memory.read_memory(ctx)
    assert "8000" in text
    assert text.count("## 退款口径") == 1


async def test_memory_prompt_injection(env) -> None:
    ctx = env.ctx("acme", "alice", "s-mem2")
    ctx.ensure_dirs()
    assert env.memory.prompt_section(ctx) == ""
    env.memory.remember(ctx, "客户偏好", "只接受中文回答")
    section = env.memory.prompt_section(ctx)
    assert "<memory>" in section and "只接受中文回答" in section


async def test_memory_trimmed_when_too_large(env) -> None:
    ctx = env.ctx("acme", "alice", "s-mem3")
    ctx.ensure_dirs()
    for index in range(60):
        env.memory.remember(ctx, f"条目{index}", "内容" * 200)
    text = env.memory.read_memory(ctx)
    assert len(text) <= 16_000 + 200  # 允许一点点标题开销
    assert "条目59" in text          # 最新的一定保留
    assert "条目0" not in text       # 最旧的被淘汰


async def test_facts_recorded_and_searchable(env) -> None:
    ctx = env.ctx("acme", "alice", "s-fact")
    events = await collect(env.runtime.stream_turn(ctx, "帮我查一下最近的订单"))
    assert any(event["type"] == "turn.end" for event in events)

    rows = await env.memory.search_facts(ctx, "订单")
    assert rows, "本轮应写入事实流水账"
    assert "订单" in rows[0]["content"]

    # 换会话也能检索到（跨会话记忆）
    other = env.ctx("acme", "alice", "s-fact-2")
    rows2 = await env.memory.search_facts(other, "订单")
    assert rows2, "事实流水账按用户维度共享"


async def test_memory_tools_registered(env) -> None:
    ctx = env.ctx("acme", "alice", "s-tools")
    tools = env.memory.build_tools(ctx)
    names = {tool.name for tool in tools}
    assert names == {"memory_save", "memory_read", "memory_search"}
    assert all(tool.is_read_only for tool in tools)
