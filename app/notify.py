"""审批通知：webhook + 邮件。

审批挂起时，值班主任不一定盯着控制台，所以把「有审批等你」推出去。两条通道：

- Webhook：POST 一份 JSON（企微/飞书/钉钉的机器人、内部工单系统都能接）；
- 邮件：SMTP，发到值班邮箱。

通知是"尽力而为"：失败只记日志与审计，绝不影响审批本身的挂起与恢复。
租户可以在租户设置里配自己的 webhook，覆盖平台默认地址。
"""

from __future__ import annotations

import asyncio
import json
import logging
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any

import httpx

from app.config import settings

logger = logging.getLogger("agentplatform.notify")


@dataclass
class NotifyResult:
    channel: str
    ok: bool
    detail: str = ""


class NotificationService:
    def __init__(self, audit: Any = None, org_settings: Any = None) -> None:
        self.audit = audit
        self.org_settings = org_settings
        self._tasks: set[asyncio.Task[Any]] = set()

    # ---- 对外入口 ------------------------------------------------------
    async def approval_required(
        self, *, org_id: str, user_id: str, session_id: str, approval: dict[str, Any]
    ) -> list[NotifyResult]:
        """审批挂起时调用；返回各通道结果（同步等待，调用方可用后台任务包装）。"""
        if not settings.notify_enabled:
            return []
        payload = {
            "event": "approval.required",
            "orgId": org_id,
            "userId": user_id,
            "sessionId": session_id,
            "approvalId": approval.get("id"),
            "replyId": approval.get("replyId"),
            "expiresAt": approval.get("expiresAt"),
            "toolCalls": [
                {
                    "name": call.get("name"),
                    "target": call.get("target"),
                    "input": (call.get("input") or "")[:500],
                }
                for call in (approval.get("payload") or {}).get("toolCalls", [])
            ],
            "message": "Agent 有一批工具调用等待人工审批",
        }
        results = await self.dispatch(payload, org_id)
        await self._audit(org_id, user_id, session_id, payload, results)
        return results

    def approval_required_background(
        self, *, org_id: str, user_id: str, session_id: str, approval: dict[str, Any]
    ) -> None:
        """不阻塞本轮：丢到后台任务里发。"""
        if not settings.notify_enabled:
            return
        task = asyncio.create_task(
            self.approval_required(
                org_id=org_id, user_id=user_id, session_id=session_id, approval=approval
            )
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def dispatch(self, payload: dict[str, Any], org_id: str | None = None) -> list[NotifyResult]:
        """把一条通知发到所有已配置通道。"""
        results: list[NotifyResult] = []
        webhook = await self._webhook_for(org_id)
        if webhook:
            results.append(await self._send_webhook(webhook, payload))
        if self._smtp_ready():
            results.append(await self._send_email(payload))
        return results

    async def test(self, org_id: str | None = None) -> list[NotifyResult]:
        return await self.dispatch(
            {
                "event": "notify.test",
                "orgId": org_id,
                "message": "这是一条测试通知，收到即表示通道配置正确",
            },
            org_id,
        )

    async def shutdown(self) -> None:
        for task in list(self._tasks):
            task.cancel()

    # ---- 通道实现 ------------------------------------------------------
    async def _webhook_for(self, org_id: str | None) -> str:
        if org_id and self.org_settings is not None:
            try:
                row = await self.org_settings.get(org_id)
                if row.get("notifyWebhook"):
                    return str(row["notifyWebhook"])
            except Exception:
                logger.debug("读取租户 webhook 失败", exc_info=True)
        return settings.notify_webhook_url

    async def _send_webhook(self, url: str, payload: dict[str, Any]) -> NotifyResult:
        try:
            async with httpx.AsyncClient(timeout=settings.notify_timeout_seconds) as client:
                response = await client.post(url, json=payload)
            ok = 200 <= response.status_code < 300
            return NotifyResult("webhook", ok, f"HTTP {response.status_code}")
        except Exception as exc:
            return NotifyResult("webhook", False, f"{type(exc).__name__}: {exc}")

    def _smtp_ready(self) -> bool:
        return bool(settings.smtp_host and settings.smtp_to)

    async def _send_email(self, payload: dict[str, Any]) -> NotifyResult:
        subject = (
            f"[Agent 平台] 待审批：{payload.get('orgId')} / {len(payload.get('toolCalls') or [])} 个工具调用"
        )
        body = "\n".join(
            [
                f"组织：{payload.get('orgId')}",
                f"用户：{payload.get('userId')}",
                f"会话：{payload.get('sessionId')}",
                f"审批 ID：{payload.get('approvalId')}",
                f"过期时间：{payload.get('expiresAt')}",
                "",
                "工具调用：",
                *[
                    f"- {call.get('name')} → {call.get('target') or ''}"
                    for call in (payload.get("toolCalls") or [])
                ],
                "",
                "请登录控制台处理。",
            ]
        )
        message = EmailMessage()
        message["From"] = settings.smtp_from or settings.smtp_user
        message["To"] = settings.smtp_to
        message["Subject"] = subject
        message.set_content(body)

        def _send() -> None:
            if settings.smtp_use_ssl:
                client = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=10)
            else:
                client = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10)
            try:
                if settings.smtp_user:
                    client.login(settings.smtp_user, settings.smtp_password)
                client.send_message(message)
            finally:
                client.quit()

        try:
            await asyncio.to_thread(_send)
            return NotifyResult("email", True, settings.smtp_to)
        except Exception as exc:
            return NotifyResult("email", False, f"{type(exc).__name__}: {exc}")

    async def _audit(
        self,
        org_id: str,
        user_id: str,
        session_id: str,
        payload: dict[str, Any],
        results: list[NotifyResult],
    ) -> None:
        if self.audit is None:
            return
        for result in results:
            try:
                await self.audit.add(
                    org_id=org_id,
                    user_id=user_id,
                    session_id=session_id,
                    agent_id="notify",
                    event="notify.sent" if result.ok else "notify.failed",
                    action="notify",
                    target=result.channel,
                    decision="allow" if result.ok else "deny",
                    stage="notify",
                    ok=result.ok,
                    detail=result.detail[:400],
                )
            except Exception:
                logger.debug("通知审计写入失败", exc_info=True)


def mask_webhook(url: str) -> str:
    """日志里不打印完整 webhook（可能带 token）。"""
    if not url:
        return ""
    if len(url) <= 24:
        return url[:6] + "…"
    return url[:16] + "…" + url[-4:]


def webhook_payload_preview(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False)[:300]