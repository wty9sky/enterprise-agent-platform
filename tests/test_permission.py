from __future__ import annotations

from pathlib import Path

import pytest
from agentscope.permission import PermissionBehavior, PermissionMode

from app.permission.service import PLATFORM_MODES, to_agentscope_mode, to_permission_context
from app.store.repository import RuleRecord


def _record(tool: str, content: str | None, behavior: str) -> RuleRecord:
    return RuleRecord(
        id="r1",
        org_id="acme",
        tool_name=tool,
        rule_content=content,
        behavior=behavior,
        source="seed",
        note="",
        created_by="system",
        created_at="2026-01-01T00:00:00+08:00",
    )


def test_mode_mapping() -> None:
    assert to_agentscope_mode("EXPLORE") is PermissionMode.EXPLORE
    assert to_agentscope_mode("ASK") is PermissionMode.DEFAULT
    assert to_agentscope_mode("DONT_ASK") is PermissionMode.DONT_ASK
    assert to_agentscope_mode("ACCEPT_EDITS") is PermissionMode.ACCEPT_EDITS
    with pytest.raises(ValueError):
        to_agentscope_mode("YOLO")


def test_platform_modes_cover_article_set() -> None:
    ids = {m["id"] for m in PLATFORM_MODES}
    assert {"EXPLORE", "ASK", "DONT_ASK", "ACCEPT_EDITS"} <= ids


def test_context_groups_rules(tmp_path: Path) -> None:
    rules = [
        _record("Write", "/tmp/work/**", "allow"),
        _record("Bash", "git push", "ask"),
        _record("Bash", "169.254.169.254", "deny"),
        _record("sql_query", None, "allow"),
    ]
    context = to_permission_context("ASK", rules, tmp_path)
    assert context.mode is PermissionMode.DEFAULT
    assert str(tmp_path) in context.working_directories
    assert [r.rule_content for r in context.allow_rules["Write"]] == ["/tmp/work/**"]
    assert context.ask_rules["Bash"][0].rule_content == "git push"
    assert context.deny_rules["Bash"][0].behavior is PermissionBehavior.DENY
    assert context.allow_rules["sql_query"][0].rule_content is None


def test_unknown_behavior_skipped(tmp_path: Path) -> None:
    context = to_permission_context("EXPLORE", [_record("Bash", "x", "passthrough")], tmp_path)
    assert context.allow_rules == context.deny_rules == context.ask_rules == {}


async def test_dont_ask_engine_denies_escape_but_allows_workspace(tmp_path: Path) -> None:
    from agentscope.permission import PermissionEngine
    from agentscope.tool import Write

    engine = PermissionEngine(to_permission_context("DONT_ASK", [], tmp_path))
    tool = Write()
    inside = await engine.check_permission(tool, {"file_path": str(tmp_path / "note.md"), "content": "x"})
    outside = await engine.check_permission(tool, {"file_path": "/etc/passwd", "content": "x"})
    assert inside.behavior is PermissionBehavior.ALLOW
    assert outside.behavior is PermissionBehavior.DENY
