"""技能后端：Postgres / Git / ConfigMap 三种实现。"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from app.skills import SkillService


async def test_postgres_backend_materializes_skill_file(env) -> None:
    await env.skill_service.upsert(
        "acme", "tenant-report", "按租户统计订单", "# 步骤\n1. 查订单\n", created_by="test"
    )
    rows = await env.skill_service.list("acme")
    assert any(row["name"] == "tenant-report" for row in rows)
    skill_md = env.root / "skills" / "acme" / "tenant-report" / "SKILL.md"
    assert skill_md.exists()
    assert "name: tenant-report" in skill_md.read_text(encoding="utf-8")


@pytest.mark.skipif(shutil.which("git") is None, reason="本机没有 git")
async def test_git_backend_commits(tmp_path: Path, env, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "skill-repo"
    monkeypatch.setattr(env.skill_service, "git_root", repo)
    service = SkillService(env.skills, "git")
    service.git_root = repo
    service.configmap_root = tmp_path / "cm"

    await service.upsert("acme", "refund-flow", "退款处理流程", "# 步骤\n1. 核对订单\n", created_by="test")
    assert (repo / "acme" / "refund-flow" / "SKILL.md").exists()
    log = subprocess.run(
        ["git", "-C", str(repo), "log", "--oneline"], capture_output=True, text=True
    )
    assert log.returncode == 0
    assert "refund-flow" in log.stdout

    history = await service.git_history("acme", "refund-flow")
    assert history and history[0]["message"].startswith("skill(acme)")


async def test_configmap_backend_writes_manifest(tmp_path: Path, env) -> None:
    service = SkillService(env.skills, "configmap")
    service.git_root = tmp_path / "git"
    service.configmap_root = tmp_path / "cm"
    await service.upsert("acme", "order-audit", "订单核对", "# 核对\n- 查状态\n", created_by="test")
    manifest = tmp_path / "cm" / "acme-skills.yaml"
    assert manifest.exists()
    text = manifest.read_text(encoding="utf-8")
    assert "kind: ConfigMap" in text
    assert "name: acme-skills" in text
    assert "order-audit.md" in text

    await service.delete("acme", "order-audit")
    assert "order-audit.md" not in manifest.read_text(encoding="utf-8")


async def test_backend_follows_org_settings(env) -> None:
    await env.org_settings.set("acme", skill_backend="configmap")
    service = SkillService(env.skills, "postgres", env.org_settings)
    service.configmap_root = env.root / "cm"
    assert await service.backend_for("acme") == "configmap"
    await service.upsert("acme", "via-configmap", "走配置的租户", "# x\n")
    assert (env.root / "cm" / "acme-skills.yaml").exists()