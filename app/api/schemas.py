"""控制台 API 的请求/响应模型。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class ModelConfigUpdate(BaseModel):
    provider: str = Field(default="deepseek", pattern=r"^[a-z0-9][a-z0-9_-]{1,48}$")
    name: str = Field(default="deepseek-chat", min_length=1, max_length=120)
    baseUrl: str = Field(default="https://api.deepseek.com", min_length=1)
    apiKey: str | None = None
    timeoutSeconds: float = Field(default=90.0, ge=5.0, le=600.0)
    maxRetries: int = Field(default=2, ge=0, le=5)


class ChatRequest(BaseModel):
    orgId: str = ""
    userId: str = ""
    sessionId: str = ""
    agentId: str = "default"
    message: str

    @field_validator("message")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message must not be empty")
        return value


class ApproveRequest(BaseModel):
    orgId: str = ""
    userId: str = ""
    sessionId: str = ""
    approvalId: str
    decision: Literal["allow", "deny"]
    remember: bool = False


class SessionCreateRequest(BaseModel):
    orgId: str
    userId: str
    sessionId: str | None = None
    agentId: str = "default"
    title: str = "新会话"


class ModeUpdateRequest(BaseModel):
    orgId: str
    mode: Literal["EXPLORE", "ASK", "DONT_ASK", "ACCEPT_EDITS"]


class RuleCreateRequest(BaseModel):
    orgId: str
    toolName: str = Field(min_length=1, max_length=80)
    ruleContent: str | None = None
    behavior: Literal["allow", "deny", "ask"]
    note: str = ""


class SkillCreateRequest(BaseModel):
    orgId: str
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,63}$")
    description: str = Field(min_length=1, max_length=300)
    content: str = Field(min_length=1)


class McpCreateRequest(BaseModel):
    orgId: str
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{1,39}$")
    url: str = Field(pattern=r"^https?://")
    transport: str = "http_mcp"
    authHeader: str = ""