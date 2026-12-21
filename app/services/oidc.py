"""OpenID Connect sign-in: authorization code flow with PKCE.

The provider is configured per deployment (``OIDC_ISSUER``, ``OIDC_CLIENT_ID``
and so on); any standards-compliant provider works (Google Workspace,
Microsoft Entra ID, Okta, Keycloak). The ID token is verified locally against
the provider's published keys: signature, issuer, audience, expiry and the
nonce bound to this browser's login attempt. Only a verified email that
belongs to an active account signs anyone in.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlencode

import httpx
import jwt
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import hash_token
from app.config import get_settings
from app.models.db_models import AuthHandoff

settings = get_settings()

STATE_TTL = timedelta(minutes=10)
TICKET_TTL = timedelta(seconds=60)
_METADATA_TTL_SECONDS = 3600
_ALLOWED_ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512"]
_cache: dict[str, tuple[float, dict]] = {}


class OidcError(Exception):
    """A sign-in attempt that must fail. ``code`` is safe to show in a URL."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


@dataclass(frozen=True)
class VerifiedIdentity:
    subject: str
    email: str
    name: str | None


# ── HTTP (separate so tests can replace them) ────────────────────────────────

async def _get_json(url: str) -> dict:
    async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
        response = await client.get(url, headers={"Accept": "application/json"})
        response.raise_for_status()
        return response.json()


async def _post_form(url: str, data: dict, auth: tuple[str, str] | None = None) -> dict:
    async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
        response = await client.post(url, data=data, auth=auth, headers={"Accept": "application/json"})
        if response.status_code >= 400:
            raise OidcError("token_exchange_failed", f"token endpoint returned {response.status_code}")
        return response.json()


async def _cached_json(url: str, refresh: bool = False) -> dict:
    hit = _cache.get(url)
    if hit and not refresh and time.monotonic() - hit[0] < _METADATA_TTL_SECONDS:
        return hit[1]
    try:
        value = await _get_json(url)
    except (httpx.HTTPError, ValueError) as exc:
        raise OidcError("provider_unavailable", f"could not read {url}: {exc}") from exc
    _cache[url] = (time.monotonic(), value)
    return value


async def provider_metadata() -> dict:
    issuer = settings.oidc_issuer.rstrip("/")
    metadata = await _cached_json(f"{issuer}/.well-known/openid-configuration")
    if metadata.get("issuer", "").rstrip("/") != issuer:
        raise OidcError("provider_misconfigured", "discovery issuer does not match OIDC_ISSUER")
    return metadata


# ── Handoffs: login state and SSO tickets ────────────────────────────────────

def _s256(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


async def _store(db: AsyncSession, kind: str, data: dict, ttl: timedelta) -> str:
    value = secrets.token_urlsafe(32)
    now = datetime.utcnow()
    db.add(AuthHandoff(value_hash=hash_token(value), kind=kind, data=data, created_at=now, expires_at=now + ttl))
    await db.flush()
    return value


async def consume(db: AsyncSession, kind: str, value: str) -> dict | None:
    """Use a handoff once; None when unknown, expired or already used."""
    if not value:
        return None
    now = datetime.utcnow()
    row = (await db.execute(
        update(AuthHandoff)
        .where(
            AuthHandoff.value_hash == hash_token(value),
            AuthHandoff.kind == kind,
            AuthHandoff.consumed_at.is_(None),
            AuthHandoff.expires_at > now,
        )
        .values(consumed_at=now)
        .returning(AuthHandoff.data)
    )).first()
    return row[0] if row else None


async def authorization_url(db: AsyncSession) -> str:
    metadata = await provider_metadata()
    verifier = secrets.token_urlsafe(48)
    nonce = secrets.token_urlsafe(24)
    state = await _store(db, "oidc_state", {"verifier": verifier, "nonce": nonce}, STATE_TTL)
    query = urlencode({
        "response_type": "code",
        "client_id": settings.oidc_client_id,
        "redirect_uri": settings.oidc_redirect_uri,
        "scope": settings.oidc_scopes,
        "state": state,
        "nonce": nonce,
        "code_challenge": _s256(verifier),
        "code_challenge_method": "S256",
    })
    return f"{metadata['authorization_endpoint']}?{query}"


async def issue_ticket(db: AsyncSession, user_id: str) -> str:
    return await _store(db, "sso_ticket", {"user_id": user_id}, TICKET_TTL)


# ── Code exchange and ID-token verification ──────────────────────────────────

async def _signing_key(token: str, jwks_uri: str):
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise OidcError("invalid_token", str(exc)) from exc
    if header.get("alg") not in _ALLOWED_ALGORITHMS:
        raise OidcError("invalid_token", f"unsupported algorithm {header.get('alg')!r}")
    for refresh in (False, True):  # refetch once when the provider rotated keys
        keys = (await _cached_json(jwks_uri, refresh=refresh)).get("keys", [])
        for key in keys:
            if header.get("kid") in (None, key.get("kid")) and key.get("use", "sig") == "sig":
                try:
                    return jwt.PyJWK(key, algorithm=header["alg"]).key, header["alg"]
                except jwt.PyJWTError:
                    continue
    raise OidcError("invalid_token", "no matching signing key")


async def verify_id_token(id_token: str, nonce: str) -> VerifiedIdentity:
    metadata = await provider_metadata()
    key, algorithm = await _signing_key(id_token, metadata["jwks_uri"])
    try:
        claims = jwt.decode(
            id_token, key=key, algorithms=[algorithm],
            audience=settings.oidc_client_id, issuer=metadata["issuer"],
            options={"require": ["exp", "iat", "iss", "aud", "sub"]}, leeway=60,
        )
    except jwt.PyJWTError as exc:
        raise OidcError("invalid_token", str(exc)) from exc
    if not secrets.compare_digest(str(claims.get("nonce", "")).encode("utf-8"), nonce.encode("utf-8")):
        raise OidcError("invalid_token", "nonce mismatch")
    email = claims.get("email")
    verified = claims.get("email_verified")
    if isinstance(verified, str):  # some providers send "true"
        verified = verified.lower() == "true"
    if not email or verified is not True:
        raise OidcError("email_not_verified", "the provider did not return a verified email")
    return VerifiedIdentity(subject=str(claims["sub"]), email=str(email), name=claims.get("name"))


async def complete_sign_in(db: AsyncSession, code: str, state: str) -> VerifiedIdentity:
    attempt = await consume(db, "oidc_state", state)
    if attempt is None:
        raise OidcError("expired", "unknown, expired or reused login state")
    metadata = await provider_metadata()
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": settings.oidc_redirect_uri,
        "code_verifier": attempt["verifier"],
        "client_id": settings.oidc_client_id,
    }
    auth = (settings.oidc_client_id, settings.oidc_client_secret) if settings.oidc_client_secret else None
    try:
        tokens = await _post_form(metadata["token_endpoint"], form, auth=auth)
    except httpx.HTTPError as exc:
        raise OidcError("provider_unavailable", str(exc)) from exc
    id_token = tokens.get("id_token")
    if not isinstance(id_token, str):
        raise OidcError("token_exchange_failed", "no id_token in the token response")
    return await verify_id_token(id_token, attempt["nonce"])
