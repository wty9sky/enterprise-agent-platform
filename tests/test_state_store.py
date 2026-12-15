from __future__ import annotations

from pathlib import Path

from app.store.state import FileStateStore


async def test_roundtrip(tmp_path: Path) -> None:
    store = FileStateStore(tmp_path)
    payload = {"session_id": "s1", "context": [{"role": "user", "text": "你好"}]}
    await store.put("agent:acme:alice:default:s1", payload)
    assert await store.get("agent:acme:alice:default:s1") == payload
    assert await store.get("missing") is None
    await store.delete("agent:acme:alice:default:s1")
    assert await store.get("agent:acme:alice:default:s1") is None


async def test_names_are_isolated(tmp_path: Path) -> None:
    store = FileStateStore(tmp_path)
    await store.put("agent:acme:alice:default:s1", {"owner": "alice"})
    await store.put("agent:globex:carol:default:s1", {"owner": "carol"})
    assert (await store.get("agent:acme:alice:default:s1"))["owner"] == "alice"
    assert (await store.get("agent:globex:carol:default:s1"))["owner"] == "carol"