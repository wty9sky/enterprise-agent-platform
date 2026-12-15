"""向量存储抽象层。

关系库是唯一事实源：本模块只负责向量写入、删除与候选召回，
不持有内容有效性状态，有效性一律由关系库的 status / valid_to 判定。
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from dataclasses import dataclass
from typing import Any, Protocol

from app.config import settings

logger = logging.getLogger("agentplatform.vector_stores")


@dataclass
class VectorItem:
    id: str
    org_id: str
    doc_id: str
    chunk_key: str
    content_hash: str
    version: int
    status: str
    valid_from: int
    valid_to: int
    embedding: list[float]


@dataclass
class VectorHit:
    id: str
    score: float


class VectorStore(Protocol):
    async def upsert(self, items: list[VectorItem]) -> None: ...

    async def delete(self, org_id: str, ids: list[str]) -> None: ...

    async def search(self, org_id: str, vector: list[float], top_k: int) -> list[VectorHit]: ...

    async def health(self) -> bool: ...


def _cosine(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    norm_left = math.sqrt(sum(a * a for a in left))
    norm_right = math.sqrt(sum(b * b for b in right))
    if not norm_left or not norm_right:
        return 0.0
    return dot / (norm_left * norm_right)


class LocalVectorStore:
    """开发/降级用的内存向量库，行为与线上接口一致。"""

    def __init__(self) -> None:
        self._items: dict[str, dict[str, VectorItem]] = {}

    async def upsert(self, items: list[VectorItem]) -> None:
        for item in items:
            self._items.setdefault(item.org_id, {})[item.id] = item

    async def delete(self, org_id: str, ids: list[str]) -> None:
        bucket = self._items.get(org_id, {})
        for item_id in ids:
            bucket.pop(item_id, None)

    async def search(self, org_id: str, vector: list[float], top_k: int) -> list[VectorHit]:
        scored: list[VectorHit] = []
        for item in self._items.get(org_id, {}).values():
            if item.status != "current":
                continue
            score = _cosine(vector, item.embedding)
            if score > 0:
                scored.append(VectorHit(id=item.id, score=round(score, 4)))
        scored.sort(key=lambda hit: hit.score, reverse=True)
        return scored[:top_k]

    async def health(self) -> bool:
        return True


class MilvusVectorStore:
    """Milvus 实现：按向量维度分 collection，org_id 作为 Partition Key。"""

    def __init__(
        self,
        uri: str | None = None,
        token: str | None = None,
        user: str | None = None,
        password: str | None = None,
        prefix: str | None = None,
        timeout: float = 8.0,
    ) -> None:
        self.uri = uri or settings.milvus_uri
        self.token = token or settings.milvus_token
        self.user = user if user is not None else settings.milvus_user
        self.password = password if password is not None else settings.milvus_password
        self.prefix = prefix or settings.milvus_collection_prefix
        self.timeout = timeout
        self._client: Any = None
        self._known_dimensions: set[int] = set()
        self._unavailable_until = 0.0

    def collection_name(self, dim: int) -> str:
        return f"{self.prefix}_{int(dim)}"

    async def _client_instance(self) -> Any:
        if self._client is None:
            from pymilvus import MilvusClient

            kwargs: dict[str, Any] = {"uri": self.uri, "timeout": self.timeout}
            if self.user:
                kwargs["user"] = self.user
                kwargs["password"] = self.password
            elif self.token:
                kwargs["token"] = self.token
            self._client = await asyncio.to_thread(MilvusClient, **kwargs)
        return self._client

    async def _ensure_collection(self, dim: int) -> tuple[Any, str]:
        client = await self._client_instance()
        name = self.collection_name(dim)
        if dim in self._known_dimensions:
            return client, name

        exists = await asyncio.to_thread(client.has_collection, collection_name=name)
        if not exists:
            from pymilvus import DataType

            schema = client.create_schema(auto_id=False)
            schema.add_field(
                field_name="id", datatype=DataType.VARCHAR, max_length=96, is_primary=True
            )
            schema.add_field(
                field_name="org_id", datatype=DataType.VARCHAR, max_length=96, partition_key=True
            )
            schema.add_field(field_name="doc_id", datatype=DataType.VARCHAR, max_length=128)
            schema.add_field(field_name="chunk_key", datatype=DataType.VARCHAR, max_length=160)
            schema.add_field(field_name="content_hash", datatype=DataType.VARCHAR, max_length=64)
            schema.add_field(field_name="version", datatype=DataType.INT64)
            schema.add_field(field_name="status", datatype=DataType.VARCHAR, max_length=16)
            schema.add_field(field_name="valid_from", datatype=DataType.INT64)
            schema.add_field(field_name="valid_to", datatype=DataType.INT64)
            schema.add_field(field_name="embedding", datatype=DataType.FLOAT_VECTOR, dim=int(dim))

            index_params = client.prepare_index_params()
            index_params.add_index(
                field_name="embedding",
                index_type="HNSW",
                metric_type="COSINE",
                params={"M": 16, "efConstruction": 200},
            )
            index_params.add_index(field_name="org_id", index_type="INVERTED")
            index_params.add_index(field_name="status", index_type="INVERTED")

            await asyncio.to_thread(
                client.create_collection,
                collection_name=name,
                schema=schema,
                index_params=index_params,
            )
        self._known_dimensions.add(dim)
        return client, name

    async def upsert(self, items: list[VectorItem]) -> None:
        if not items:
            return
        grouped: dict[int, list[VectorItem]] = {}
        for item in items:
            grouped.setdefault(len(item.embedding), []).append(item)
        for dim, batch in grouped.items():
            client, name = await self._ensure_collection(dim)
            rows = [
                {
                    "id": item.id,
                    "org_id": item.org_id,
                    "doc_id": item.doc_id,
                    "chunk_key": item.chunk_key,
                    "content_hash": item.content_hash,
                    "version": item.version,
                    "status": item.status,
                    "valid_from": item.valid_from,
                    "valid_to": item.valid_to,
                    "embedding": item.embedding,
                }
                for item in batch
            ]
            await asyncio.to_thread(client.upsert, collection_name=name, data=rows)

    async def delete(self, org_id: str, ids: list[str]) -> None:
        if not ids:
            return
        client = await self._client_instance()
        collections = await asyncio.to_thread(client.list_collections) or []
        values = ", ".join(json.dumps(str(item_id)) for item_id in ids)
        expr = f"id in [{values}]"
        for name in collections:
            if not str(name).startswith(f"{self.prefix}_"):
                continue
            try:
                await asyncio.to_thread(client.delete, collection_name=name, filter=expr)
            except Exception:
                logger.debug("清理 Milvus 向量失败：%s", name, exc_info=True)

    async def search(self, org_id: str, vector: list[float], top_k: int) -> list[VectorHit]:
        client, name = await self._ensure_collection(len(vector))
        expr = f"org_id == {json.dumps(org_id)} and status == 'current'"
        result = await asyncio.to_thread(
            client.search,
            collection_name=name,
            data=[vector],
            filter=expr,
            limit=max(1, min(top_k, 64)),
            output_fields=["org_id", "status"],
            search_params={"metric_type": "COSINE", "params": {"ef": 64}},
        )
        rows = (result or [[]])[0]
        return [
            VectorHit(id=str(row.get("id")), score=round(float(row.get("distance") or 0.0), 4))
            for row in rows
        ]

    async def health(self) -> bool:
        now = time.monotonic()
        if now < self._unavailable_until:
            return False
        try:
            client = await self._client_instance()
            await asyncio.to_thread(client.list_collections)
            return True
        except Exception as exc:
            logger.warning("Milvus 健康检查失败，30 秒内跳过重试：%s", exc)
            self._unavailable_until = now + 30.0
            self._client = None
            return False


def create_vector_store() -> VectorStore:
    backend = (settings.vector_backend or "local").lower()
    if backend == "milvus":
        return MilvusVectorStore()
    return LocalVectorStore()
