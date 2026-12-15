from __future__ import annotations

import sys
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings
from app.governance.rate_limit import TenantRateLimiter
from app.locks import SessionLockManager
from app.permission.service import PermissionService
from app.runtime.harness import AgentRuntime
from app.runtime.workspace import WorkspacePool
from app.seed import seed_business_db
from app.store.db import Database
from app.plans import PlanService
from app.skills import SkillService
from app.models_registry import ModelRegistry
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
from app.subagents import SubagentService
from app.memory import MemoryService
from app.teams import TeamService
from app.vector import EmbeddingRepository, VectorService
from app.usage import UsageService
from app.store.state import FileStateStore
from app.tenancy import TenantContext
from tests.fake_model import FakeChatModel


@dataclass
class Env:
    runtime: AgentRuntime
    db: Database
    tenants: TenantRepository
    rules: RuleRepository
    skills: SkillRepository
    audit: AuditRepository
    approvals: ApprovalRepository
    sessions: SessionRepository
    state: FileStateStore
    root: Path
    plans: Any = None
    accounts: Any = None
    tokens: Any = None
    invites: Any = None
    subagent_runs: Any = None
    model_repo: Any = None
    org_settings: Any = None
    skill_service: Any = None
    usage: Any = None
    memory: Any = None
    teams: Any = None
    vector: Any = None
    embeddings: Any = None

    def ctx(self, org: str = "acme", user: str = "alice", session: str = "s-test") -> TenantContext:
        return TenantContext(org_id=org, user_id=user, session_id=session)


async def collect(stream: AsyncIterator[dict[str, Any]]) -> list[dict[str, Any]]:
    return [event async for event in stream]


@pytest.fixture()
async def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Env]:
    workspaces = tmp_path / "workspaces"
    monkeypatch.setattr(settings, "workspace_root", workspaces)
    monkeypatch.setattr(settings, "snapshot_root", tmp_path / "snapshots")
    monkeypatch.setattr(settings, "skills_root", tmp_path / "skills")
    monkeypatch.setattr(settings, "business_db_path", tmp_path / "business.db")
    monkeypatch.setattr(settings, "db_backend", "sqlite")
    monkeypatch.setattr(settings, "sqlite_path", tmp_path / "platform.db")

    db = Database()
    await db.connect()
    tenants = TenantRepository(db)
    rules = RuleRepository(db)
    skills = SkillRepository(db, tmp_path / "skills")
    audit = AuditRepository(db)
    approvals = ApprovalRepository(db)
    sessions = SessionRepository(db)
    mcp = McpRepository(db)
    accounts = AccountRepository(db)
    tokens = TokenRepository(db)
    invites = InviteRepository(db)
    plans = PlanRepository(db)
    subagent_runs = SubagentRepository(db)
    org_settings = OrgSettingsRepository(db)
    model_repo = ModelRepository(db)
    permissions = PermissionService(tenants, rules)
    store = FileStateStore(tmp_path / "state")
    limiter = TenantRateLimiter(limit=10_000, redis_url="redis://127.0.0.1:1/0")
    await limiter.init()
    session_locks = SessionLockManager(redis_url="redis://127.0.0.1:1/0")
    await session_locks.init()

    await tenants.ensure_demo()
    for tenant in await tenants.list():
        await rules.seed_defaults(tenant["orgId"])
    seed_business_db(tmp_path / "business.db")

    skill_service = SkillService(skills, "postgres", org_settings)
    usage_service = UsageService(db, org_settings)
    memory_service = MemoryService(db)
    team_service = TeamService(db, None)
    embeddings_repo = EmbeddingRepository(db)
    vector_service = VectorService(db, embeddings_repo, knowledge_dir=tmp_path / "knowledge")
    runtime = AgentRuntime(
        model=FakeChatModel(),
        tenants=tenants,
        permissions=permissions,
        skills=skills,
        approvals=approvals,
        sessions=sessions,
        audit=audit,
        mcp=mcp,
        models=ModelRegistry(model_repo, org_settings),
        locks=session_locks,
        usage=usage_service,
        memory=memory_service,
        teams=None,
        vector=vector_service,
        plans=PlanService(plans, sessions),
        subagents=None,
        org_settings=org_settings,
        state_store=store,
        workspaces=WorkspacePool(),
        rate_limiter=limiter,
    )
    runtime.subagents = SubagentService(
        model=FakeChatModel(),
        state_store=store,
        runs=subagent_runs,
        skills=skill_service,
        audit=audit,
        permissions=permissions,
    )
    team_service.subagents = runtime.subagents
    runtime.teams = team_service
    environment = Env(
        runtime=runtime,
        db=db,
        tenants=tenants,
        rules=rules,
        skills=skills,
        audit=audit,
        approvals=approvals,
        sessions=sessions,
        state=store,
        plans=plans,
        accounts=accounts,
        tokens=tokens,
        invites=invites,
        subagent_runs=subagent_runs,
        model_repo=model_repo,
        org_settings=org_settings,
        skill_service=skill_service,
        usage=usage_service,
        memory=memory_service,
        teams=team_service,
        vector=vector_service,
        embeddings=embeddings_repo,
        root=tmp_path,
    )
    try:
        yield environment
    finally:
        await runtime.workspaces.close()
        await limiter.close()
        await session_locks.close()
        await db.close()