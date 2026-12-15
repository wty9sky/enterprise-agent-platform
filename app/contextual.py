"""Contextual Retrieval：用 LLM 生成段落上下文说明，替代简单父块摘要。

未配置模型或调用失败时返回空结果，调用方保留 `build_chunks` 的摘要前缀，
不会影响索引与检索的可用性。生成结果写入 chunk.context_text，后续内容未变
的版本会直接复用，不会重复调用模型。
"""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx

from app.config import settings
from app.knowledge_index import IndexChunk

logger = logging.getLogger("agentplatform.contextual")

_SYSTEM_PROMPT = (
    "你是知识库索引助手。为每个段落写一句上下文说明，说明它在文档中的主题与作用，"
    "帮助脱离原文也能理解。只输出 JSON，不要解释。"
)


class ContextualEnricher:
    def __init__(self) -> None:
        self.enabled = bool(settings.contextual_enabled)
        self.model = settings.contextual_model.strip() or settings.agent_model
        self.base_url = (settings.contextual_base_url or settings.model_base_url).strip().rstrip("/")
        self.api_key = settings.contextual_api_key or settings.model_api_key
        self.timeout = float(settings.contextual_timeout_seconds)
        self.max_chars = max(200, int(settings.contextual_max_chars))

    @property
    def configured(self) -> bool:
        return self.enabled and bool(self.base_url and self.model)

    async def enrich(
        self,
        chunks: list[IndexChunk],
        title: str,
        client: httpx.AsyncClient | None = None,
    ) -> dict[str, str]:
        """返回 chunk.id -> 新 context_text；不可用时返回空字典。"""
        if not self.configured or not chunks:
            return {}
        parents = {chunk.id: chunk.content for chunk in chunks if chunk.chunk_type == "parent"}
        grouped: dict[str, list[str]] = {}
        texts: dict[str, str] = {}
        for chunk in chunks:
            if chunk.chunk_type == "parent":
                continue
            key = chunk.parent_id or chunk.id
            grouped.setdefault(key, []).append(chunk.id)
            texts.setdefault(key, parents.get(key) or chunk.content)
        if not texts:
            return {}

        rows = [
            {"id": key, "text": text[: self.max_chars]}
            for key, text in texts.items()
        ]
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": (
                        f"文档标题：{title}\n段落列表：{json.dumps(rows, ensure_ascii=False)}\n"
                        '返回格式：{"contexts":[{"id":"段落id","text":"说明"}]}'
                    ),
                },
            ],
            "temperature": 0,
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        try:
            if client is not None:
                content = await self._call(client, payload, headers)
            else:
                async with httpx.AsyncClient(timeout=self.timeout) as owned:
                    content = await self._call(owned, payload, headers)
            generated = self._parse(content, set(texts))
        except Exception as exc:
            logger.warning("Contextual Retrieval 生成失败，保留摘要前缀：%s", exc)
            return {}

        result: dict[str, str] = {}
        for key, chunk_ids in grouped.items():
            text = generated.get(key, "").strip()
            if not text:
                continue
            context = f"{title.strip()}\n{text}".strip() if title.strip() else text
            for chunk_id in chunk_ids:
                result[chunk_id] = context
        return result

    async def _call(
        self,
        client: httpx.AsyncClient,
        payload: dict[str, Any],
        headers: dict[str, str],
    ) -> str:
        response = await client.post(
            f"{self.base_url}/chat/completions", json=payload, headers=headers
        )
        response.raise_for_status()
        data = response.json()
        choices = data.get("choices") or []
        if not choices:
            raise ValueError("模型未返回内容")
        return str(choices[0].get("message", {}).get("content") or "")

    @staticmethod
    def _parse(content: str, expected_ids: set[str]) -> dict[str, str]:
        text = content.strip()
        if text.startswith("```"):
            parts = text.split("```")
            text = parts[1].strip() if len(parts) > 1 else ""
            if text.lower().startswith("json"):
                text = text[4:].strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            start, end = text.find("{"), text.rfind("}")
            if start < 0 or end <= start:
                return {}
            try:
                data = json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                return {}
        rows = data.get("contexts") if isinstance(data, dict) else data
        if not isinstance(rows, list):
            return {}
        result: dict[str, str] = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            key = str(row.get("id") or "")
            if key in expected_ids and str(row.get("text") or "").strip():
                result[key] = str(row["text"]).strip()
        return result
