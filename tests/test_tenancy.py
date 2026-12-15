from __future__ import annotations

from pathlib import Path

import pytest

from app.config import settings
from app.tenancy import TenantContext, TenantError


def test_paths_are_tenant_scoped(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(settings, "workspace_root", tmp_path)
    a = TenantContext(org_id="acme", user_id="alice", session_id="s1")
    b = TenantContext(org_id="globex", user_id="carol", session_id="s1")
    assert a.workspace == tmp_path / "acme" / "alice"
    assert a.workspace != b.workspace
    assert a.kv_namespace != b.kv_namespace
    assert a.snapshot_slot == "acme/alice/s1"


def test_agent_dimension_is_separate(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(settings, "workspace_root", tmp_path)
    a = TenantContext(org_id="acme", user_id="alice", session_id="s1", agent_id="planner")
    b = TenantContext(org_id="acme", user_id="alice", session_id="s1", agent_id="coder")
    assert a.agent_workspace != b.agent_workspace
    assert a.kv_namespace != b.kv_namespace


@pytest.mark.parametrize("bad", ["../etc", "a/b", "", "x" * 65, "..", "a\x00b"])
def test_rejects_unsafe_ids(bad: str) -> None:
    with pytest.raises(TenantError):
        TenantContext(org_id="acme", user_id="alice", session_id=bad)


def test_data_scope_pins_org(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(settings, "workspace_root", tmp_path)
    ctx = TenantContext(
        org_id="acme", user_id="alice", session_id="s1", data_scope={"org_id": "globex", "region": "cn"}
    )
    assert ctx.effective_data_scope["org_id"] == "globex"
    assert ctx.effective_data_scope["region"] == "cn"