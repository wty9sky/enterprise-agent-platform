"""按租户做请求准入。

网关限流按 org 记账，不按 IP 也不按用户：一个吵闹的租户不该吃掉整个平台的
容量。Redis 让计数器在多副本间共享；进程内兜底保证本地运行也按同一口径限流。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from app.config import settings

WINDOW_SECONDS = 60


@dataclass(slots=True)
class RateDecision:
    allowed: bool
    limit: int
    remaining: int
    reset_in: int

    def to_public(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "limit": self.limit,
            "remaining": self.remaining,
            "resetIn": self.reset_in,
        }


class TenantRateLimiter:
    def __init__(self, limit: int | None = None, redis_url: str | None = None) -> None:
        self.limit = limit or settings.tenant_qps_limit
        self._redis: Any = None
        self._redis_url = redis_url or settings.redis_url
        self._memory: dict[str, tuple[float, int]] = {}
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

    async def check(self, org_id: str) -> RateDecision:
        window = int(time.time() // WINDOW_SECONDS)
        key = f"agentplatform:rate:{org_id}:{window}"
        if self._redis is not None:
            try:
                count = int(await self._redis.incr(key))
                if count == 1:
                    await self._redis.expire(key, WINDOW_SECONDS + 5)
                remaining = max(0, self.limit - count)
                reset_in = WINDOW_SECONDS - int(time.time() % WINDOW_SECONDS)
                return RateDecision(count <= self.limit, self.limit, remaining, reset_in)
            except Exception:
                self._redis = None
                self.backend = "memory"

        started, count = self._memory.get(key, (time.time(), 0))
        if time.time() - started > WINDOW_SECONDS:
            count = 0
            started = time.time()
        count += 1
        self._memory[key] = (started, count)
        # 控制内存表的规模
        if len(self._memory) > 512:
            cutoff = window - 2
            self._memory = {k: v for k, v in self._memory.items() if int(k.rsplit(":", 1)[1]) >= cutoff}
        return RateDecision(
            count <= self.limit,
            self.limit,
            max(0, self.limit - count),
            WINDOW_SECONDS - int(time.time() % WINDOW_SECONDS),
        )

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()