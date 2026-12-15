"""鉴权：口令哈希、令牌、登录锁定、RBAC 与邀请码。"""

from __future__ import annotations

import pytest

from app.auth.models import Role
from app.auth.security import hash_password, password_problem, token_digest, verify_password
from app.auth.service import AuthError, AuthService


def test_password_hash_roundtrip() -> None:
    encoded = hash_password("Alice@123456")
    assert encoded.startswith("scrypt$")
    assert verify_password("Alice@123456", encoded)
    assert not verify_password("wrong", encoded)
    assert not verify_password("Alice@123456", "broken")


def test_password_policy() -> None:
    assert password_problem("short") is not None
    assert password_problem("alllowercase123") is not None
    assert password_problem("NoDigitsHere") is not None
    assert password_problem("Alice@123456") is None


def test_token_digest_is_stable() -> None:
    assert token_digest("abc") == token_digest("abc")
    assert token_digest("abc") != token_digest("abd")


@pytest.fixture()
def auth(env) -> AuthService:
    from app.auth.service import AuthService

    return AuthService(
        accounts=env.accounts,
        tokens=env.tokens,
        invites=env.invites,
        tenants=env.tenants,
        rules=env.rules,
        skills=env.skills,
        org_settings=env.org_settings,
        audit=env.audit,
    )


async def test_login_and_authenticate(auth: AuthService, env) -> None:
    account, token = await auth.login(email="alice@acme.local", password="Alice@123456", source="test")
    assert account.role is Role.ORG_ADMIN
    principal = await auth.authenticate(token)
    assert principal.org_id == "acme"
    assert principal.is_platform_admin is False
    assert principal.can_manage_org("acme")
    assert not principal.can_manage_org("globex")


async def test_bad_password_counts_and_locks(auth: AuthService, env, monkeypatch) -> None:
    from app.config import settings

    monkeypatch.setattr(settings, "login_max_failures", 2)
    for _ in range(2):
        with pytest.raises(AuthError):
            await auth.login(email="alice@acme.local", password="wrong", source="1.1.1.1")
    with pytest.raises(AuthError) as exc:
        await auth.login(email="alice@acme.local", password="Alice@123456", source="1.1.1.1")
    assert exc.value.status == 429


async def test_register_creates_org_and_admin(auth: AuthService, env) -> None:
    account, token = await auth.register_org(
        org_name="新客户",
        slug="newco",
        email="founder@newco.test",
        password="Founder@12345",
        display_name="Founder",
        source="test",
    )
    assert account.org_id == "newco"
    assert account.role is Role.ORG_ADMIN
    org = await env.tenants.get_org("newco")
    assert org is not None and org["status"] == "active"
    # 新租户自动带上默认规则
    rules = await env.rules.list("newco")
    assert any(rule.tool_name == "sql_query" for rule in rules)


async def test_invite_flow(auth: AuthService, env) -> None:
    admin, _ = await auth.login(email="alice@acme.local", password="Alice@123456", source="test")
    principal = await auth.authenticate(_)
    invite = await auth.create_invite(actor=principal, org_id="acme", role=Role.MEMBER, ttl_hours=2)
    joined, token = await auth.join_org(
        code=invite["code"],
        email="newbie@acme.local",
        password="Newbie@12345",
        display_name="Newbie",
        source="test",
    )
    assert joined.org_id == "acme"
    assert joined.role is Role.MEMBER
    with pytest.raises(AuthError):
        await auth.join_org(
            code=invite["code"],
            email="again@acme.local",
            password="Again@123456",
            display_name="Again",
            source="test",
        )


async def test_member_cannot_create_user(auth: AuthService, env) -> None:
    _, token = await auth.login(email="bob@acme.local", password="Bob@123456", source="test")
    principal = await auth.authenticate(token)
    with pytest.raises(AuthError) as exc:
        await auth.create_user(
            actor=principal, org_id="acme", email="x@acme.local", name="X", role=Role.MEMBER
        )
    assert exc.value.status == 403


async def test_change_password_revokes_other_tokens(auth: AuthService, env) -> None:
    account, first = await auth.login(email="alice@acme.local", password="Alice@123456", source="a")
    principal = await auth.authenticate(first)
    _, second = await auth.login(email="alice@acme.local", password="Alice@123456", source="b")

    await auth.change_password(principal, "Alice@123456", "Alice@654321")
    # 当前会话保持可用
    await auth.authenticate(first)
    # 另一个会话被吊销
    with pytest.raises(AuthError):
        await auth.authenticate(second)
    # 新口令可登录
    await auth.login(email="alice@acme.local", password="Alice@654321", source="c")


async def test_disabled_account_cannot_login(auth: AuthService, env) -> None:
    await env.accounts.set_status("acme", "bob", "disabled")
    with pytest.raises(AuthError) as exc:
        await auth.login(email="bob@acme.local", password="Bob@123456", source="test")
    assert exc.value.status == 403