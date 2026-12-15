"""轻量异步数据库门面。

参考部署用 PostgreSQL，笔记本演示环境不一定有。两种方言共用一个 API，
SQLite 文件的表结构与之保持一致，换后端不需要改 repository 的代码。
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterable, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

import aiosqlite

from app.config import settings


def _mysql_connect_kwargs(dsn: str) -> dict[str, Any]:
    parsed = urlparse(dsn)
    return {
        "host": parsed.hostname or "127.0.0.1",
        "port": int(parsed.port or 3306),
        "user": unquote(parsed.username or "root"),
        "password": unquote(parsed.password or ""),
        "db": (parsed.path or "").lstrip("/") or "agentplatform",
        "charset": "utf8mb4",
        "autocommit": False,
    }


def _to_mysql_schema(sql: str) -> str:
    """把通用 DDL 转成 MySQL 8 可执行的版本。

    MySQL 不允许 BLOB/TEXT 直接参与主键或索引，因此参与索引的标识列
    统一转成短 VARCHAR；长文本列保留 TEXT / MEDIUMTEXT。
    """
    sql = re.sub(r"\bembedding_json TEXT NOT NULL DEFAULT ''", "embedding_json MEDIUMTEXT", sql)
    indexed = (
        "id|org_id|user_id|doc_id|session_id|agent_id|model_id|tool_name|token_hash|email|"
        "name|slug|status|kind|event_type|day|plan_id|source|chunk_type|chunk_key|"
        "parent_chunk_id|change_id|asset_kind|asset_ref|valid_from|valid_to|tx_from|tx_to|"
        "created_at|updated_at|ts|started_at|finished_at|code"
    )
    sql = re.sub(rf"\b({indexed}) TEXT PRIMARY KEY\b", r"\1 VARCHAR(96) PRIMARY KEY", sql)
    sql = re.sub(
        rf"\b({indexed}) TEXT NOT NULL DEFAULT ('[^']*')",
        r"\1 VARCHAR(191) NOT NULL DEFAULT \2",
        sql,
    )
    sql = re.sub(rf"\b({indexed}) TEXT NOT NULL\b", r"\1 VARCHAR(191) NOT NULL", sql)
    sql = re.sub(r"\bTEXT NOT NULL DEFAULT ('[^']*')", r"VARCHAR(2048) NOT NULL DEFAULT \1", sql)
    return sql


def _to_mysql_index(sql: str) -> str:
    return (
        sql.replace("CREATE UNIQUE INDEX IF NOT EXISTS", "CREATE UNIQUE INDEX")
        .replace("CREATE INDEX IF NOT EXISTS", "CREATE INDEX")
    )

_SCHEMA = """
CREATE TABLE IF NOT EXISTS plat_tenants (
    org_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    slug TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    plan TEXT NOT NULL DEFAULT 'standard',
    created_by TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plat_users (
    org_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    name TEXT NOT NULL,
    role TEXT NOT NULL,
    email TEXT,
    password_hash TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    must_change_password INTEGER NOT NULL DEFAULT 0,
    last_login_at TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (org_id, user_id)
);
CREATE TABLE IF NOT EXISTS plat_settings (
    org_id TEXT PRIMARY KEY,
    permission_mode TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plat_permission_rules (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    rule_content TEXT,
    behavior TEXT NOT NULL,
    source TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plat_skills (
    org_id TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    content TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    created_by TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (org_id, name)
);
CREATE TABLE IF NOT EXISTS plat_audit (
    id TEXT PRIMARY KEY,
    ts TEXT NOT NULL,
    org_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    event TEXT NOT NULL,
    tool_name TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL DEFAULT '',
    target TEXT NOT NULL DEFAULT '',
    decision TEXT NOT NULL DEFAULT '',
    stage TEXT NOT NULL DEFAULT '',
    ok INTEGER,
    elapsed_ms INTEGER,
    detail TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS plat_approvals (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    reply_id TEXT NOT NULL,
    status TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    decision TEXT,
    remember INTEGER NOT NULL DEFAULT 0,
    decided_at TEXT
);
CREATE TABLE IF NOT EXISTS plat_sessions (
    org_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '新会话',
    status TEXT NOT NULL DEFAULT 'idle',
    preview TEXT NOT NULL DEFAULT '',
    plan_mode INTEGER NOT NULL DEFAULT 0,
    plan_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (org_id, user_id, session_id)
);
CREATE TABLE IF NOT EXISTS plat_mcp_servers (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    transport TEXT NOT NULL DEFAULT 'http_mcp',
    auth_header TEXT NOT NULL DEFAULT '',
    auth_header_enc TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    builtin INTEGER NOT NULL DEFAULT 0,
    headers_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'unknown',
    tools_json TEXT NOT NULL DEFAULT '[]',
    last_error TEXT NOT NULL DEFAULT '',
    last_checked TEXT,
    created_at TEXT NOT NULL
);


CREATE TABLE IF NOT EXISTS plat_tokens (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    token_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    user_agent TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS plat_invites (
    code TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'member',
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT,
    used_by TEXT
);
CREATE TABLE IF NOT EXISTS plat_plans (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft',
    content TEXT NOT NULL DEFAULT '',
    steps_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plat_subagents (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    parent_reply_id TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    task TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'running',
    result TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    notified INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS plat_models (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    provider TEXT NOT NULL DEFAULT 'deepseek',
    model TEXT NOT NULL,
    base_url TEXT NOT NULL,
    api_key TEXT NOT NULL DEFAULT '',
    api_key_enc TEXT NOT NULL DEFAULT '',
    timeout_seconds REAL NOT NULL DEFAULT 90,
    max_retries INTEGER NOT NULL DEFAULT 2,
    enabled INTEGER NOT NULL DEFAULT 1,
    is_default INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    group_name TEXT NOT NULL DEFAULT '',
    price_input_per_mtok REAL NOT NULL DEFAULT 0,
    price_output_per_mtok REAL NOT NULL DEFAULT 0,
    created_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plat_embedding_models (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    provider TEXT NOT NULL DEFAULT 'openai_compatible',
    model TEXT NOT NULL,
    base_url TEXT NOT NULL,
    api_key_enc TEXT NOT NULL DEFAULT '',
    dim INTEGER NOT NULL DEFAULT 1024,
    enabled INTEGER NOT NULL DEFAULT 1,
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plat_chunks (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    source TEXT NOT NULL,
    doc_id TEXT NOT NULL,
    chunk_no INTEGER NOT NULL DEFAULT 0,
    content TEXT NOT NULL,
    tokens INTEGER NOT NULL DEFAULT 0,
    embedding_json TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    chunk_type TEXT NOT NULL DEFAULT 'child',
    parent_chunk_id TEXT NOT NULL DEFAULT '',
    context_text TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    embedding_model TEXT NOT NULL DEFAULT '',
    asset_kind TEXT NOT NULL DEFAULT '',
    asset_ref TEXT NOT NULL DEFAULT '',
    chunk_uid TEXT NOT NULL DEFAULT '',
    chunk_key TEXT NOT NULL DEFAULT '',
    valid_from TEXT,
    valid_to TEXT,
    tx_from TEXT NOT NULL DEFAULT '',
    tx_to TEXT,
    superseded_by TEXT NOT NULL DEFAULT '',
    change_id TEXT NOT NULL DEFAULT '',
    embedding_dim INTEGER NOT NULL DEFAULT 0,
    embedding_hash TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS plat_index_events (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    doc_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    doc_version INTEGER NOT NULL DEFAULT 0,
    before_hash TEXT NOT NULL DEFAULT '',
    after_hash TEXT NOT NULL DEFAULT '',
    changed_chunks TEXT NOT NULL DEFAULT '[]',
    actor TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS plat_doc_snapshots (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    doc_id TEXT NOT NULL,
    doc_version INTEGER NOT NULL DEFAULT 1,
    chunk_uids TEXT NOT NULL DEFAULT '[]',
    change_id TEXT NOT NULL DEFAULT '',
    valid_from TEXT NOT NULL,
    valid_to TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plat_team_runs (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    team TEXT NOT NULL,
    task TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'running',
    steps_json TEXT NOT NULL DEFAULT '[]',
    result TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS plat_facts (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    agent_id TEXT NOT NULL DEFAULT 'default',
    ts TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'turn',
    content TEXT NOT NULL,
    keywords TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS plat_usage (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    agent_id TEXT NOT NULL DEFAULT 'default',
    model_id TEXT,
    model_name TEXT NOT NULL DEFAULT '',
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cost REAL NOT NULL DEFAULT 0,
    ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plat_usage_daily (
    org_id TEXT NOT NULL,
    day TEXT NOT NULL,
    model_id TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    requests INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cost REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (org_id, day, model_id)
);
CREATE TABLE IF NOT EXISTS plat_model_assignments (
    id TEXT PRIMARY KEY,
    model_id TEXT NOT NULL,
    org_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plat_org_settings (
    org_id TEXT PRIMARY KEY,
    plan_mode_default INTEGER NOT NULL DEFAULT 0,
    subagent_enabled INTEGER NOT NULL DEFAULT 1,
    skill_backend TEXT NOT NULL DEFAULT 'postgres',
    model_id TEXT,
    monthly_token_quota INTEGER NOT NULL DEFAULT 0,
    monthly_cost_quota REAL NOT NULL DEFAULT 0,
    notify_webhook TEXT NOT NULL DEFAULT '',
    config_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);
"""

_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_audit_org_ts ON plat_audit (org_id, ts);
CREATE INDEX IF NOT EXISTS idx_approvals_pending ON plat_approvals (org_id, status);
CREATE INDEX IF NOT EXISTS idx_sessions_owner ON plat_sessions (org_id, user_id, updated_at);
CREATE INDEX IF NOT EXISTS idx_rules_org ON plat_permission_rules (org_id, tool_name);
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email ON plat_users (email);
CREATE INDEX IF NOT EXISTS idx_tokens_hash ON plat_tokens (token_hash);
CREATE INDEX IF NOT EXISTS idx_plans_owner ON plat_plans (org_id, user_id, session_id);
CREATE INDEX IF NOT EXISTS idx_subagents_parent ON plat_subagents (org_id, user_id, session_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_mcp_org_name ON plat_mcp_servers (org_id, name);
CREATE UNIQUE INDEX IF NOT EXISTS idx_models_name ON plat_models (name);
CREATE UNIQUE INDEX IF NOT EXISTS idx_model_assign ON plat_model_assignments (model_id, org_id);
CREATE INDEX IF NOT EXISTS idx_usage_org_ts ON plat_usage (org_id, ts);
CREATE INDEX IF NOT EXISTS idx_facts_owner ON plat_facts (org_id, user_id, ts);
CREATE INDEX IF NOT EXISTS idx_team_runs ON plat_team_runs (org_id, user_id, session_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_embedding_name ON plat_embedding_models (name);
CREATE INDEX IF NOT EXISTS idx_chunks_org ON plat_chunks (org_id, doc_id);
CREATE INDEX IF NOT EXISTS idx_chunks_active ON plat_chunks (org_id, status, chunk_type, doc_id);
CREATE INDEX IF NOT EXISTS idx_chunks_parent ON plat_chunks (org_id, parent_chunk_id);
CREATE INDEX IF NOT EXISTS idx_index_events_org ON plat_index_events (org_id, status, created_at);
CREATE INDEX IF NOT EXISTS idx_chunks_valid ON plat_chunks (org_id, valid_from, valid_to);
CREATE INDEX IF NOT EXISTS idx_chunks_key ON plat_chunks (org_id, doc_id, chunk_key, version);
CREATE INDEX IF NOT EXISTS idx_chunks_change ON plat_chunks (org_id, change_id);
CREATE INDEX IF NOT EXISTS idx_snapshots_doc ON plat_doc_snapshots (org_id, doc_id, doc_version);
CREATE INDEX IF NOT EXISTS idx_usage_daily_day ON plat_usage_daily (org_id, day);
"""


class Database:
    """PostgreSQL 优先、SQLite 兜底的异步数据库。"""

    def __init__(self) -> None:
        self.dialect: str = "unknown"
        self.reason: str = ""
        self._pg_pool: Any = None
        self._mysql_pool: Any = None
        self._sqlite: aiosqlite.Connection | None = None
        self._sqlite_lock = asyncio.Lock()
        self._tx_lock = asyncio.Lock()
        self._tx_conn: Any = None
        self._sqlite_tx = False

    # ---- 生命周期 ------------------------------------------------------
    async def connect(self) -> None:
        backend = getattr(settings, "db_backend", "auto")
        if backend == "mysql":
            import aiomysql

            self._mysql_pool = await asyncio.wait_for(
                aiomysql.create_pool(**_mysql_connect_kwargs(settings.mysql_dsn), maxsize=6),
                timeout=8.0,
            )
            self.dialect = "mysql"
            self.reason = "mysql"
        elif backend in ("auto", "postgres"):
            try:
                import asyncpg

                self._pg_pool = await asyncio.wait_for(
                    asyncpg.create_pool(settings.pg_dsn, min_size=1, max_size=6),
                    timeout=4.0,
                )
                self.dialect = "postgres"
                self.reason = "postgres"
            except Exception as exc:  # pragma: no cover - depends on host
                if backend == "postgres":
                    raise
                self.reason = f"postgres unavailable ({type(exc).__name__}: {exc})"
        if self.dialect == "unknown":
            Path(settings.sqlite_path).parent.mkdir(parents=True, exist_ok=True)
            self._sqlite = await aiosqlite.connect(settings.sqlite_path)
            self._sqlite.row_factory = aiosqlite.Row
            self.dialect = "sqlite"
            self.reason = self.reason or "sqlite fallback"
        await self._ensure_schema()
        if self.dialect != "mysql":
            await self._migrate_mcp_columns()
        await self._ensure_indexes()

    async def close(self) -> None:
        if self._pg_pool is not None:
            await self._pg_pool.close()
        if self._mysql_pool is not None:
            self._mysql_pool.close()
            await self._mysql_pool.wait_closed()
        if self._sqlite is not None:
            await self._sqlite.close()

    async def ping(self) -> bool:
        try:
            if self.dialect == "postgres":
                async with self._pg_pool.acquire() as conn:
                    await conn.fetchval("SELECT 1")
            elif self.dialect == "mysql":
                async with self._mysql_pool.acquire() as conn:
                    async with conn.cursor() as cur:
                        await cur.execute("SELECT 1")
                        await cur.fetchone()
            else:
                async with self._sqlite_lock:
                    async with self._sqlite.execute("SELECT 1") as cur:  # type: ignore[union-attr]
                        await cur.fetchone()
            return True
        except Exception:
            return False

    # ---- SQL 辅助 ------------------------------------------------------
    @staticmethod
    def _to_pg(sql: str) -> str:
        out: list[str] = []
        index = 0
        for char in sql:
            if char == "?":
                index += 1
                out.append(f"${index}")
            else:
                out.append(char)
        return "".join(out)

    def _to_params(self, sql: str) -> str:
        if self.dialect == "postgres":
            return self._to_pg(sql)
        if self.dialect == "mysql":
            return sql.replace("?", "%s")
        return sql

    @asynccontextmanager
    async def transaction(self):
        """串行化事务，保证版本切换与审计写入原子提交。"""
        async with self._tx_lock:
            if self.dialect == "postgres":
                async with self._pg_pool.acquire() as conn:
                    async with conn.transaction():
                        self._tx_conn = conn
                        try:
                            yield self
                        finally:
                            self._tx_conn = None
                return
            if self.dialect == "mysql":
                async with self._mysql_pool.acquire() as conn:
                    await conn.begin()
                    self._tx_conn = conn
                    try:
                        yield self
                        await conn.commit()
                    except Exception:
                        await conn.rollback()
                        raise
                    finally:
                        self._tx_conn = None
                return
            async with self._sqlite_lock:
                await self._sqlite.execute("BEGIN")  # type: ignore[union-attr]
                self._sqlite_tx = True
                try:
                    yield self
                    await self._sqlite.commit()  # type: ignore[union-attr]
                except Exception:
                    await self._sqlite.rollback()  # type: ignore[union-attr]
                    raise
                finally:
                    self._sqlite_tx = False

    async def execute(self, sql: str, params: Sequence[Any] = ()) -> None:
        if self.dialect == "postgres":
            conn = self._tx_conn
            if conn is not None:
                await conn.execute(self._to_pg(sql), *params)
            else:
                async with self._pg_pool.acquire() as acquired:
                    await acquired.execute(self._to_pg(sql), *params)
            return
        if self.dialect == "mysql":
            statement = self._to_params(sql)
            conn = self._tx_conn
            if conn is not None:
                async with conn.cursor() as cur:
                    await cur.execute(statement, tuple(params))
            else:
                async with self._mysql_pool.acquire() as acquired:
                    async with acquired.cursor() as cur:
                        await cur.execute(statement, tuple(params))
                    await acquired.commit()
            return
        if self._sqlite_tx:
            await self._sqlite.execute(sql, tuple(params))  # type: ignore[union-attr]
            return
        async with self._sqlite_lock:
            await self._sqlite.execute(sql, tuple(params))  # type: ignore[union-attr]
            await self._sqlite.commit()  # type: ignore[union-attr]

    async def executemany(self, sql: str, rows: Iterable[Sequence[Any]]) -> None:
        rows = list(rows)
        if not rows:
            return
        if self.dialect == "postgres":
            conn = self._tx_conn
            if conn is not None:
                await conn.executemany(self._to_pg(sql), rows)
            else:
                async with self._pg_pool.acquire() as acquired:
                    await acquired.executemany(self._to_pg(sql), rows)
            return
        if self.dialect == "mysql":
            statement = self._to_params(sql)
            conn = self._tx_conn
            if conn is not None:
                async with conn.cursor() as cur:
                    await cur.executemany(statement, rows)
            else:
                async with self._mysql_pool.acquire() as acquired:
                    async with acquired.cursor() as cur:
                        await cur.executemany(statement, rows)
                    await acquired.commit()
            return
        if self._sqlite_tx:
            await self._sqlite.executemany(sql, rows)  # type: ignore[union-attr]
            return
        async with self._sqlite_lock:
            await self._sqlite.executemany(sql, rows)  # type: ignore[union-attr]
            await self._sqlite.commit()  # type: ignore[union-attr]

    async def fetch(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        if self.dialect == "postgres":
            conn = self._tx_conn
            if conn is not None:
                records = await conn.fetch(self._to_pg(sql), *params)
            else:
                async with self._pg_pool.acquire() as acquired:
                    records = await acquired.fetch(self._to_pg(sql), *params)
            return [dict(r) for r in records]
        if self.dialect == "mysql":
            statement = self._to_params(sql)
            conn = self._tx_conn
            if conn is not None:
                async with conn.cursor() as cur:
                    await cur.execute(statement, tuple(params))
                    rows = await cur.fetchall()
                    columns = [item[0] for item in cur.description or []]
            else:
                async with self._mysql_pool.acquire() as acquired:
                    async with acquired.cursor() as cur:
                        await cur.execute(statement, tuple(params))
                        rows = await cur.fetchall()
                        columns = [item[0] for item in cur.description or []]
            return [dict(zip(columns, row)) for row in rows]
        if self._sqlite_tx:
            async with self._sqlite.execute(sql, tuple(params)) as cur:  # type: ignore[union-attr]
                rows = await cur.fetchall()
            return [dict(r) for r in rows]
        async with self._sqlite_lock:
            async with self._sqlite.execute(sql, tuple(params)) as cur:  # type: ignore[union-attr]
                rows = await cur.fetchall()
            return [dict(r) for r in rows]

    async def fetchrow(self, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        rows = await self.fetch(sql, params)
        return rows[0] if rows else None

    async def fetchval(self, sql: str, params: Sequence[Any] = ()) -> Any:
        row = await self.fetchrow(sql, params)
        if row is None:
            return None
        return next(iter(row.values()))

    async def upsert_sql(self, table: str, key_cols: Sequence[str], columns: Sequence[str]) -> str:
        """拼一条可移植的 UPSERT 语句，占位符统一用 `?`。"""
        cols = ", ".join(columns)
        placeholders = ", ".join("?" for _ in columns)
        if self.dialect == "mysql":
            updates = ", ".join(f"{c} = VALUES({c})" for c in columns if c not in key_cols)
            return (
                f"INSERT INTO {table} ({cols}) VALUES ({placeholders}) "
                f"ON DUPLICATE KEY UPDATE {updates}"
            )
        updates = ", ".join(f"{c} = excluded.{c}" for c in columns if c not in key_cols)
        if self.dialect == "postgres":
            return (
                f"INSERT INTO {table} ({cols}) VALUES ({placeholders}) "
                f"ON CONFLICT ({', '.join(key_cols)}) DO UPDATE SET {updates}"
            )
        return (
            f"INSERT INTO {table} ({cols}) VALUES ({placeholders}) "
            f"ON CONFLICT ({', '.join(key_cols)}) DO UPDATE SET {updates}"
        )

    async def ensure_vector_column(self, dim: int = 1024) -> bool:
        """PostgreSQL 且有 pgvector 时，补一个向量列并建 HNSW 索引。

        SQLite / 无扩展时返回 False，检索走 Python 余弦（见 app/vector.py）。
        """
        if self.dialect != "postgres":
            return False
        try:
            async with self._pg_pool.acquire() as conn:
                enabled = await conn.fetchval(
                    "SELECT 1 FROM pg_extension WHERE extname = 'vector'"
                )
                if not enabled:
                    await conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
                await conn.execute(
                    f"ALTER TABLE plat_chunks ADD COLUMN IF NOT EXISTS embedding vector({int(dim)})"
                )
                await conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_chunks_embedding ON plat_chunks "
                    "USING hnsw (embedding vector_cosine_ops)"
                )
            return True
        except Exception:
            return False

    async def _migrate_mcp_columns(self) -> None:
        """为旧库补齐新增列。

        PostgreSQL 与 SQLite 都没有统一的 `ADD COLUMN IF NOT EXISTS` 写法，
        这里逐条执行并忽略“列已存在”的错误，保证升级幂等。
        """
        statements = [
            "ALTER TABLE plat_tenants ADD COLUMN slug TEXT",
            "ALTER TABLE plat_tenants ADD COLUMN status TEXT NOT NULL DEFAULT 'active'",
            "ALTER TABLE plat_tenants ADD COLUMN plan TEXT NOT NULL DEFAULT 'standard'",
            "ALTER TABLE plat_tenants ADD COLUMN created_by TEXT",
            "ALTER TABLE plat_users ADD COLUMN email TEXT",
            "ALTER TABLE plat_users ADD COLUMN password_hash TEXT",
            "ALTER TABLE plat_users ADD COLUMN status TEXT NOT NULL DEFAULT 'active'",
            "ALTER TABLE plat_users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE plat_users ADD COLUMN last_login_at TEXT",
            "ALTER TABLE plat_sessions ADD COLUMN plan_mode INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE plat_sessions ADD COLUMN plan_id TEXT",
            "ALTER TABLE plat_subagents ADD COLUMN notified INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE plat_org_settings ADD COLUMN model_id TEXT",
            "ALTER TABLE plat_models ADD COLUMN api_key_enc TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plat_models ADD COLUMN price_input_per_mtok REAL NOT NULL DEFAULT 0",
            "ALTER TABLE plat_models ADD COLUMN price_output_per_mtok REAL NOT NULL DEFAULT 0",
            "ALTER TABLE plat_models ADD COLUMN group_name TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plat_mcp_servers ADD COLUMN auth_header_enc TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plat_org_settings ADD COLUMN monthly_token_quota INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE plat_org_settings ADD COLUMN monthly_cost_quota REAL NOT NULL DEFAULT 0",
            "ALTER TABLE plat_org_settings ADD COLUMN notify_webhook TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plat_org_settings ADD COLUMN config_json TEXT NOT NULL DEFAULT '{}'",
            "ALTER TABLE plat_mcp_servers ADD COLUMN builtin INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE plat_mcp_servers ADD COLUMN headers_json TEXT NOT NULL DEFAULT '{}'",
            "ALTER TABLE plat_mcp_servers ADD COLUMN status TEXT NOT NULL DEFAULT 'unknown'",
            "ALTER TABLE plat_mcp_servers ADD COLUMN tools_json TEXT NOT NULL DEFAULT '[]'",
            "ALTER TABLE plat_mcp_servers ADD COLUMN last_error TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plat_mcp_servers ADD COLUMN last_checked TEXT",
            "ALTER TABLE plat_chunks ADD COLUMN status TEXT NOT NULL DEFAULT 'active'",
            "ALTER TABLE plat_chunks ADD COLUMN chunk_type TEXT NOT NULL DEFAULT 'child'",
            "ALTER TABLE plat_chunks ADD COLUMN parent_chunk_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plat_chunks ADD COLUMN context_text TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plat_chunks ADD COLUMN content_hash TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plat_chunks ADD COLUMN version INTEGER NOT NULL DEFAULT 1",
            "ALTER TABLE plat_chunks ADD COLUMN embedding_model TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plat_chunks ADD COLUMN asset_kind TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plat_chunks ADD COLUMN asset_ref TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plat_chunks ADD COLUMN chunk_uid TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plat_chunks ADD COLUMN chunk_key TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plat_chunks ADD COLUMN valid_from TEXT",
            "ALTER TABLE plat_chunks ADD COLUMN valid_to TEXT",
            "ALTER TABLE plat_chunks ADD COLUMN tx_from TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plat_chunks ADD COLUMN tx_to TEXT",
            "ALTER TABLE plat_chunks ADD COLUMN superseded_by TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plat_chunks ADD COLUMN change_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plat_chunks ADD COLUMN embedding_dim INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE plat_chunks ADD COLUMN embedding_hash TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plat_index_events ADD COLUMN doc_version INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE plat_index_events ADD COLUMN before_hash TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plat_index_events ADD COLUMN after_hash TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plat_index_events ADD COLUMN changed_chunks TEXT NOT NULL DEFAULT '[]'",
            "ALTER TABLE plat_index_events ADD COLUMN actor TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plat_index_events ADD COLUMN reason TEXT NOT NULL DEFAULT ''",
        ]
        for statement in statements:
            try:
                await self.execute(statement)
            except Exception:
                continue

    async def _ensure_schema(self) -> None:
        """建表；索引在补列之后再建，避免旧库缺列导致失败。"""
        if self.dialect == "mysql":
            async with self._mysql_pool.acquire() as conn:
                async with conn.cursor() as cur:
                    for statement in _to_mysql_schema(_SCHEMA).split(";"):
                        stripped = statement.strip()
                        if stripped:
                            await cur.execute(stripped)
                await conn.commit()
        elif self.dialect == "postgres":
            async with self._pg_pool.acquire() as conn:
                await conn.execute(_SCHEMA)
        else:
            async with self._sqlite_lock:
                await self._sqlite.executescript(_SCHEMA)  # type: ignore[union-attr]
                await self._sqlite.commit()  # type: ignore[union-attr]

    async def _ensure_indexes(self) -> None:
        """建索引；同样忽略“已存在”的报错。"""
        statements = [line.strip() for line in _INDEXES.split(";") if line.strip()]
        for statement in statements:
            if self.dialect == "mysql":
                statement = _to_mysql_index(statement)
            try:
                await self.execute(statement)
            except Exception:
                continue


database = Database()