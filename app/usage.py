"""租户用量记账与配额。

两层记录：
- `plat_usage`：逐轮明细（谁、哪个会话、哪个模型、多少 token、多少钱），用于审计与对账；
- `plat_usage_daily`：按 (租户, 日期, 模型) 聚合，用于看板与配额判断。

配额是"自然月"口径：`monthly_token_quota` / `monthly_cost_quota`，0 表示不限额。
超限时 `check_quota()` 返回不允许，上层直接拒绝本轮并给出可读原因。
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.store.repository import OrgSettingsRepository
from app.tenancy import TenantContext

logger = logging.getLogger("agentplatform.usage")


class UsageService:
    def __init__(self, db, org_settings: OrgSettingsRepository) -> None:
        self.db = db
        self.org_settings = org_settings

    # ---- 记账 ----------------------------------------------------------
    async def record(
        self,
        ctx: TenantContext,
        *,
        model_id: str | None,
        model_name: str = "",
        input_tokens: int = 0,
        output_tokens: int = 0,
        price_input_per_mtok: float = 0.0,
        price_output_per_mtok: float = 0.0,
    ) -> dict[str, Any]:
        """写一条明细并累加当日聚合；金额按每百万 token 单价换算。"""
        cost = (
            input_tokens / 1_000_000 * float(price_input_per_mtok or 0)
            + output_tokens / 1_000_000 * float(price_output_per_mtok or 0)
        )
        now = datetime.now(timezone.utc).astimezone()
        day = now.strftime("%Y-%m-%d")
        stamp = now.isoformat(timespec="seconds")
        await self.db.execute(
            "INSERT INTO plat_usage (id, org_id, user_id, session_id, agent_id, model_id, model_name, "
            "input_tokens, output_tokens, cost, ts) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                uuid4().hex[:16],
                ctx.org_id,
                ctx.user_id,
                ctx.session_id,
                ctx.agent_id,
                model_id or "",
                model_name or "",
                int(input_tokens),
                int(output_tokens),
                cost,
                stamp,
            ),
        )
        # 按日聚合用 UPSERT，SQLite / PostgreSQL 都支持
        await self.db.execute(
            "INSERT INTO plat_usage_daily (org_id, day, model_id, model_name, requests, input_tokens, "
            "output_tokens, cost) VALUES (?, ?, ?, ?, 1, ?, ?, ?) "
            "ON CONFLICT (org_id, day, model_id) DO UPDATE SET "
            "requests = plat_usage_daily.requests + 1, "
            "input_tokens = plat_usage_daily.input_tokens + excluded.input_tokens, "
            "output_tokens = plat_usage_daily.output_tokens + excluded.output_tokens, "
            "cost = plat_usage_daily.cost + excluded.cost",
            (ctx.org_id, day, model_id or "", model_name or "", int(input_tokens), int(output_tokens), cost),
        )
        return {
            "inputTokens": int(input_tokens),
            "outputTokens": int(output_tokens),
            "cost": round(cost, 6),
            "day": day,
        }

    # ---- 查询 ----------------------------------------------------------
    async def month_totals(self, org_id: str, month: str | None = None) -> dict[str, Any]:
        month = month or datetime.now().strftime("%Y-%m")
        rows = await self.db.fetch(
            "SELECT u.model_id, u.model_name, COALESCE(m.provider, 'unknown') AS provider, "
            "SUM(u.requests) AS requests, SUM(u.input_tokens) AS input_tokens, "
            "SUM(u.output_tokens) AS output_tokens, SUM(u.cost) AS cost FROM plat_usage_daily u "
            "LEFT JOIN plat_models m ON m.id = u.model_id "
            "WHERE u.org_id = ? AND u.day LIKE ? GROUP BY u.model_id, u.model_name, provider",
            (org_id, f"{month}%"),
        )
        by_provider: dict[str, dict[str, Any]] = {}
        for row in rows:
            provider = str(row["provider"] or "unknown")
            bucket = by_provider.setdefault(
                provider,
                {"provider": provider, "requests": 0, "inputTokens": 0, "outputTokens": 0, "cost": 0.0},
            )
            bucket["requests"] += int(row["requests"] or 0)
            bucket["inputTokens"] += int(row["input_tokens"] or 0)
            bucket["outputTokens"] += int(row["output_tokens"] or 0)
            bucket["cost"] += float(row["cost"] or 0)
        return {
            "month": month,
            "requests": sum(int(row["requests"] or 0) for row in rows),
            "inputTokens": sum(int(row["input_tokens"] or 0) for row in rows),
            "outputTokens": sum(int(row["output_tokens"] or 0) for row in rows),
            "cost": round(sum(float(row["cost"] or 0) for row in rows), 6),
            "byModel": [
                {
                    "modelId": row["model_id"],
                    "modelName": row["model_name"],
                    "provider": row["provider"],
                    "requests": int(row["requests"] or 0),
                    "inputTokens": int(row["input_tokens"] or 0),
                    "outputTokens": int(row["output_tokens"] or 0),
                    "cost": round(float(row["cost"] or 0), 6),
                }
                for row in rows
            ],
            "byProvider": [
                {**bucket, "cost": round(bucket["cost"], 6)}
                for bucket in by_provider.values()
            ],
        }

    async def daily_series(self, org_id: str, days: int = 30) -> list[dict[str, Any]]:
        rows = await self.db.fetch(
            "SELECT day, SUM(requests) AS requests, SUM(input_tokens) AS input_tokens, "
            "SUM(output_tokens) AS output_tokens, SUM(cost) AS cost FROM plat_usage_daily "
            "WHERE org_id = ? GROUP BY day ORDER BY day DESC LIMIT ?",
            (org_id, max(1, min(days, 365))),
        )
        return [
            {
                "day": row["day"],
                "requests": int(row["requests"] or 0),
                "inputTokens": int(row["input_tokens"] or 0),
                "outputTokens": int(row["output_tokens"] or 0),
                "cost": round(float(row["cost"] or 0), 6),
            }
            for row in reversed(rows)
        ]

    async def recent(self, org_id: str, limit: int = 50) -> list[dict[str, Any]]:
        rows = await self.db.fetch(
            "SELECT * FROM plat_usage WHERE org_id = ? ORDER BY ts DESC LIMIT ?",
            (org_id, max(1, min(limit, 500))),
        )
        return [
            {
                "id": row["id"],
                "ts": row["ts"],
                "userId": row["user_id"],
                "sessionId": row["session_id"],
                "modelId": row["model_id"],
                "modelName": row["model_name"],
                "inputTokens": row["input_tokens"],
                "outputTokens": row["output_tokens"],
                "cost": round(float(row["cost"] or 0), 6),
            }
            for row in rows
        ]

    async def summary(self, org_id: str, days: int = 30) -> dict[str, Any]:
        settings_row = await self.org_settings.get(org_id)
        month = await self.month_totals(org_id)
        token_quota = int(settings_row.get("monthlyTokenQuota") or 0)
        cost_quota = float(settings_row.get("monthlyCostQuota") or 0)
        used_tokens = month["inputTokens"] + month["outputTokens"]
        return {
            "orgId": org_id,
            "month": month,
            "daily": await self.daily_series(org_id, days),
            "recent": await self.recent(org_id, 20),
            "quota": {
                "monthlyTokenQuota": token_quota,
                "monthlyCostQuota": cost_quota,
                "usedTokens": used_tokens,
                "usedCost": month["cost"],
                "tokenRemaining": max(0, token_quota - used_tokens) if token_quota else None,
                "costRemaining": max(0.0, round(cost_quota - month["cost"], 6)) if cost_quota else None,
                "exceeded": self._exceeded(token_quota, cost_quota, used_tokens, month["cost"]),
            },
        }

    # ---- 配额 ----------------------------------------------------------
    @staticmethod
    def _exceeded(
        token_quota: int, cost_quota: float, used_tokens: int, used_cost: float
    ) -> str | None:
        if token_quota and used_tokens >= token_quota:
            return "token"
        if cost_quota and used_cost >= cost_quota:
            return "cost"
        return None

    async def check_quota(self, org_id: str) -> dict[str, Any]:
        """返回 {allowed, reason, usedTokens, usedCost, quota}。"""
        settings_row = await self.org_settings.get(org_id)
        token_quota = int(settings_row.get("monthlyTokenQuota") or 0)
        cost_quota = float(settings_row.get("monthlyCostQuota") or 0)
        if not token_quota and not cost_quota:
            return {"allowed": True, "reason": None, "quota": {"monthlyTokenQuota": 0, "monthlyCostQuota": 0}}
        month = await self.month_totals(org_id)
        used_tokens = month["inputTokens"] + month["outputTokens"]
        kind = self._exceeded(token_quota, cost_quota, used_tokens, month["cost"])
        return {
            "allowed": kind is None,
            "reason": kind,
            "usedTokens": used_tokens,
            "usedCost": month["cost"],
            "quota": {
                "monthlyTokenQuota": token_quota,
                "monthlyCostQuota": cost_quota,
            },
        }