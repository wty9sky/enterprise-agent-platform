"""AgentState 持久化。

Agent 进程必须是可以随手丢弃的：每个副本按 ``(org, user, agent, session)``
载入同一份 ``AgentState`` blob，一轮结束后再写回。生产后端是 Redis；没有
Redis 时退到文件后端，演示环境照样能跑。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Protocol

from app.config import settings


class StateStore(Protocol):
    name: str

    async def get(self, key: str) -> dict[str, Any] | None: ...
    async def put(self, key: str, payload: dict[str, Any]) -> None: ...
    async def delete(self, key: str) -> None: ...
    async def ping(self) -> bool: ...


class RedisStateStore:
    name = "redis"

    def __init__(self, url: str, ttl_seconds: int = 7 * 24 * 3600) -> None:
        from redis.asyncio import Redis

        self._redis = Redis.from_url(url, decode_responses=True, socket_connect_timeout=2)
        self._ttl = ttl_seconds

    @staticmethod
    def _key(key: str) -> str:
        return f"agentplatform:state:{key}"

    async def get(self, key: str) -> dict[str, Any] | None:
        raw = await self._redis.get(self._key(key))
        return json.loads(raw) if raw else None

    async def put(self, key: str, payload: dict[str, Any]) -> None:
        await self._redis.set(self._key(key), json.dumps(payload, ensure_ascii=False), ex=self._ttl)

    async def delete(self, key: str) -> None:
        await self._redis.delete(self._key(key))

    async def ping(self) -> bool:
        try:
            return bool(await self._redis.ping())
        except Exception:
            return False

    async def close(self) -> None:
        await self._redis.aclose()


class FileStateStore:
    name = "file"

    def __init__(self, root: Path) -> None:
        self._root = root
        self._root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode()).hexdigest()[:24]
        safe = "".join(ch if ch.isalnum() else "-" for ch in key)[:60]
        return self._root / f"{safe}.{digest}.json"

    async def get(self, key: str) -> dict[str, Any] | None:
        path = self._path(key)
        if not path.exists():
            return None
        return await asyncio.to_thread(lambda: json.loads(path.read_text(encoding="utf-8")))

    async def put(self, key: str, payload: dict[str, Any]) -> None:
        path = self._path(key)
        data = json.dumps(payload, ensure_ascii=False)

        def _write() -> None:
            fd, tmp = tempfile.mkstemp(dir=str(self._root), suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(data)
            os.replace(tmp, path)

        await asyncio.to_thread(_write)

    async def delete(self, key: str) -> None:
        path = self._path(key)
        if path.exists():
            await asyncio.to_thread(path.unlink)

    async def ping(self) -> bool:
        return True


async def build_state_store() -> StateStore:
    """Redis 可达就用 Redis，否则退回文件系统。"""
    if settings.state_backend in ("auto", "redis"):
        try:
            store = RedisStateStore(settings.redis_url, settings.state_ttl_seconds)
            if await store.ping():
                return store
            await store.close()
        except Exception:
            pass
        if settings.state_backend == "redis":
            raise RuntimeError(f"REDIS_URL is set to redis but {settings.redis_url} is unreachable")
    root = settings.workspace_root.parent / "state"
    return FileStateStore(root)