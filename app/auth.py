"""Authentication and authorization.

Workspace users sign in with their email and password (or through OpenID
Connect) and receive an opaque bearer token; only its SHA-256 is stored. An
email belongs to one account, so the workspace comes from the account. A
session is bound to its workspace, so changing ``X-Tenant-ID`` cannot reach
another one.

The shared demo identity (``DEMO_USERNAME``/``DEMO_PASSWORD``, ``demo``/``demo``
by default) is the only identity configured from the environment. It signs in
as workspace admin of the demo workspace only, cannot change workspace-wide
settings (see ``require_workspace_owner``) and is switched off with
``BOOTSTRAP_AUTH_ENABLED=false``. There is no environment admin: an admin that
acts on any workspace over HTTP Basic is not safe on a public deployment.

Roles, each including the ones before it:
``viewer`` reads everything;
``user`` enters invoices, shipments and BOLs and corrects held invoices;
``manager`` decides reviews, re-audits, resolves disputes and maintains
carriers, contracts and other master data (including deletes);
``admin`` (workspace admin) also manages the team, company, SSO policy and
partner firms, deletes invoices and runs admin tools.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.session import get_db
from app.models.db_models import AppUser, UserSession
from app.tenancy import normalize_tenant_id

settings = get_settings()

ROLES = ("viewer", "user", "manager", "admin")
ROLE_RANK = {role: rank for rank, role in enumerate(ROLES)}
PBKDF2_ITERATIONS = 600_000
_LAST_SEEN_RESOLUTION = timedelta(minutes=5)


# ── Passwords and tokens ─────────────────────────────────────────────────────

def hash_password(password: str, iterations: int = PBKDF2_ITERATIONS) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return "pbkdf2_sha256${}${}${}".format(
        iterations,
        base64.b64encode(salt).decode("ascii"),
        base64.b64encode(digest).decode("ascii"),
    )


def verify_password(password: str, stored: str | None) -> bool:
    try:
        scheme, iterations, salt_b64, digest_b64 = (stored or "").split("$")
        if scheme != "pbkdf2_sha256":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iterations))
    except (ValueError, binascii.Error):
        return False
    return hmac.compare_digest(actual, expected)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ── Identity ─────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class AuthenticatedUser:
    username: str
    role: str
    tenant_id: str
    display_name: str = ""
    email: str | None = None
    user_id: str | None = None
    is_demo: bool = False
    is_bootstrap: bool = False
    session_hash: str | None = None

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    def has_role(self, minimum: str) -> bool:
        return ROLE_RANK.get(self.role, -1) >= ROLE_RANK[minimum]


def _unauthorized(detail: str = "Invalid authentication credentials") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": 'Bearer, Basic realm="FreightFlow"'},
    )


def constant_time_equals(supplied: str, expected: str) -> bool:
    """Compare secrets in constant time; str compare_digest rejects non-ASCII input."""
    return secrets.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


def bootstrap_identity(username: str, password: str, tenant_id: str) -> AuthenticatedUser | None:
    """The shared demo identity, only for the demo workspace; None when disabled or wrong."""
    if not settings.bootstrap_auth_enabled:
        return None
    if (
        constant_time_equals(tenant_id, settings.demo_tenant_id)
        and constant_time_equals(username, settings.demo_username)
        and constant_time_equals(password, settings.demo_password)
    ):
        return AuthenticatedUser(
            username=username,
            role="admin",
            tenant_id=tenant_id,
            display_name="Demo administrator",
            is_demo=True,
            is_bootstrap=True,
        )
    return None


def bootstrap_sign_in(identifier: str, password: str) -> AuthenticatedUser | None:
    """App sign-in for the demo identity, which has no email; it opens the demo workspace."""
    if constant_time_equals(identifier, settings.demo_username):
        return bootstrap_identity(identifier, password, settings.demo_tenant_id)
    return None


def _header_tenant(request: Request) -> str | None:
    raw = request.headers.get("X-Tenant-ID")
    if raw is None or not raw.strip():
        return None
    try:
        return normalize_tenant_id(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _parse_basic(value: str) -> tuple[str, str]:
    try:
        decoded = base64.b64decode(value, validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError) as exc:
        raise _unauthorized() from exc
    username, sep, password = decoded.partition(":")
    if not sep:
        raise _unauthorized()
    return username, password


async def _session_user(db: AsyncSession, token: str) -> AuthenticatedUser:
    now = datetime.utcnow()
    token_hash = hash_token(token)
    row = (await db.execute(select(UserSession).where(UserSession.token_hash == token_hash))).scalars().first()
    if row is None or row.revoked_at is not None or row.expires_at <= now:
        raise _unauthorized("Session expired or signed out")

    role, display_name, email = row.role, row.display_name, row.email
    if row.user_id:
        # Role and status changes apply immediately to existing sessions.
        user = await db.get(AppUser, row.user_id)
        if user is None or user.status != "active" or user.tenant_id != row.tenant_id:
            raise _unauthorized("Account is disabled")
        role, display_name, email = user.role, user.display_name, user.email

    if row.last_seen_at is None or now - row.last_seen_at > _LAST_SEEN_RESOLUTION:
        await db.execute(
            update(UserSession).where(UserSession.token_hash == token_hash).values(last_seen_at=now)
        )
        await db.commit()

    return AuthenticatedUser(
        username=row.username,
        role=role,
        tenant_id=row.tenant_id,
        display_name=display_name,
        email=email,
        user_id=row.user_id,
        is_demo=row.tenant_id == settings.demo_tenant_id and row.user_id is None,
        is_bootstrap=row.user_id is None,
        session_hash=token_hash,
    )


async def require_current_user(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> AuthenticatedUser:
    header_tenant = _header_tenant(request)
    authorization = request.headers.get("Authorization", "")
    scheme, _, value = authorization.partition(" ")
    scheme = scheme.lower()

    if scheme == "bearer" and value.strip():
        user = await _session_user(db, value.strip())
        if header_tenant is not None and header_tenant != user.tenant_id:
            raise HTTPException(status_code=403, detail="This session belongs to another workspace")
        return user

    if scheme == "basic" and value.strip():
        username, password = _parse_basic(value.strip())
        tenant_id = header_tenant or normalize_tenant_id(None)
        user = bootstrap_identity(username, password, tenant_id)
        if user is not None:
            return user
        raise _unauthorized()

    raise _unauthorized("Authentication required")


async def current_tenant(user: AuthenticatedUser = Depends(require_current_user)) -> str:
    """The tenant every query must be scoped to: always the caller's own."""
    return user.tenant_id


