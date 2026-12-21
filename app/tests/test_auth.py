import base64

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app.auth import (
    AuthenticatedUser,
    bootstrap_identity,
    hash_password,
    hash_token,
    require_admin,
    require_current_user,
    require_manager,
    require_user,
    verify_password,
)


def _request(headers: dict[str, str]) -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "method": "GET", "path": "/", "headers": raw, "query_string": b""})


def _basic(user: str, password: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


def test_password_hash_round_trip_and_salting() -> None:
    first = hash_password("correct horse", iterations=1000)
    second = hash_password("correct horse", iterations=1000)
    assert first != second
    assert verify_password("correct horse", first)
    assert not verify_password("wrong horse", first)
    assert not verify_password("anything", "not-a-hash")
    assert not verify_password("anything", None)


def test_token_hash_is_stable_and_not_the_token() -> None:
    assert hash_token("abc") == hash_token("abc")
    assert hash_token("abc") != "abc" and len(hash_token("abc")) == 64


def test_demo_identity_is_limited_to_demo_tenant() -> None:
    demo = bootstrap_identity("demo", "demo", "demo")
    assert demo is not None and demo.is_demo and demo.role == "admin"
    assert bootstrap_identity("demo", "demo", "acme") is None


def test_there_is_no_environment_admin() -> None:
    assert bootstrap_identity("admin", "admin", "acme") is None
    assert bootstrap_identity("admin", "admin", "demo") is None


def test_bootstrap_can_be_disabled(monkeypatch) -> None:
    from app import auth

    monkeypatch.setattr(auth.settings, "bootstrap_auth_enabled", False)
    assert bootstrap_identity("demo", "demo", "demo") is None


@pytest.mark.asyncio
async def test_basic_auth_rejects_wrong_password_and_missing_credentials() -> None:
    with pytest.raises(HTTPException) as wrong:
        await require_current_user(_request({"Authorization": _basic("admin", "nope")}), db=None)
    assert wrong.value.status_code == 401
    with pytest.raises(HTTPException) as missing:
        await require_current_user(_request({}), db=None)
    assert missing.value.status_code == 401


@pytest.mark.asyncio
async def test_basic_auth_admin_admin_is_rejected() -> None:
    with pytest.raises(HTTPException) as exc:
        await require_current_user(
            _request({"Authorization": _basic("admin", "admin"), "X-Tenant-ID": "acme"}), db=None
        )
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_basic_demo_identity_uses_the_demo_workspace() -> None:
    user = await require_current_user(
        _request({"Authorization": _basic("demo", "demo"), "X-Tenant-ID": "demo"}), db=None
    )
    assert user.tenant_id == "demo" and user.is_demo


@pytest.mark.asyncio
async def test_role_dependencies() -> None:
    viewer = AuthenticatedUser(username="v", role="viewer", tenant_id="acme")
    user = AuthenticatedUser(username="u", role="user", tenant_id="acme")
    manager = AuthenticatedUser(username="m", role="manager", tenant_id="acme")
    admin = AuthenticatedUser(username="a", role="admin", tenant_id="acme")
    legacy = AuthenticatedUser(username="r", role="reviewer", tenant_id="acme")  # unknown roles get nothing

    for dependency, allowed, denied in (
        (require_user, [user, manager, admin], [viewer, legacy]),
        (require_manager, [manager, admin], [viewer, user, legacy]),
        (require_admin, [admin], [viewer, user, manager, legacy]),
    ):
        for identity in allowed:
            assert await dependency(identity) is identity
        for identity in denied:
            with pytest.raises(HTTPException) as exc:
                await dependency(identity)
            assert exc.value.status_code == 403


def test_legacy_dashboard_is_gone() -> None:
    from app.main import app

    paths = {getattr(route, "path", "") for route in app.routes}
    assert not any(path.startswith("/dashboard") for path in paths)


def test_demo_sign_in_opens_the_demo_workspace_as_admin(monkeypatch) -> None:
    from app import auth

    demo = auth.bootstrap_sign_in("demo", "demo")
    assert demo is not None and demo.tenant_id == auth.settings.demo_tenant_id
    assert demo.role == "admin" and demo.is_demo
    assert auth.bootstrap_sign_in("demo", "wrong") is None
    assert auth.bootstrap_sign_in("admin", "admin") is None
    assert auth.bootstrap_sign_in("someone@example.com", "demo") is None

    monkeypatch.setattr(auth.settings, "bootstrap_auth_enabled", False)
    assert auth.bootstrap_sign_in("demo", "demo") is None
