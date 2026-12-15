"""会话锁：同一会话同一时刻只允许一轮。

多副本部署时靠 Redis 的 `SET NX PX` + Lua 校验删除，避免两个副本同时写同一份
`AgentState`。Redis 不可用时退回进程内 `asyncio.Lock`（单副本语义），并在健康
检查里标出当前后端，避免误以为已经是分布式锁。
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from app.config import settings

logger = logging.getLogger("agentplatform.locks")

_RELEASE_LUA = """
if redis.call('get', KEYS[1]) == ARGV[1] then
  return redis.call('del', KEYS[1])
end
return 0
"""


class SessionBusy(Exception):
    """同一会话已有请求在跑。"""


@dataclass
class LockHandle:
    """锁句柄：释放时带上自己的 token，防止误删别人的锁。"""

    manager: "SessionLockManager"
    key: str
    token: str
    redis: Any = None

    async def release(self) -> None:
        await self.manager._release(self)


class SessionLockManager:
    def __init__(self, redis_url: str | None = None, ttl_seconds: int | None = None) -> None:
        self.ttl = ttl_seconds or settings.session_lock_ttl_seconds
        self._redis_url = redis_url or settings.redis_url
        self._redis: Any = None
        self._memory: dict[str, asyncio.Lock] = {}
        self.backend = "memory"

    async def init(self) -> None:
        try:
            from redis.asyncio import Redis

            client = Redis.from_url(self._redis_url, decode_responses=True, socket_connect_timeout=1)
            await client.ping()
            self._redis = client
            self.backend = "redis"
        except Exception:
            self._redis = None
            self.backend = "memory"
            logger.info("会话锁使用进程内实现（Redis 不可用）")

    async def acquire(self, key: str) -> LockHandle:
        """尝试加锁；已被占用时抛 `SessionBusy`（不排队）。"""
        token = uuid4().hex
        redis_key = f"agentplatform:lock:{key}"
        if self._redis is not None:
            try:
                ok = await self._redis.set(redis_key, token, nx=True, px=int(self.ttl * 1000))
                if not ok:
                    raise SessionBusy(key)
                return LockHandle(self, redis_key, token, self._redis)
            except SessionBusy:
                raise
            except Exception as exc:
                # Redis 抖动时降级到进程内锁，避免整条链路不可用
                logger.warning("会话锁 Redis 异常，降级进程内：%s", exc)
                self._redis = None
                self.backend = "memory"

        lock = self._memory.setdefault(key, asyncio.Lock())
        if lock.locked():
            raise SessionBusy(key)
        await lock.acquire()
        return LockHandle(self, key, token, None)

    async def _release(self, handle: LockHandle) -> None:
        if handle.redis is not None:
            try:
                await handle.redis.eval(_RELEASE_LUA, 1, handle.key, handle.token)
                return
            except Exception as exc:
                logger.warning("释放 Redis 会话锁失败：%s", exc)
                return
        lock = self._memory.get(handle.key)
        if lock is not None and lock.locked():
            lock.release()

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()