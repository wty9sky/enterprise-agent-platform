"""组合根。

所有组件只在 lifespan 里构造一次，通过 ``app.state.platform`` 共享：没有
模块级全局变量，没有隐藏的连接池，进程无论是开发服务器还是线上副本，装配
顺序都一致。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import agentscope

from app.config import settings
from app.governance.rate_limit import TenantRateLimiter
from app.locks import SessionLockManager
from app.model_config import ModelConfigStore
from app.models_registry import ModelRegistry
from app.permission.service import PermissionService
from app.runtime.harness import AgentRuntime
from app.plans import PlanService
from app.notify import NotificationService
from app.memory import MemoryService
from app.teams import TeamService
from app.vector import EmbeddingRepository, VectorService
from app.usage import UsageService
from app.runtime.workspace import WorkspacePool
from app.skills import SkillService
from app.subagents import SubagentService
from app.seed import seed_all
from app.store.db import database
from app.store.repository import (
    AccountRepository,
    ModelRepository,
    ApprovalRepository,
    AuditRepository,
    InviteRepository,
    McpRepository,
    OrgSettingsRepository,
    PlanRepository,
    RuleRepository,
    SessionRepository,
    SkillRepository,
    SubagentRepository,
    TenantRepository,
    TokenRepository,
)
from app.store.state import build_state_store

logger = logging.getLogger("agentplatform")


@dataclass
class Platform:
    db: Any = field(default_factory=lambda: database)
    tenants: TenantRepository = field(init=False)
    rules: RuleRepository = field(init=False)
    skills: SkillRepository = field(init=False)
    audit: AuditRepository = field(init=False)
    approvals: ApprovalRepository = field(init=False)
    sessions: SessionRepository = field(init=False)
    mcp: McpRepository = field(init=False)
    accounts: AccountRepository = field(init=False)
    model_repo: ModelRepository = field(init=False)
    models: ModelRegistry = field(init=False)
    tokens: TokenRepository = field(init=False)
    invites: InviteRepository = field(init=False)
    plans: PlanRepository = field(init=False)
    subagents: SubagentRepository = field(init=False)
    org_settings: OrgSettingsRepository = field(init=False)
    auth: Any = None
    permissions: PermissionService = field(init=False)
    state_store: Any = None
    limiter: TenantRateLimiter = field(default_factory=TenantRateLimiter)
    session_locks: SessionLockManager = field(default_factory=SessionLockManager)
    model_store: ModelConfigStore = field(init=False)
    model: Any = None
    workspaces: WorkspacePool = field(default_factory=WorkspacePool)
    runtime: AgentRuntime = field(init=False)
    tenants_list: list[dict[str, Any]] = field(default_factory=list)

    async def startup(self) -> None:
        await self.db.connect()
        self.tenants = TenantRepository(self.db)
        self.rules = RuleRepository(self.db)
        self.skills = SkillRepository(self.db, settings.skills_root)
        self.audit = AuditRepository(self.db)
        self.approvals = ApprovalRepository(self.db)
        self.sessions = SessionRepository(self.db)
        self.mcp = McpRepository(self.db)
        self.accounts = AccountRepository(self.db)
        self.model_repo = ModelRepository(self.db)
        self.tokens = TokenRepository(self.db)
        self.invites = InviteRepository(self.db)
        self.plans = PlanRepository(self.db)
        self.subagents = SubagentRepository(self.db)
        self.org_settings = OrgSettingsRepository(self.db)
        self.permissions = PermissionService(self.tenants, self.rules)
        self.skill_service = SkillService(self.skills, settings.skill_backend, self.org_settings)
        self.plan_service = PlanService(self.plans, self.sessions)
        self.usage = UsageService(self.db, self.org_settings)
        self.notifier = NotificationService(audit=self.audit, org_settings=self.org_settings)
        self.memory = MemoryService(self.db)

        # 凭据加密：把历史明文密钥就地迁移成密文
        from app.crypto import migrate_plaintext_secrets

        await migrate_plaintext_secrets(self.db)

        await self.tenants.ensure_demo()
        await self.org_settings.get("acme")

        # 鉴权：账号/令牌/邀请
        from app.auth.service import AuthService

        self.auth = AuthService(
            accounts=self.accounts,
            tokens=self.tokens,
            invites=self.invites,
            tenants=self.tenants,
            rules=self.rules,
            skills=self.skills,
            org_settings=self.org_settings,
            audit=self.audit,
        )
        bootstrap = await self.auth.bootstrap_platform_admin()
        if bootstrap:
            self._write_bootstrap_credentials(bootstrap)

        self.state_store = await build_state_store()
        await self.limiter.init()
        await self.session_locks.init()

        # 大模型：注册表 + 旧 YAML 一次性导入（必须在 seed 之前，seed 会做示例分配）
        self.model_store = ModelConfigStore(settings.model_config_path)
        self.models = ModelRegistry(self.model_repo, self.org_settings, self.model_store)
        try:
            await self.models.import_legacy_yaml()
        except Exception as exc:
            logger.error("导入 platform.yaml 失败：%s", exc)
        self.model = None

        await seed_all(self)

        # 团队 / 向量：运行时装配前先就绪
        self.teams = TeamService(self.db, None)
        self.embeddings = EmbeddingRepository(self.db)
        self.vector = VectorService(self.db, self.embeddings)

        self.runtime = AgentRuntime(
            model=self.model,
            models=self.models,
            tenants=self.tenants,
            permissions=self.permissions,
            skills=self.skills,
            approvals=self.approvals,
            sessions=self.sessions,
            audit=self.audit,
            mcp=self.mcp,
            locks=self.session_locks,
            usage=self.usage,
            notifier=self.notifier,
            memory=self.memory,
            teams=None,
            vector=self.vector,
            plans=self.plan_service,
            subagents=None,
            org_settings=self.org_settings,
            state_store=self.state_store,
            workspaces=self.workspaces,
            rate_limiter=self.limiter,
        )
        self.runtime.subagents = SubagentService(
            model=None,
            models=self.models,
            state_store=self.state_store,
            runs=self.subagents,
            skills=self.skill_service,
            audit=self.audit,
            permissions=self.permissions,
        )
        self.teams.subagents = self.runtime.subagents
        self.runtime.teams = self.teams
        # pgvector 可用时补齐向量列与索引（SQLite 自动跳过）
        try:
            await self.db.ensure_vector_column()
        except Exception:
            logger.warning("向量列初始化失败，检索将使用 Python 余弦", exc_info=True)
        if not settings.auth_enabled:
            logger.warning("AUTH_ENABLED=false：所有请求将以本地管理员身份放行，仅限本机调试")
        logger.info(
            "平台就绪：数据库=%s 状态=%s 模型=%s",
            self.db.dialect,
            getattr(self.state_store, "name", "unknown"),
            (await self.models.describe(None))["model"]["name"] if (await self.models.describe(None))["configured"] else "未配置",
        )

    async def _model_status(self) -> dict[str, Any]:
        """健康检查用的模型概览：只给数量与默认模型名，不暴露密钥。"""
        described = await self.models.describe(None)
        return {
            "configured": described["configured"],
            "offline": False,
            "total": described["total"],
            "provider": (described.get("model") or {}).get("provider"),
            "name": (described.get("model") or {}).get("name"),
            "model": (described.get("model") or {}).get("model"),
        }

    @property
    def settings(self):
        """把全局配置挂到平台对象上，方便管理接口读取默认值。"""
        return settings

    @staticmethod
    def _write_bootstrap_credentials(info: dict[str, Any]) -> None:
        """首次创建的平台管理员口令落一份 600 权限的文件，避免只打在日志里。"""
        from app.config import BASE_DIR

        path = BASE_DIR / "data" / "bootstrap-credentials.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "平台管理员账号（首次启动生成）\n"
            f"邮箱：{info['email']}\n"
            f"口令：{info['password']}\n"
            "登录后请立即修改口令，并删除本文件。\n",
            encoding="utf-8",
        )
        try:
            path.chmod(0o600)
        except OSError:
            pass
        logger.warning("已创建平台管理员 %s，口令见 %s", info["email"], path)

    async def shutdown(self) -> None:
        await self.workspaces.close()
        await self.notifier.shutdown()
        for closable in (self.state_store, self.limiter, self.session_locks, self.db):
            close = getattr(closable, "close", None)
            if close is not None:
                try:
                    await close()
                except Exception:
                    pass

    async def health(self) -> dict[str, Any]:
        db_ok = await self.db.ping()
        state_name = getattr(self.state_store, "name", "unknown")
        state_ok = await self.state_store.ping() if self.state_store else False
        return {
            "status": "ok" if db_ok and state_ok else "degraded",
            "app": settings.app_name,
            "version": "0.1.0",
            "agentscopeVersion": agentscope.__version__,
            "backends": {
                "database": self.db.dialect,
                "databaseNote": getattr(self.db, "reason", ""),
                "state": state_name,
                "rateLimiter": self.limiter.backend,
                "sessionLock": self.session_locks.backend,
                "workspace": settings.workspace_backend,
                "skillRepository": self.db.dialect,
            },
            "checks": {"database": db_ok, "stateStore": state_ok},
            "model": {
                **(await self._model_status()),
                "configPath": str(settings.model_config_path),
            },
            "permissionMode": settings.agent_permission_mode,
            "limits": {
                "tenantRequestsPerMinute": settings.tenant_qps_limit,
                "maxContextTokens": settings.agent_max_context_tokens,
                "compactionThreshold": settings.agent_compact_threshold,
                "toolResultEvictionChars": settings.tool_result_eviction_chars,
                "maxSteps": settings.agent_max_steps,
            },
        }