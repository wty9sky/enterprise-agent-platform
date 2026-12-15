"""多模态索引增强：OCR 文字与视觉向量。

两项能力都依赖外部服务，未配置或调用失败时返回空结果，资产块仍按标题描述
建立文本索引。视觉向量只有在维度与当前文本向量一致时才参与融合，避免污染
检索分数口径。
"""

from __future__ import annotations

import logging
import math
from typing import Any

import httpx

from app.config import settings

logger = logging.getLogger("agentplatform.multimodal")


class MultimodalService:
    def __init__(self) -> None:
        self.ocr_enabled = bool(settings.ocr_enabled)
        self.ocr_base_url = settings.ocr_base_url.strip().rstrip("/")
        self.ocr_model = settings.ocr_model.strip()
        self.ocr_api_key = settings.ocr_api_key.strip()
        self.ocr_timeout = float(settings.ocr_timeout_seconds)
        self.ocr_max_chars = max(200, int(settings.ocr_max_chars))

        self.vision_enabled = bool(settings.vision_embedding_enabled)
        self.vision_base_url = settings.vision_embedding_base_url.strip().rstrip("/")
        self.vision_model = settings.vision_embedding_model.strip()
        self.vision_api_key = settings.vision_embedding_api_key.strip()
        self.vision_timeout = float(settings.vision_embedding_timeout_seconds)
        self.vision_weight = min(0.9, max(0.0, float(settings.vision_weight)))

    @property
    def ocr_configured(self) -> bool:
        return self.ocr_enabled and bool(self.ocr_base_url and self.ocr_model)

    @property
    def vision_configured(self) -> bool:
        return self.vision_enabled and bool(self.vision_base_url and self.vision_model)

    @staticmethod
    def _headers(api_key: str) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        return headers

    async def ocr_images(
        self,
        images: list[str],
        client: httpx.AsyncClient | None = None,
    ) -> list[str]:
        """按顺序识别图片，单张失败只降级该张。"""
        if not self.ocr_configured or not images:
            return ["" for _ in images]
        results: list[str] = []
        for image in images:
            payload = {"model": self.ocr_model, "image": image}
            try:
                if client is not None:
                    text = await self._ocr_call(client, payload)
                else:
                    async with httpx.AsyncClient(timeout=self.ocr_timeout) as owned:
                        text = await self._ocr_call(owned, payload)
                results.append(text[: self.ocr_max_chars])
            except Exception as exc:
                logger.warning("OCR 失败，保留图片描述：%s", exc)
                results.append("")
        return results

    async def _ocr_call(self, client: httpx.AsyncClient, payload: dict[str, Any]) -> str:
        response = await client.post(
            f"{self.ocr_base_url}/ocr",
            json=payload,
            headers=self._headers(self.ocr_api_key),
        )
        response.raise_for_status()
        data = response.json()
        text = data.get("text")
        if text is None and isinstance(data.get("data"), dict):
            text = data["data"].get("text")
        if text is None and isinstance(data.get("results"), list):
            text = " ".join(
                str(item.get("text") or "")
                for item in data["results"]
                if isinstance(item, dict)
            )
        return str(text or "").strip()

    async def vision_embeddings(
        self,
        images: list[str],
        client: httpx.AsyncClient | None = None,
    ) -> list[list[float]]:
        """批量生成视觉向量，失败返回空列表。"""
        if not self.vision_configured or not images:
            return []
        payload = {
            "model": self.vision_model,
            "input": images,
            "encoding_format": "float",
        }
        try:
            if client is not None:
                return await self._vision_call(client, payload, len(images))
            async with httpx.AsyncClient(timeout=self.vision_timeout) as owned:
                return await self._vision_call(owned, payload, len(images))
        except Exception as exc:
            logger.warning("视觉向量生成失败，保留文本向量：%s", exc)
            return []

    async def _vision_call(
        self,
        client: httpx.AsyncClient,
        payload: dict[str, Any],
        size: int,
    ) -> list[list[float]]:
        response = await client.post(
            f"{self.vision_base_url}/embeddings",
            json=payload,
            headers=self._headers(self.vision_api_key),
        )
        response.raise_for_status()
        data = response.json()
        items = data.get("data") or []
        if not isinstance(items, list) or not items:
            return []
        ordered = sorted(items, key=lambda item: int(item.get("index", 0)))
        vectors: list[list[float]] = []
        for item in ordered:
            raw = item.get("embedding") or []
            vectors.append([float(value) for value in raw])
        return vectors if len(vectors) == size else []

    @staticmethod
    def _project(vector: list[float], dim: int) -> list[float]:
        """把视觉向量线性插值到目标维度，保证与文本向量同口径。"""
        if not vector or dim <= 0:
            return []
        if len(vector) == dim:
            return list(vector)
        projected: list[float] = []
        for index in range(dim):
            position = (index + 0.5) * len(vector) / dim - 0.5
            left = math.floor(position)
            right = min(len(vector) - 1, left + 1)
            fraction = position - left
            projected.append(vector[left] * (1 - fraction) + vector[right] * fraction)
        return projected

    @staticmethod
    def blend(
        text_vector: list[float],
        vision_vector: list[float],
        weight: float,
    ) -> list[float]:
        """归一化后与文本向量融合；视觉向量不可用时保留文本向量。"""
        if not vision_vector or not text_vector:
            return text_vector
        weight = min(0.9, max(0.0, weight))
        aligned = MultimodalService._project(vision_vector, len(text_vector))
        vision_norm = sum(value * value for value in aligned) ** 0.5
        if not vision_norm:
            return text_vector
        aligned = [value / vision_norm for value in aligned]
        merged = [(1 - weight) * a + weight * b for a, b in zip(text_vector, aligned)]
        norm = sum(value * value for value in merged) ** 0.5
        return [round(value / norm, 6) for value in merged] if norm else text_vector
