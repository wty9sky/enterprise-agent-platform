"""模型工厂与连通性测试。

只有显式配置过密钥才会构造模型；构造失败或未配置时，平台不会退到任何本地
模拟实现，上层会直接拒绝对话。
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from agentscope.credential import DeepSeekCredential, OpenAICredential
from agentscope.formatter import DeepSeekChatFormatter, OpenAIChatFormatter
from agentscope.message import UserMsg
from agentscope.model import ChatModelBase, ChatResponse, DeepSeekChatModel, OpenAIChatModel

from app.model_config import ModelConfig


def build_model(config: ModelConfig) -> ChatModelBase:
    """按配置构造 AgentScope 模型客户端。"""
    if not config.configured:
        raise ValueError("模型配置不完整：缺少 api_key / name / base_url")

    if config.provider == "deepseek":
        return DeepSeekChatModel(
            credential=DeepSeekCredential(api_key=config.api_key, base_url=config.base_url),
            model=config.name,
            stream=True,
            max_retries=config.max_retries,
            context_size=128_000,
            formatter=DeepSeekChatFormatter(),
            client_kwargs={"timeout": config.timeout_seconds},
        )
    return OpenAIChatModel(
        credential=OpenAICredential(api_key=config.api_key, base_url=config.base_url),
        model=config.name,
        stream=True,
        max_retries=config.max_retries,
        context_size=128_000,
        formatter=OpenAIChatFormatter(),
        client_kwargs={"timeout": config.timeout_seconds},
    )


def model_description(config: ModelConfig | None) -> dict[str, Any]:
    if config is None:
        return {"configured": False, "provider": None, "name": None, "offline": False}
    return {
        "configured": config.configured,
        "provider": config.provider,
        "name": config.name,
        "baseUrl": config.base_url,
        "offline": False,
    }


async def test_model(config: ModelConfig) -> dict[str, Any]:
    """发一次最小请求，验证密钥、地址与模型名是否可用。"""
    model = build_model(config)
    messages = [UserMsg(name="ping", content="只回复 OK 两个字符。")]
    timeout = min(30.0, config.timeout_seconds)

    async def _run() -> str:
        result = await model(messages)
        if isinstance(result, ChatResponse):
            return _text(result)
        text: list[str] = []
        async for chunk in result:
            if chunk.content:
                text.append(_text(chunk))
            if chunk.is_last:
                break
        return "".join(text)

    started = time.monotonic()
    raw = await asyncio.wait_for(_run(), timeout=timeout)
    return {"ok": True, "reply": raw[:200], "elapsedSeconds": round(time.monotonic() - started, 2)}


def _text(response: ChatResponse) -> str:
    parts: list[str] = []
    for block in response.content:
        value = getattr(block, "text", None)
        if value:
            parts.append(str(value))
    return "".join(parts)