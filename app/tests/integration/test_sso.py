"""OpenID Connect sign-in against a fake provider with real RS256-signed tokens.

Needs DATABASE_URL and TEST_DATABASE_URL pointing at a migrated database.
"""

from __future__ import annotations

import os
import time
import uuid
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
import pytest_asyncio
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import delete

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not configured"),
]

ISSUER = "https://idp.example.test"
CLIENT_ID = "freightflow-test"
APP = "https://app.example.test"


class FakeProvider:
    def __init__(self) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.claims: dict = {}
        self.signing_key = self.key
        self.codes: list[str] = []

    def jwks(self) -> dict:
        public = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        return {"keys": [{**public, "kid": "k1", "use": "sig", "alg": "RS256"}]}

    async def get_json(self, url: str) -> dict:
        if url == f"{ISSUER}/.well-known/openid-configuration":
            return {"issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/authorize",
                    "token_endpoint": f"{ISSUER}/token", "jwks_uri": f"{ISSUER}/jwks"}
        if url == f"{ISSUER}/jwks":
            return self.jwks()
        raise AssertionError(url)

    async def post_form(self, url: str, data: dict, auth=None) -> dict:
        assert url == f"{ISSUER}/token" and data["grant_type"] == "authorization_code"
        assert data["code_verifier"] and data["redirect_uri"].endswith("/auth/oidc/callback")
        self.codes.append(data["code"])
        now = int(time.time())
        claims = {"iss": ISSUER, "aud": CLIENT_ID, "sub": "user-1", "iat": now, "exp": now + 300,
                  "nonce": self.nonce, **self.claims}
        token = jwt.encode(claims, self.signing_key, algorithm="RS256", headers={"kid": "k1"})
        return {"id_token": token, "token_type": "Bearer"}


@pytest_asyncio.fixture
async def sso(monkeypatch):
    import httpx

    from app.config import get_settings
    from app.db.session import AsyncSessionLocal, engine
    from app.main import app
    from app.models import db_models as m
    from app.services import oidc

    settings = get_settings()
    for name, value in (("oidc_issuer", ISSUER), ("oidc_client_id", CLIENT_ID),
                        ("oidc_redirect_uri", f"{APP}/api/auth/oidc/callback"), ("frontend_url", APP)):
        monkeypatch.setattr(settings, name, value)
    provider = FakeProvider()
    monkeypatch.setattr(oidc, "_get_json", provider.get_json)
    monkeypatch.setattr(oidc, "_post_form", provider.post_form)
    oidc._cache.clear()

    workspace = f"sso-{uuid.uuid4().hex[:8]}"
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        client.workspace = workspace
        client.provider = provider
        client.email = f"asha@{workspace}.example.test"
        signup = await client.post("/auth/signup", json={
            "workspace_id": workspace, "company_name": "SSO Foods", "display_name": "Asha",
            "email": client.email, "password": "s3cure-pass",
        })
        assert signup.status_code == 201, signup.text
        client.admin = {"Authorization": f"Bearer {signup.json()['token']}"}
        yield client

    oidc._cache.clear()
    async with AsyncSessionLocal() as db:
        for model in (m.UserSession, m.AppUser, m.Company):
            await db.execute(delete(model).where(model.tenant_id == workspace))
        await db.commit()
    await engine.dispose()


async def _start(client) -> dict:
    start = await client.get("/auth/oidc/start")
    assert start.status_code == 302
    location = urlsplit(start.headers["location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == f"{ISSUER}/authorize"
    params = {k: v[0] for k, v in parse_qs(location.query).items()}
    assert params["code_challenge_method"] == "S256" and params["client_id"] == CLIENT_ID
    client.provider.nonce = params["nonce"]
    return params


async def _callback(client, params: dict, **claims) -> str:
    client.provider.claims = {"email": client.email, "email_verified": True, **claims}
    response = await client.get("/auth/oidc/callback", params={"code": "c-1", "state": params["state"]})
    assert response.status_code == 302
    return response.headers["location"]


@pytest.mark.asyncio
async def test_sso_signs_in_by_verified_email_through_a_one_time_ticket(sso):
    config = (await sso.get("/auth/oidc/config")).json()
    assert config["enabled"] is True

    params = await _start(sso)
    location = await _callback(sso, params, email=sso.email.upper())
    assert location.startswith(f"{APP}/#/sso?ticket=")
    ticket = parse_qs(urlsplit(location.replace("/#/", "/")).query)["ticket"][0]

    session = await sso.post("/auth/oidc/exchange", json={"ticket": ticket})
    assert session.status_code == 200, session.text
    assert session.json()["user"]["tenant_id"] == sso.workspace
    token = session.json()["token"]
    assert token not in location
    me = await sso.get("/session", headers={"Authorization": f"Bearer {token}"})
    assert me.json()["email"] == sso.email

    assert (await sso.post("/auth/oidc/exchange", json={"ticket": ticket})).status_code == 401
    # The login state is single-use too.
    replay = await sso.get("/auth/oidc/callback", params={"code": "c-2", "state": params["state"]})
    assert replay.headers["location"].endswith("sso_error=expired")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("claims", "error"),
    [
        ({"email_verified": False}, "email_not_verified"),
        ({"email": "stranger@example.test"}, "no_account"),
        ({"aud": "another-client"}, "invalid_token"),
        ({"iss": "https://evil.example.test"}, "invalid_token"),
        ({"nonce": "not-the-nonce"}, "invalid_token"),
        ({"exp": int(time.time()) - 3600}, "invalid_token"),
    ],
)
async def test_sso_rejects_untrustworthy_tokens(sso, claims, error):
    params = await _start(sso)
    location = await _callback(sso, params, **claims)
    assert location == f"{APP}/#/signin?sso_error={error}"


@pytest.mark.asyncio
async def test_sso_rejects_a_token_signed_by_another_key(sso):
    params = await _start(sso)
    sso.provider.signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    location = await _callback(sso, params)
    assert location.endswith("sso_error=invalid_token")


@pytest.mark.asyncio
async def test_workspace_can_require_sso_for_password_users(sso):
    company = (await sso.get("/company", headers=sso.admin)).json()
    body = {k: company[k] for k in ("legal_name", "display_name", "country", "timezone", "billing_email")}
    required = await sso.put("/company", headers=sso.admin, json={**body, "sso_required": True})
    assert required.status_code == 200 and required.json()["sso_required"] is True

    member = f"mani@{sso.workspace}.example.test"
    assert (await sso.post("/users", headers=sso.admin, json={
        "display_name": "Mani", "email": member, "role": "manager", "password": "member-pass-1",
    })).status_code == 201
    refused = await sso.post("/auth/login", json={"email": member, "password": "member-pass-1"})
    assert refused.status_code == 403 and "single sign-on" in refused.json()["detail"]
    # Workspace admins keep password sign-in as the fallback.
    assert (await sso.post("/auth/login", json={"email": sso.email, "password": "s3cure-pass"})).status_code == 200

    params = await _start(sso)
    assert "ticket=" in await _callback(sso, params)


@pytest.mark.asyncio
async def test_sso_cannot_be_required_when_not_configured(sso, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "oidc_issuer", "")
    company = (await sso.get("/company", headers=sso.admin)).json()
    body = {k: company[k] for k in ("legal_name", "display_name", "country", "timezone", "billing_email")}
    assert (await sso.put("/company", headers=sso.admin, json={**body, "sso_required": True})).status_code == 422
    assert (await sso.get("/auth/oidc/start")).status_code == 404
    assert (await sso.get("/auth/oidc/config")).json()["enabled"] is False
