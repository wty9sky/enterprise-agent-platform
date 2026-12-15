"""模型配置存储。

平台没有“离线兜底”：没有有效模型配置时，对话入口直接拒绝。配置优先从
`config/platform.yaml` 读取；文件不存在时，允许用环境变量做一次性引导并
落盘，之后以文件为准。文件权限固定为 600。
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, field_validator

from app.config import Settings

Provider = str

DEFAULT_BASE_URLS = {
    "deepseek": "https://api.deepseek.com",
    "openai": "https://api.openai.com/v1",
    "openai_compatible": "",
}


class ModelConfig(BaseModel):
    """一份可落盘的模型连接配置。"""

    provider: Provider = "deepseek"
    name: str = Field(default="deepseek-chat", min_length=1, max_length=120)
    base_url: str = Field(default=DEFAULT_BASE_URLS["deepseek"], min_length=1)
    api_key: str = ""
    timeout_seconds: float = Field(default=90.0, ge=5.0, le=600.0)
    max_retries: int = Field(default=2, ge=0, le=5)

    @field_validator("base_url")
    @classmethod
    def _http_url(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("base_url 必须以 http:// 或 https:// 开头")
        return value.rstrip("/")

    @property
    def configured(self) -> bool:
        return bool(self.api_key.strip() and self.name.strip() and self.base_url.strip())

    def public(self) -> dict[str, Any]:
        """返回给前端的视图；密钥只暴露“是否已配置”。"""
        return {
            "configured": self.configured,
            "provider": self.provider,
            "name": self.name,
            "baseUrl": self.base_url,
            "timeoutSeconds": self.timeout_seconds,
            "maxRetries": self.max_retries,
            "hasApiKey": bool(self.api_key.strip()),
            "apiKeyMasked": _mask(self.api_key),
        }


def _mask(key: str) -> str:
    key = key.strip()
    if not key:
        return ""
    if len(key) <= 8:
        return "****"
    return key[:4] + "…" + key[-4:]


class ModelConfigStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> ModelConfig | None:
        if not self.path.exists():
            return None
        data = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
        model = data.get("model") if isinstance(data, dict) else None
        if not isinstance(model, dict):
            return None
        try:
            return ModelConfig.model_validate(model)
        except Exception:
            return None

    def bootstrap_from_env(self, settings: Settings) -> ModelConfig | None:
        """首次启动时把环境变量固化成配置文件。"""
        key = (
            settings.model_api_key
            or os.getenv("DEEPSEEK_API_KEY", "")
            or os.getenv("OPENAI_API_KEY", "")
        )
        if not key:
            return None
        provider = (settings.agent_model_provider or "deepseek").lower()
        if provider not in ("deepseek", "openai", "openai_compatible"):
            provider = "deepseek"
        config = ModelConfig(
            provider=provider,  # type: ignore[arg-type]
            name=settings.agent_model,
            base_url=settings.model_base_url or DEFAULT_BASE_URLS.get(provider, ""),
            api_key=key,
            timeout_seconds=settings.model_timeout_seconds,
        )
        if not config.configured:
            return None
        self.save(config)
        return config

    def save(self, config: ModelConfig) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"model": config.model_dump()}
        data = yaml.safe_dump(payload, allow_unicode=True, sort_keys=False)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(data)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except Exception:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def load_or_bootstrap(self, settings: Settings) -> ModelConfig | None:
        existing = self.load()
        if existing is not None:
            return existing
        return self.bootstrap_from_env(settings)