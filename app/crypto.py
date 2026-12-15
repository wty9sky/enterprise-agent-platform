"""密钥加密（静态加密）。

模型 API Key、MCP 认证头这类凭据不能明文落库。这里用对称加密（Fernet）：
密钥来自 `ENCRYPTION_KEY`（Fernet key）或 `SECRET_KEY`（派生），两者都没有时
首次启动生成 `config/secret.key`（600），并打一条告警。

密文带 `enc:v1:` 前缀，读到不带前缀的值按明文处理并自动迁移，保证老库可平滑升级。
"""

from __future__ import annotations

import base64
import hashlib
import logging
import threading
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from app.config import BASE_DIR, settings

logger = logging.getLogger("agentplatform.crypto")

_PREFIX = "enc:v1:"
_lock = threading.Lock()
_fernet: Fernet | None = None


def _load_key() -> tuple[bytes, str]:
    """返回 (fernet key, 来源说明)。"""
    if settings.encryption_key:
        return settings.encryption_key.encode("utf-8"), "ENCRYPTION_KEY"
    if settings.secret_key:
        # 把任意长度的 SECRET_KEY 派生成合法的 32 字节 Fernet key
        digest = hashlib.sha256(settings.secret_key.encode("utf-8")).digest()
        return base64.urlsafe_b64encode(digest), "SECRET_KEY 派生"

    path: Path = settings.secret_key_path
    if path.exists():
        return path.read_text(encoding="utf-8").strip().encode("utf-8"), str(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    key = Fernet.generate_key()
    path.write_text(key.decode("utf-8"), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    logger.warning("未配置 ENCRYPTION_KEY/SECRET_KEY，已生成 %s，请勿提交到版本库", path)
    return key, str(path)


def _box() -> Fernet:
    global _fernet
    if _fernet is None:
        with _lock:
            if _fernet is None:
                key, source = _load_key()
                _fernet = Fernet(key)
                logger.info("凭据加密已启用（密钥来源：%s）", source)
    return _fernet


def encrypt(plain: str) -> str:
    """加密并加前缀；空值原样返回空串，避免产生无意义的密文。"""
    if not plain:
        return ""
    if plain.startswith(_PREFIX):
        return plain
    token = _box().encrypt(plain.encode("utf-8")).decode("utf-8")
    return _PREFIX + token


def decrypt(value: str) -> str:
    """解密；不带前缀视为历史明文，原样返回（由迁移逻辑负责回填密文）。"""
    if not value:
        return ""
    if not value.startswith(_PREFIX):
        return value
    try:
        return _box().decrypt(value[len(_PREFIX):].encode("utf-8")).decode("utf-8")
    except InvalidToken:
        logger.error("凭据解密失败（密钥可能已更换），该条记录按空值处理")
        return ""


def is_encrypted(value: str) -> bool:
    return bool(value) and value.startswith(_PREFIX)


async def migrate_plaintext_secrets(db) -> int:
    """把历史明文密钥就地加密；返回迁移条数。幂等。"""
    migrated = 0
    rows = await db.fetch("SELECT id, api_key, api_key_enc FROM plat_models")
    for row in rows:
        if row.get("api_key"):
            await db.execute(
                "UPDATE plat_models SET api_key_enc = ?, api_key = '' WHERE id = ?",
                (encrypt(row["api_key"]), row["id"]),
            )
            migrated += 1
    rows = await db.fetch("SELECT id, auth_header, auth_header_enc FROM plat_mcp_servers")
    for row in rows:
        if row.get("auth_header"):
            await db.execute(
                "UPDATE plat_mcp_servers SET auth_header_enc = ?, auth_header = '' WHERE id = ?",
                (encrypt(row["auth_header"]), row["id"]),
            )
            migrated += 1
    if migrated:
        logger.info("已加密迁移 %d 条历史明文凭据", migrated)
    return migrated


__all__ = ["encrypt", "decrypt", "is_encrypted", "migrate_plaintext_secrets", "BASE_DIR"]