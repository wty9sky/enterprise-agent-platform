"""检索重排：调用外部 rerank 模型，失败时返回 None 由调用方保留启发式排序。

支持两种常见接口：
- `cohere`：`POST {base_url}/rerank`，Cohere 风格 `results[].index/relevance_score`；
- `score`：`POST {base_url}/score`，返回与输入等长的 `scores` 数组。
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from app.config import settings

logger = logging.getLogger("agentplatform.rerank")


class RerankService:
    def __init__(self) -> None:
        self.enabled = bool(settings.rerank_enabled)
        self.provider = settings.rerank_provider.strip().lower()
        self.base_url = settings.rerank_base_url.strip().rstrip("/")
        self.model = settings.rerank_model.strip()
        self.api_key = settings.rerank_api_key.strip()
        self.timeout = float(settings.rerank_timeout_seconds)
        self.top_n = max(1, int(settings.rerank_top_n))

    @property
    def configured(self) -> bool:
        return self.enabled and bool(self.base_url and self.model)

    async def rerank(
        self,
        query: str,
        documents: list[str],
        client: httpx.AsyncClient | None = None,
    ) -> list[float] | None:
        """返回与 documents 等长的重要性分数；未配置或调用失败返回 None。"""
        if not self.configured or not documents:
            return None
        is_score = self.provider == "score"
        path = "/score" if is_score else "/rerank"
        payload: dict[str, Any] = {"model": self.model, "query": query}
        if is_score:
            payload["texts"] = documents
        else:
            payload["documents"] = documents
            payload["top_n"] = min(self.top_n, len(documents))
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        try:
            if client is not None:
                return await self._call(client, path, payload, headers, len(documents))
            async with httpx.AsyncClient(timeout=self.timeout) as owned:
                return await self._call(owned, path, payload, headers, len(documents))
        except Exception as exc:
            logger.warning("rerank 调用失败，保留启发式排序：%s", exc)
            return None

    async def _call(
        self,
        client: httpx.AsyncClient,
        path: str,
        payload: dict[str, Any],
        headers: dict[str, str],
        size: int,
    ) -> list[float] | None:
        response = await client.post(f"{self.base_url}{path}", json=payload, headers=headers)
        response.raise_for_status()
        return self._parse(response.json(), size)

    def _parse(self, data: dict[str, Any], size: int) -> list[float] | None:
        if self.provider == "score":
            raw = data.get("scores")
            if raw is None and isinstance(data.get("data"), dict):
                raw = data["data"].get("scores")
            if not isinstance(raw, list) or len(raw) != size:
                return None
            try:
                return [
                    float(item.get("score", 0)) if isinstance(item, dict) else float(item)
                    for item in raw
                ]
            except (TypeError, ValueError):
                return None

        results = data.get("results") or []
        if not isinstance(results, list) or not results:
            return None
        scores = [0.0] * size
        try:
            for item in results:
                index = int(item["index"])
                if 0 <= index < size:
                    scores[index] = float(item.get("relevance_score") or 0)
        except (KeyError, TypeError, ValueError):
            return None
        return scores
