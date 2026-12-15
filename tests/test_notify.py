"""审批通知：webhook 成功/失败、租户覆盖、审计留痕。"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.config import settings
from app.notify import NotificationService


class _Collector(BaseHTTPRequestHandler):
    received: list[dict] = []
    status = 200

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("content-length", "0"))
        body = self.rfile.read(length)
        try:
            _Collector.received.append(json.loads(body))
        except Exception:
            _Collector.received.append({"raw": body.decode("utf-8", "ignore")})
        self.send_response(_Collector.status)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *args) -> None:  # 静音
        pass


@pytest.fixture()
def webhook_server():
    server = HTTPServer(("127.0.0.1", 0), _Collector)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    _Collector.received = []
    _Collector.status = 200
    yield f"http://127.0.0.1:{server.server_port}/hook"
    server.shutdown()


async def test_webhook_delivers_payload(env, webhook_server, monkeypatch) -> None:
    monkeypatch.setattr(settings, "notify_enabled", True)
    monkeypatch.setattr(settings, "notify_webhook_url", webhook_server)
    notifier = NotificationService(audit=env.audit, org_settings=env.org_settings)
    results = await notifier.approval_required(
        org_id="acme",
        user_id="alice",
        session_id="s1",
        approval={
            "id": "ap-1",
            "replyId": "r-1",
            "expiresAt": "2026-01-01T00:00:00+08:00",
            "payload": {"toolCalls": [{"name": "Write", "target": "/tmp/x", "input": "{}"}]},
        },
    )
    assert results and results[0].ok is True
    assert _Collector.received
    payload = _Collector.received[0]
    assert payload["event"] == "approval.required"
    assert payload["approvalId"] == "ap-1"
    assert payload["toolCalls"][0]["name"] == "Write"

    rows = await env.audit.list("acme", 10)
    assert any(row["event"] == "notify.sent" for row in rows)


async def test_webhook_failure_is_audited(env, webhook_server, monkeypatch) -> None:
    monkeypatch.setattr(settings, "notify_enabled", True)
    monkeypatch.setattr(settings, "notify_webhook_url", webhook_server)
    _Collector.status = 500
    notifier = NotificationService(audit=env.audit, org_settings=env.org_settings)
    results = await notifier.approval_required(
        org_id="acme", user_id="alice", session_id="s2", approval={"id": "ap-2", "payload": {}}
    )
    assert results and results[0].ok is False
    rows = await env.audit.list("acme", 10)
    assert any(row["event"] == "notify.failed" for row in rows)


async def test_org_webhook_overrides_global(env, webhook_server, monkeypatch) -> None:
    monkeypatch.setattr(settings, "notify_enabled", True)
    monkeypatch.setattr(settings, "notify_webhook_url", "http://127.0.0.1:9/never")
    await env.org_settings.set("globex", notify_webhook=webhook_server)
    notifier = NotificationService(audit=env.audit, org_settings=env.org_settings)
    results = await notifier.dispatch({"event": "notify.test"}, "globex")
    assert results and results[0].ok is True


async def test_disabled_means_no_calls(env, monkeypatch) -> None:
    monkeypatch.setattr(settings, "notify_enabled", False)
    notifier = NotificationService(audit=env.audit, org_settings=env.org_settings)
    results = await notifier.approval_required(
        org_id="acme", user_id="alice", session_id="s3", approval={"id": "ap-3", "payload": {}}
    )
    assert results == []
