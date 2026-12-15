"""Workspace 生命周期。

workspace 是 Agent 的磁盘身份：文件、offload 下来的工具结果和技能脚本都在
这里，路径由租户键派生。同一进程内，同一 org/user 的所有会话共用一个实例；
里面能放的东西都能从状态存储重建，不构成第二份真相。
"""

from __future__ import annotations

import asyncio

from agentscope.workspace import DockerWorkspace, LocalWorkspace, WorkspaceBase

from app.config import settings
from app.tenancy import TenantContext


class WorkspacePool:
    def __init__(self) -> None:
        self._items: dict[str, WorkspaceBase] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    @staticmethod
    def key(ctx: TenantContext) -> str:
        return f"{ctx.org_id}/{ctx.user_id}"

    async def acquire(self, ctx: TenantContext) -> WorkspaceBase:
        key = self.key(ctx)
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            existing = self._items.get(key)
            if existing is not None and getattr(existing, "is_alive", True):
                return existing
            workspace = self._build(ctx)
            await workspace.initialize()
            self._items[key] = workspace
            return workspace

    def _build(self, ctx: TenantContext) -> WorkspaceBase:
        ctx.ensure_dirs()
        workspace_id = f"{ctx.org_id}:{ctx.user_id}"
        if settings.workspace_backend == "docker":
            return DockerWorkspace(
                workspace_id=workspace_id,
                base_image=settings.sandbox_image,
                host_workdir=str(ctx.workspace),
            )
        return LocalWorkspace(workdir=str(ctx.workspace), workspace_id=workspace_id)

    async def close(self) -> None:
        for workspace in self._items.values():
            try:
                await workspace.close()
            except Exception:
                pass
        self._items.clear()


workspace_pool = WorkspacePool()