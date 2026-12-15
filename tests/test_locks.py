"""会话锁：进程内互斥、释放后可用、Redis 不可用时降级。"""

from __future__ import annotations

import asyncio

import pytest

from app.locks import SessionBusy, SessionLockManager


async def test_memory_lock_blocks_second_acquire() -> None:
    manager = SessionLockManager(redis_url="redis://127.0.0.1:1/0")
    await manager.init()
    assert manager.backend == "memory"
    handle = await manager.acquire("s1")
    with pytest.raises(SessionBusy):
        await manager.acquire("s1")
    await handle.release()
    again = await manager.acquire("s1")
    await again.release()
    await manager.close()


async def test_different_sessions_do_not_conflict() -> None:
    manager = SessionLockManager(redis_url="redis://127.0.0.1:1/0")
    await manager.init()
    a = await manager.acquire("a")
    b = await manager.acquire("b")
    await a.release()
    await b.release()
    await manager.close()


async def test_harness_returns_session_busy(env) -> None:
    """同一会话并发两轮时，第二轮直接得到 session_busy。"""
    ctx = env.ctx("acme", "alice", "s-lock")
    first = asyncio.create_task(_collect(env, ctx))
    await asyncio.sleep(0.01)
    second = await _collect(env, ctx)
    await first
    assert any(e["type"] == "error" and e.get("kind") == "session_busy" for e in second)


async def _collect(env, ctx):
    return [event async for event in env.runtime.stream_turn(ctx, "帮我查一下最近的订单")]
