"""平台运行时配置。

环境变量名刻意与 AgentScope 参考部署保持一致（AGENT_MODEL、WORKSPACE_ROOT、
REDIS_URL、PG_DSN 等），同一份 .env 可以直接交给 Python 服务，也能被 NestJS
治理侧读取，不需要再做一层映射。
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[1]

PermissionModeName = Literal["EXPLORE", "DONT_ASK", "ASK"]
StateBackend = Literal["auto", "redis", "file"]


class Settings(BaseSettings):
    """所有开关集中在这里，代码其它地方不再直接读 os.environ。"""

    model_config = SettingsConfigDict(
        env_file=(BASE_DIR / ".env", BASE_DIR / ".env.local"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---- 进程 ----------------------------------------------------------
    app_name: str = "AgentScope 企业级 Agent 平台"
    host: str = "127.0.0.1"
    port: int = 8099
    log_level: str = "INFO"
    cors_origins: str = "*"

    # ---- 模型 ----------------------------------------------------------
    # 与文章保持兼容：AGENT_MODEL=deepseek-chat。
    agent_model: str = "deepseek-chat"
    agent_model_provider: str = "openai"  # openai 兼容端点
    model_base_url: str = "https://api.deepseek.com"
    model_api_key: str = ""
    model_timeout_seconds: float = 90.0
    model_config_path: Path = Path("config/platform.yaml")
    agent_max_steps: int = 8

    # ---- 上下文 / 记忆 -------------------------------------------------
    agent_max_context_tokens: int = 80_000
    agent_compact_threshold: int = 60_000
    tool_result_eviction_chars: int = 80_000

    # ---- 权限 ----------------------------------------------------------
    agent_permission_mode: PermissionModeName = "EXPLORE"
    approval_ttl_seconds: int = 3600

    # ---- 租户 / 工作区 -------------------------------------------------
    workspace_root: Path = Path("data/workspaces")
    snapshot_root: Path = Path("data/snapshots")
    skills_root: Path = Path("data/skills")

    # ---- 存储 ----------------------------------------------------------
    state_backend: StateBackend = "auto"
    state_ttl_seconds: int = 7 * 24 * 3600
    redis_url: str = "redis://127.0.0.1:6379/0"
    db_backend: str = "auto"  # auto | postgres | mysql | sqlite
    pg_dsn: str = "postgresql:///agentplatform"
    mysql_dsn: str = "mysql://root:klzw1234@127.0.0.1:3306/enterprise_agent_platform"
    sqlite_path: Path = Path("data/platform.db")
    business_db_path: Path = Path("data/business.db")

    # ---- 向量库 --------------------------------------------------------
    vector_backend: str = "local"  # milvus | local
    milvus_uri: str = "http://82.157.61.238:19530"
    milvus_user: str = ""
    milvus_password: str = ""
    milvus_token: str = ""
    milvus_collection_prefix: str = "kb_vectors"

    # ---- 多模态索引 ----------------------------------------------------
    # 未配置时图片只索引标题描述；OCR 与视觉向量任一可用即增强资产块。
    ocr_enabled: bool = False
    ocr_base_url: str = ""
    ocr_model: str = ""
    ocr_api_key: str = ""
    ocr_timeout_seconds: float = 20.0
    ocr_max_chars: int = 2000
    vision_embedding_enabled: bool = False
    vision_embedding_base_url: str = ""
    vision_embedding_model: str = ""
    vision_embedding_api_key: str = ""
    vision_embedding_timeout_seconds: float = 20.0
    vision_weight: float = 0.5

    # ---- Contextual Retrieval ------------------------------------------
    # 开启后由对话模型为段落生成上下文说明；未配置或失败时保留父块摘要前缀。
    contextual_enabled: bool = False
    contextual_model: str = ""  # 留空沿用 agent_model
    contextual_base_url: str = ""  # 留空沿用 model_base_url
    contextual_api_key: str = ""  # 留空沿用 model_api_key
    contextual_timeout_seconds: float = 30.0
    contextual_max_chars: int = 2000

    # ---- 检索重排 ------------------------------------------------------
    # 留空即保留查询词覆盖率的启发式重排；配置后调用 OpenAI/Cohere 兼容 rerank 端点。
    rerank_enabled: bool = False
    rerank_provider: str = "cohere"  # cohere | score
    rerank_base_url: str = ""
    rerank_model: str = ""
    rerank_api_key: str = ""
    rerank_timeout_seconds: float = 8.0
    rerank_top_n: int = 20

    # ---- 知识库后台任务 ------------------------------------------------
    maintenance_enabled: bool = True
    maintenance_interval_seconds: int = 3600
    maintenance_retention_days: int = 30
    outbox_enabled: bool = True
    outbox_interval_seconds: int = 10
    outbox_max_attempts: int = 5

    # ---- MCP -----------------------------------------------------------
    builtin_mcp_url: str = "http://127.0.0.1:9100/mcp"
    partner_mcp_url: str = "http://127.0.0.1:9101/mcp"
    partner_mcp_token: str = "demo-partner-token"
    mcp_timeout_seconds: float = 5.0

    # ---- 凭据加密 ------------------------------------------------------
    # 二选一：ENCRYPTION_KEY（Fernet key）优先，其次 SECRET_KEY（派生）。
    # 都为空时首次启动生成 config/secret.key（600）。
    encryption_key: str = ""
    secret_key: str = ""
    secret_key_path: Path = Path("config/secret.key")

    # ---- 分布式会话锁 --------------------------------------------------
    session_lock_ttl_seconds: int = 900
    session_lock_wait_seconds: float = 0.0

    # ---- 用量配额 ------------------------------------------------------
    # 0 表示不限额；单位：token / 元
    default_monthly_token_quota: int = 0
    default_monthly_cost_quota: float = 0.0

    # ---- 通知 ----------------------------------------------------------
    notify_enabled: bool = False
    notify_webhook_url: str = ""
    notify_timeout_seconds: float = 8.0
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_to: str = ""
    smtp_use_ssl: bool = True

    # ---- 日志 ----------------------------------------------------------
    log_format: str = "json"  # json | text

    # ---- 鉴权 ----------------------------------------------------------
    auth_enabled: bool = True
    auth_cookie_name: str = "ap_session"
    csrf_cookie_name: str = "ap_csrf"
    auth_token_ttl_seconds: int = 12 * 3600
    auth_cookie_secure: bool = False
    bootstrap_admin_email: str = "admin@platform.local"
    bootstrap_admin_password: str = ""
    login_max_failures: int = 5
    login_lockout_seconds: int = 900

    # ---- 技能后端 ------------------------------------------------------
    skill_backend: str = "postgres"  # postgres | git | configmap
    skill_git_path: Path = Path("data/skill-repo")
    skill_configmap_path: Path = Path("data/skill-configmaps")

    # ---- 子 Agent / 计划模式 --------------------------------------------
    subagent_max_depth: int = 2
    subagent_timeout_seconds: int = 180
    plan_mode_default: bool = False

    # ---- 沙箱 ----------------------------------------------------------
    workspace_backend: str = "local"  # local | docker
    sandbox_image: str = "agentscope/sandbox-python:3.11"

    # ---- 治理 ----------------------------------------------------------
    tenant_qps_limit: int = 100
    audit_payload_preview_chars: int = 600

    # ---- Demo 行业模板 -------------------------------------------------
    # 演示环境允许已登录用户切换预置行业租户；生产部署可显式关闭。
    demo_industry_switch: bool = True
    demo_industry_org_ids: str = "retail-ops,hr-shared-service"

    @property
    def demo_industry_org_id_set(self) -> frozenset[str]:
        return frozenset(item.strip() for item in self.demo_industry_org_ids.split(",") if item.strip())

    @field_validator(
        "workspace_root",
        "snapshot_root",
        "skills_root",
        "sqlite_path",
        "business_db_path",
        "model_config_path",
        "skill_git_path",
        "skill_configmap_path",
        "secret_key_path",
        "skill_git_path",
        "skill_configmap_path",
        "secret_key_path",
        mode="after",
    )
    @classmethod
    def _anchor_to_base_dir(cls, value: Path) -> Path:
        return value if value.is_absolute() else (BASE_DIR / value).resolve()

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()