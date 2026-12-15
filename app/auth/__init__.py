"""鉴权包入口：对外只暴露模型、服务与依赖。"""

from app.auth.deps import (
    clear_session_cookies,
    get_principal,
    optional_principal,
    require_admin,
    require_platform_admin,
    set_session_cookies,
)
from app.auth.models import PLATFORM_ORG_ID, Account, Principal, Role
from app.auth.service import AuthError, AuthService

__all__ = [
    "PLATFORM_ORG_ID",
    "Account",
    "AuthError",
    "AuthService",
    "Principal",
    "Role",
    "clear_session_cookies",
    "get_principal",
    "optional_principal",
    "require_admin",
    "require_platform_admin",
    "set_session_cookies",
]