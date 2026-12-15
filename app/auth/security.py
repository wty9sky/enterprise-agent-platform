"""密码哈希、令牌生成与常量时间比较。

只用标准库：scrypt 做口令哈希，secrets 生成令牌，sha256 存令牌摘要，
保证数据库里没有可直接复用的明文凭据。
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_DKLEN = 32


def hash_password(password: str) -> str:
    """返回 `scrypt$n$r$p$salt$hash` 形式的可存储字符串。"""
    if not password:
        raise ValueError("口令不能为空")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_DKLEN,
    )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    """校验口令；任何格式异常都按失败处理，不抛异常。"""
    try:
        scheme, n, r, p, salt_hex, digest_hex = encoded.split("$")
        if scheme != "scrypt":
            return False
        digest = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(bytes.fromhex(digest_hex)),
        )
        return hmac.compare_digest(digest.hex(), digest_hex)
    except Exception:
        return False


def new_token() -> str:
    """生成 32 字节的 URL 安全随机令牌。"""
    return secrets.token_urlsafe(32)


def token_digest(token: str) -> str:
    """令牌只存摘要，泄漏数据库也无法直接冒用。"""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def password_problem(password: str) -> str | None:
    """弱口令检查：返回问题描述，合格返回 None。"""
    if len(password) < 10:
        return "口令至少 10 位"
    if password.lower() == password or password.upper() == password:
        return "口令需要同时包含大小写字母"
    if not any(char.isdigit() for char in password):
        return "口令需要包含数字"
    return None