def _require(minimum: str):
    async def dependency(user: AuthenticatedUser = Depends(require_current_user)) -> AuthenticatedUser:
        if not user.has_role(minimum):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"{minimum.capitalize()} role required",
            )
        return user

    dependency.__name__ = f"require_{minimum}"
    return dependency


require_user = _require("user")
require_manager = _require("manager")
require_admin = _require("admin")

DEMO_LOCKED_DETAIL = "Not available in the shared demo workspace"


async def require_workspace_owner(user: AuthenticatedUser = Depends(require_admin)) -> AuthenticatedUser:
    """Admin actions that change what every visitor of the shared demo sees.

    The demo login is public and lands every visitor in the same workspace as
    workspace admin, so it may browse everything and work invoices and records
    (which "Use demo data" restores), but not change the team, company,
    sign-in policy, partner firms or scoring policy, or delete all data.
    """
    if user.is_demo:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=DEMO_LOCKED_DETAIL)
    return user


async def create_session(db: AsyncSession, user: AuthenticatedUser) -> tuple[str, datetime]:
    token = secrets.token_urlsafe(32)
    expires_at = datetime.utcnow() + timedelta(hours=settings.session_ttl_hours)
    db.add(UserSession(
        token_hash=hash_token(token),
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        username=user.username,
        display_name=user.display_name or user.username,
        email=user.email,
        role=user.role,
        expires_at=expires_at,
    ))
    await db.flush()
    return token, expires_at


async def revoke_user_sessions(db: AsyncSession, user_id: str) -> None:
    await db.execute(
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=datetime.utcnow())
    )
