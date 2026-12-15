"""大模型注册表：一个平台可配置多个模型，按租户解析到具体客户端。

设计要点：

- 模型是平台级资源，只有平台管理员能增删改；租户管理员只能在「自己的租户」
  里选择使用哪一个（`plat_org_settings.model_id`）。
- 解析顺序：租户指定模型（且启用）→ 平台默认模型（`is_default`，且启用）→ 无。
  没有可用模型时返回 None，上层直接拒绝对话，不做任何本地兜底。
- 客户端按 `(模型 id, updated_at)` 缓存，配置一改就失效重建，避免每轮新建连接。
- 旧版 `config/platform.yaml` 在启动时导入一次，保证升级后不用手动重建。
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import httpx
from pydantic import BaseModel, Field, field_validator

from app.model_config import ModelConfig, ModelConfigStore
from app.runtime.model import build_model, test_model
from app.store.repository import ModelRepository, OrgSettingsRepository

logger = logging.getLogger("agentplatform.models")

DEFAULT_BASE_URLS = {
    "deepseek": "https://api.deepseek.com",
    "openai": "https://api.openai.com/v1",
    "openai_compatible": "",
}

PROVIDER_CATALOG: list[dict[str, Any]] = [
    {"id": "openai", "label": "OpenAI", "baseUrl": "https://api.openai.com/v1", "keyEnv": "OPENAI_API_KEY", "extraEnv": []},
    {"id": "anthropic", "label": "Anthropic（Claude）", "baseUrl": "https://api.anthropic.com/v1", "keyEnv": "ANTHROPIC_API_KEY", "extraEnv": []},
    {"id": "amazon-bedrock", "label": "亚马逊云科技 Bedrock", "baseUrl": "https://bedrock-runtime.us-east-1.amazonaws.com", "keyEnv": "AWS_BEARER_TOKEN_BEDROCK", "extraEnv": ["AWS_REGION", "AWS_DEFAULT_REGION"]},
    {"id": "azure", "label": "微软 Azure OpenAI", "baseUrl": "https://api.openai.azure.com", "keyEnv": "AZURE_OPENAI_API_KEY", "extraEnv": ["AZURE_OPENAI_ENDPOINT", "OPENAI_API_VERSION"]},
    {"id": "deepseek", "label": "深度求索 DeepSeek", "baseUrl": "https://api.deepseek.com", "keyEnv": "DEEPSEEK_API_KEY", "extraEnv": []},
    {"id": "moonshotai-cn", "label": "月之暗面 Kimi", "baseUrl": "https://api.moonshot.cn/v1", "keyEnv": "MOONSHOT_API_KEY", "extraEnv": []},
    {"id": "kimi-coding", "label": "月之暗面 Kimi 编程计划（TokenPlan）", "baseUrl": "https://api.moonshot.cn/v1", "keyEnv": "KIMI_CODING_API_KEY", "extraEnv": ["MOONSHOT_API_KEY"], "category": "token-plan"},
    {"id": "tencent-token-plan", "label": "腾讯云 Token Plan（混元）", "baseUrl": "https://api.hunyuan.cloud.tencent.com/v1", "keyEnv": "TENCENT_TOKEN_PLAN_API_KEY", "extraEnv": ["HUNYUAN_API_KEY", "TENCENTCLOUD_API_KEY"], "category": "token-plan"},
    {"id": "volcengine-token-plan", "label": "火山引擎 Token Plan（豆包）", "baseUrl": "https://ark.cn-beijing.volces.com/api/v3", "keyEnv": "VOLCENGINE_TOKEN_PLAN_API_KEY", "extraEnv": ["ARK_API_KEY", "VOLCENGINE_API_KEY"], "category": "token-plan"},
    {"id": "qwen-token-plan", "label": "阿里云通义千问 Token Plan", "baseUrl": "https://dashscope.aliyuncs.com/compatible-mode/v1", "keyEnv": "DASHSCOPE_API_KEY", "extraEnv": [], "category": "token-plan"},
    {"id": "qwen-token-plan-cn", "label": "阿里云通义千问 Token Plan（中国）", "baseUrl": "https://dashscope.aliyuncs.com/compatible-mode/v1", "keyEnv": "DASHSCOPE_API_KEY", "extraEnv": [], "category": "token-plan"},
    {"id": "qwen-token-plan-individual", "label": "阿里云通义千问 Token Plan（个人）", "baseUrl": "https://dashscope.aliyuncs.com/compatible-mode/v1", "keyEnv": "DASHSCOPE_API_KEY", "extraEnv": [], "category": "token-plan"},
    {"id": "xiaomi-token-plan-cn", "label": "小米 MiLM Token Plan（中国）", "baseUrl": "https://api.xiaomimilm.com/v1", "keyEnv": "XIAOMI_API_KEY", "extraEnv": [], "category": "token-plan"},
    {"id": "xiaomi-token-plan-ams", "label": "小米 MiLM Token Plan（阿姆斯特丹）", "baseUrl": "https://api.xiaomimilm.com/v1", "keyEnv": "XIAOMI_API_KEY", "extraEnv": [], "category": "token-plan"},
    {"id": "xiaomi-token-plan-sgp", "label": "小米 MiLM Token Plan（新加坡）", "baseUrl": "https://api.xiaomimilm.com/v1", "keyEnv": "XIAOMI_API_KEY", "extraEnv": [], "category": "token-plan"},
    {"id": "zai-coding-cn", "label": "智谱 Z.ai 编程计划（TokenPlan·中国）", "baseUrl": "https://open.bigmodel.cn/api/paas/v4", "keyEnv": "ZAI_CODING_API_KEY", "extraEnv": ["ZHIPU_API_KEY"], "category": "token-plan"},
    {"id": "zai", "label": "智谱 AI（Z.ai）", "baseUrl": "https://open.bigmodel.cn/api/paas/v4", "keyEnv": "ZHIPU_API_KEY", "extraEnv": []},
    {"id": "minimax", "label": "MiniMax", "baseUrl": "https://api.minimax.chat/v1", "keyEnv": "MINIMAX_API_KEY", "extraEnv": []},
    {"id": "google", "label": "谷歌 Gemini", "baseUrl": "https://generativelanguage.googleapis.com/v1beta/openai", "keyEnv": "GEMINI_API_KEY", "extraEnv": []},
    {"id": "groq", "label": "Groq", "baseUrl": "https://api.groq.com/openai/v1", "keyEnv": "GROQ_API_KEY", "extraEnv": []},
    {"id": "mistral", "label": "Mistral AI", "baseUrl": "https://api.mistral.ai/v1", "keyEnv": "MISTRAL_API_KEY", "extraEnv": []},
    {"id": "nvidia", "label": "英伟达 NVIDIA NIM", "baseUrl": "https://integrate.api.nvidia.com/v1", "keyEnv": "NVIDIA_API_KEY", "extraEnv": []},
    {"id": "openrouter", "label": "OpenRouter", "baseUrl": "https://openrouter.ai/api/v1", "keyEnv": "OPENROUTER_API_KEY", "extraEnv": []},
    {"id": "together", "label": "Together AI", "baseUrl": "https://api.together.xyz/v1", "keyEnv": "TOGETHER_API_KEY", "extraEnv": []},
    {"id": "xai", "label": "xAI（Grok）", "baseUrl": "https://api.x.ai/v1", "keyEnv": "XAI_API_KEY", "extraEnv": []},
]
PROVIDER_MAP = {item["id"]: item for item in PROVIDER_CATALOG}
DEFAULT_BASE_URLS.update({item["id"]: item["baseUrl"] for item in PROVIDER_CATALOG})


def provider_usage_api(provider_id: str) -> str:
    """供应商用量 API 地址通过 <PROVIDER_ID>_USAGE_API 环境变量注入。"""
    return os.getenv(f"{provider_id.upper().replace('-', '_')}_USAGE_API", "").strip()


def provider_catalog() -> list[dict[str, Any]]:
    """内置供应商目录；只暴露密钥环境变量名与是否已检测到，不暴露密钥值。"""
    return [
        {
            "id": item["id"],
            "label": item["label"],
            "baseUrl": item["baseUrl"],
            "keyEnv": item["keyEnv"],
            "extraEnv": item["extraEnv"],
            "category": item.get("category", "standard"),
            "keyDetected": bool(os.getenv(item["keyEnv"], "").strip()),
            "usageApi": provider_usage_api(item["id"]),
        }
        for item in PROVIDER_CATALOG
    ]


def resolve_api_key(provider: str, api_key: str | None) -> str:
    """优先使用表单密钥；留空时回退到供应商对应的环境变量。"""
    key = (api_key or "").strip()
    if key:
        return key
    item = PROVIDER_MAP.get(provider)
    envs = [item["keyEnv"], *item["extraEnv"]] if item else []
    for name in envs:
        value = os.getenv(name, "").strip()
        if value:
            return value
    hint = " 或 ".join(envs) if envs else "对应的环境变量"
    raise ModelRegistryError(
        f"未检测到环境变量 {hint}。请填写 API 密钥，或设置环境变量后重试。"
    )


async def discover_models(provider: str, base_url: str, api_key: str | None) -> list[str]:
    """通过 OpenAI 兼容的模型列表接口拉取供应商可用模型目录。"""
    key = resolve_api_key(provider, api_key)
    base = (base_url or "").strip().rstrip("/")
    if not base:
        raise ModelRegistryError("请先填写 API 地址。")
    if base.endswith("/models"):
        candidates = [base]
    elif re.search(r"/v\d+$", base, re.I) or provider.startswith("volcengine"):
        candidates = [f"{base}/models"]
    else:
        candidates = [f"{base}/v1/models", f"{base}/models"]
    headers = {"Authorization": f"Bearer {key}"}
    errors: list[str] = []
    async with httpx.AsyncClient(timeout=20.0) as client:
        for url in candidates:
            try:
                response = await client.get(url, headers=headers)
                if response.status_code == 405:
                    response = await client.post(url, headers=headers, json={})
                response.raise_for_status()
                payload = response.json()
                rows = (
                    payload.get("data", [])
                    if isinstance(payload, dict)
                    else payload if isinstance(payload, list) else []
                )
                models = [
                    str(row["id"]) for row in rows
                    if isinstance(row, dict) and row.get("id")
                ]
                if models:
                    return models
            except (httpx.HTTPStatusError, httpx.RequestError) as exc:
                errors.append(f"{url} -> {exc}")
    if errors:
        raise ModelRegistryError(f"拉取模型目录失败：{'；'.join(errors[:3])}")
    return []


async def fetch_provider_usage(provider: str, usage_api: str | None, api_key: str | None) -> Any:
    """拉取供应商侧用量数据；地址由环境变量或调用方显式提供。"""
    url = (usage_api or provider_usage_api(provider)).strip()
    if not url:
        raise ModelRegistryError("该供应商未配置用量 API，请设置对应的 <PROVIDER_ID>_USAGE_API 环境变量。")
    key = resolve_api_key(provider, api_key)
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.get(url, headers={"Authorization": f"Bearer {key}"})
        response.raise_for_status()
        return response.json()


class ModelInput(BaseModel):
    """新增/修改模型的入参；修改时 apiKey 留空表示沿用原密钥。"""

    name: str = Field(min_length=2, max_length=64)
    provider: str = Field(default="deepseek", pattern=r"^[a-z0-9][a-z0-9_-]{1,48}$")
    model: str = Field(min_length=1, max_length=120)
    baseUrl: str = Field(default=DEFAULT_BASE_URLS["deepseek"], min_length=1)
    apiKey: str | None = None
    timeoutSeconds: float = Field(default=90.0, ge=5.0, le=600.0)
    maxRetries: int = Field(default=2, ge=0, le=5)
    note: str = Field(default="", max_length=200)
    groupName: str = Field(default="", max_length=64)
    enabled: bool = True
    priceInputPerMtok: float = Field(default=0.0, ge=0.0)
    priceOutputPerMtok: float = Field(default=0.0, ge=0.0)

    @field_validator("baseUrl")
    @classmethod
    def _http_url(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("Base URL 必须以 http:// 或 https:// 开头")
        return value.rstrip("/")


class ModelRegistryError(Exception):
    """模型配置层的业务错误（重名、缺密钥等）。"""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass
class _CacheEntry:
    updated_at: str
    client: Any


class ModelRegistry:
    """模型解析与客户端缓存。"""

    def __init__(
        self,
        models: ModelRepository,
        org_settings: OrgSettingsRepository,
        legacy_store: ModelConfigStore | None = None,
    ) -> None:
        self.models = models
        self.org_settings = org_settings
        self.legacy_store = legacy_store
        self._cache: dict[str, _CacheEntry] = {}
        self._lock = asyncio.Lock()

    # ---- 启动导入 ------------------------------------------------------
    async def import_legacy_yaml(self) -> dict[str, Any] | None:
        """把旧的单模型 YAML 导入成注册表里的第一条默认模型。"""
        if await self.models.count() > 0 or self.legacy_store is None:
            return None
        legacy = self.legacy_store.load()
        if legacy is None or not legacy.configured:
            return None
        record = await self.models.create(
            model_id=f"m-{uuid4().hex[:10]}",
            name="默认模型",
            provider=legacy.provider,
            model=legacy.name,
            base_url=legacy.base_url,
            api_key=legacy.api_key,
            timeout_seconds=legacy.timeout_seconds,
            max_retries=legacy.max_retries,
            note="由 config/platform.yaml 导入",
            created_by="system",
            is_default=True,
        )
        logger.info("已从 platform.yaml 导入模型：%s", record.get("name"))
        return record

    # ---- 查询 ----------------------------------------------------------
    async def list_models(self, include_disabled: bool = True) -> list[dict[str, Any]]:
        return await self.models.list(include_disabled=include_disabled)

    async def get_api_key(self, model_id: str) -> str:
        """读取模型已保存的密钥明文，仅供平台管理员编辑态展示。"""
        row = await self.models.get_raw(model_id)
        return (row or {}).get("api_key", "") or ""

    async def catalog(self, org_id: str) -> list[dict[str, Any]]:
        """给租户管理员看的精简清单：只含分配给本租户且启用的模型，不含密钥。"""
        rows = await self.models.eligible_for_org(org_id)
        return [
            {
                "id": row["id"],
                "name": row["name"],
                "provider": row["provider"],
                "model": row["model"],
                "isDefault": row["isDefault"],
            }
            for row in rows
        ]

    async def resolve_raw(self, org_id: str | None) -> dict[str, Any] | None:
        """按租户解析出最终使用的模型（含原始密钥，仅供内部使用）。

        只有「平台分配给该租户」且启用的模型才算可用；未分配就是没有模型。
        """
        if org_id:
            eligible = await self.models.eligible_for_org(org_id)
            if not eligible:
                return None
            org_settings = await self.org_settings.get(org_id)
            bound = org_settings.get("modelId")
            if bound:
                for record in eligible:
                    if record["id"] == bound:
                        return record
            # 未绑定或绑定失效：用该租户可用列表里的第一个（默认模型排最前）
            return eligible[0]
        return await self.models.default_raw()

    async def resolve(self, org_id: str | None) -> dict[str, Any] | None:
        """对外展示用：掩码后的模型记录。"""
        raw = await self.resolve_raw(org_id)
        return await self.models.get(raw["id"]) if raw else None

    async def client(self, org_id: str | None) -> Any | None:
        """返回可用的模型客户端；没有可用模型返回 None。"""
        record = await self.resolve_raw(org_id)
        if record is None:
            return None
        model_id = record["id"]
        async with self._lock:
            cached = self._cache.get(model_id)
            if cached is not None and cached.updated_at == record["updatedAt"]:
                return cached.client
        client = build_model(self._to_config(record))
        async with self._lock:
            self._cache[model_id] = _CacheEntry(updated_at=record["updatedAt"], client=client)
        return client

    async def describe(self, org_id: str | None) -> dict[str, Any]:
        """健康检查/控制台用的模型状态，不含密钥。

        带 org_id 时统计的是该租户可用模型数（已分配），否则是全平台模型数。
        """
        total = len(await self.models.eligible_for_org(org_id)) if org_id else await self.models.count()
        record = await self.resolve(org_id) if org_id else await self.models.default_model()
        if record is None:
            return {"configured": False, "offline": False, "total": total, "model": None}
        return {
            "configured": True,
            "offline": False,
            "total": total,
            "model": {
                "id": record["id"],
                "name": record["name"],
                "provider": record["provider"],
                "model": record["model"],
                "isDefault": record["isDefault"],
            },
        }

    # ---- 管理 ----------------------------------------------------------
    async def create_model(self, payload: ModelInput, created_by: str, make_default: bool = False) -> dict[str, Any]:
        if await self.models.get_by_name(payload.name):
            raise ModelRegistryError("模型名称已存在", 409)
        api_key = resolve_api_key(payload.provider, payload.apiKey)
        record = await self.models.create(
            model_id=f"m-{uuid4().hex[:10]}",
            name=payload.name,
            provider=payload.provider,
            model=payload.model,
            base_url=payload.baseUrl,
            api_key=api_key,
            timeout_seconds=payload.timeoutSeconds,
            max_retries=payload.maxRetries,
            note=payload.note,
            created_by=created_by,
            group_name=payload.groupName,
            is_default=make_default,
        )
        await self.models.update(
            record["id"],
            price_input_per_mtok=payload.priceInputPerMtok,
            price_output_per_mtok=payload.priceOutputPerMtok,
        )
        record = await self.models.get(record["id"]) or record
        self.invalidate(record["id"])
        return record

    async def update_model(self, model_id: str, payload: ModelInput) -> dict[str, Any]:
        existing = await self.models.get(model_id)
        if existing is None:
            raise ModelRegistryError("模型不存在", 404)
        if payload.name != existing["name"]:
            clash = await self.models.get_by_name(payload.name)
            if clash:
                raise ModelRegistryError("模型名称已存在", 409)
        api_key = (payload.apiKey or "").strip()
        record = await self.models.update(
            model_id,
            name=payload.name,
            provider=payload.provider,
            model=payload.model,
            base_url=payload.baseUrl,
            api_key=api_key or None,
            timeout_seconds=payload.timeoutSeconds,
            max_retries=payload.maxRetries,
            note=payload.note,
            enabled=payload.enabled,
            group_name=payload.groupName,
            price_input_per_mtok=payload.priceInputPerMtok,
            price_output_per_mtok=payload.priceOutputPerMtok,
        )
        self.invalidate(model_id)
        assert record is not None
        return record

    async def delete_model(self, model_id: str) -> bool:
        deleted = await self.models.delete(model_id)
        self.invalidate(model_id)
        return deleted

    async def set_default(self, model_id: str) -> dict[str, Any]:
        record = await self.models.get(model_id)
        if record is None:
            raise ModelRegistryError("模型不存在", 404)
        await self.models.set_default(model_id)
        self.invalidate(model_id)
        return (await self.models.get(model_id)) or {}

    async def assignments(self, model_id: str) -> list[str]:
        return await self.models.assignments(model_id)

    async def assign(self, model_id: str, org_ids: list[str]) -> list[str]:
        record = await self.models.get(model_id)
        if record is None:
            raise ModelRegistryError("模型不存在", 404)
        cleaned = [org.strip() for org in org_ids if org and org.strip()]
        return await self.models.set_assignments(model_id, cleaned)

    async def bind_org(self, org_id: str, model_id: str | None) -> None:
        """租户绑定：只能绑定分配给自己的模型。"""
        if model_id:
            if not await self.models.is_eligible(model_id, org_id):
                raise ModelRegistryError("该模型未分配给当前租户", 403)
            await self.org_settings.set(org_id, model_id=model_id)
        else:
            await self.org_settings.set(org_id, clear_model=True)

    async def test(self, model_id: str) -> dict[str, Any]:
        record = await self.models.get_raw(model_id)
        if record is None:
            raise ModelRegistryError("模型不存在", 404)
        return await test_model(self._to_config(record))

    def invalidate(self, model_id: str | None = None) -> None:
        if model_id is None:
            self._cache.clear()
        else:
            self._cache.pop(model_id, None)

    # ---- 内部 ----------------------------------------------------------
    @staticmethod
    def _to_config(record: dict[str, Any]) -> ModelConfig:
        return ModelConfig(
            provider=record["provider"],  # type: ignore[arg-type]
            name=record["model"],
            base_url=record["baseUrl"],
            api_key=record["api_key"],
            timeout_seconds=record["timeoutSeconds"],
            max_retries=record["maxRetries"],
        )