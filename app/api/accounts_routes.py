"""Workspace sign-up, sign-in, sessions and team management."""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import (
    AuthenticatedUser,
    bootstrap_sign_in,
    create_session,
    current_tenant,
    hash_password,
    require_current_user,
    require_workspace_owner,
    revoke_user_sessions,
    verify_password,
)
from app.config import get_settings
from app.db.session import get_db
from app.models.db_models import AppUser, Carrier, Company, FreightBill, UserSession
from app.services.throttle import SlidingWindowLimiter, client_keys, too_many_requests
from app.tenancy import normalize_tenant_id

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Accounts"])
settings = get_settings()

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
Role = Literal["viewer", "user", "manager", "admin"]
# Spend comparable time on unknown emails so timing does not reveal accounts.
_DUMMY_HASH = hash_password("timing-equaliser", iterations=600_000)
_SIGN_IN_FAILED = "Email or password is incorrect"


def _email(value: str) -> str:
    value = value.strip()
    if not EMAIL_PATTERN.fullmatch(value):
        raise ValueError("enter a valid email address")
    return value


class UserOut(BaseModel):
    id: str
    username: str
    display_name: str
    email: str | None
    role: str
    status: str
    tenant_id: str
    created_at: datetime | None


class AuthOut(BaseModel):
    token: str
    expires_at: datetime
    user: UserOut


class SessionOut(BaseModel):
    username: str
    display_name: str
    email: str | None
    role: str
    tenant_id: str
    company_name: str | None = None
    is_demo: bool


class LoginIn(BaseModel):
    # An email, or the demo identity's name ("demo") where bootstrap identities are enabled.
    email: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=256)


class SignupIn(BaseModel):
    company_name: str = Field(min_length=2, max_length=200)
    display_name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=8, max_length=256)
    # Optional; derived from the company name when omitted.
    workspace_id: str | None = Field(default=None, min_length=2, max_length=64)

    _check_email = field_validator("email")(classmethod(lambda cls, v: _email(v)))

    @field_validator("workspace_id")
    @classmethod
    def _workspace(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().lower()
        normalize_tenant_id(value)
        return value


class UserCreateIn(BaseModel):
    display_name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=3, max_length=200)
    role: Role = "user"
    password: str = Field(min_length=8, max_length=256)

    _check_email = field_validator("email")(classmethod(lambda cls, v: _email(v)))


class UserUpdateIn(BaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=120)
    email: str | None = Field(default=None, min_length=3, max_length=200)
    role: Role | None = None
    status: Literal["active", "inactive"] | None = None
    password: str | None = Field(default=None, min_length=8, max_length=256)

    @field_validator("email")
    @classmethod
    def _check_email(cls, value: str | None) -> str | None:
        return _email(value) if value is not None else None


def user_out(user: AppUser) -> UserOut:
    return UserOut(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        email=user.email,
        role=user.role,
        status=user.status,
        tenant_id=user.tenant_id,
        created_at=user.created_at,
    )


def identity_out(identity: AuthenticatedUser) -> UserOut:
    return UserOut(
        id=identity.user_id or f"bootstrap:{identity.username}",
        username=identity.username,
        display_name=identity.display_name or identity.username,
        email=identity.email,
        role=identity.role,
        status="active",
        tenant_id=identity.tenant_id,
        created_at=None,
    )


def user_identity(user: AppUser) -> AuthenticatedUser:
    return AuthenticatedUser(
        username=user.username, role=user.role, tenant_id=user.tenant_id,
        display_name=user.display_name, email=user.email, user_id=user.id,
    )


def _reserved_tenants() -> set[str]:
    reserved = {t.strip().lower() for t in settings.reserved_tenant_ids.split(",") if t.strip()}
    return reserved | {settings.default_tenant_id.lower(), settings.demo_tenant_id.lower()}


def _username_for(email: str) -> str:
    """The account's audit name: its email, lowercased."""
    return email.strip().lower()[:80]


async def user_by_email(db: AsyncSession, email: str) -> AppUser | None:
    return (await db.execute(
        select(AppUser).where(func.lower(AppUser.email) == email.strip().lower())
    )).scalars().first()


async def _email_taken(db: AsyncSession, email: str, except_user_id: str | None = None) -> bool:
    user = await user_by_email(db, email)
    return user is not None and user.id != except_user_id


async def _workspace_in_use(db: AsyncSession, tenant_id: str) -> bool:
    for model in (AppUser, Company, Carrier, FreightBill):
        if (await db.execute(
            select(func.count()).select_from(model).where(model.tenant_id == tenant_id)
        )).scalar_one():
            return True
    return False


def _slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    for suffix in ("-pvt-ltd", "-private-limited", "-ltd", "-limited", "-llp", "-inc"):
        if slug.endswith(suffix) and len(slug) > len(suffix) + 1:
            slug = slug[: -len(suffix)]
    return (slug or "workspace")[:40].strip("-")


async def _new_workspace_id(db: AsyncSession, company_name: str) -> str:
    base = _slug(company_name)
    candidate = base
    for _ in range(20):
        if candidate not in _reserved_tenants() and not await _workspace_in_use(db, candidate):
            return candidate
        candidate = f"{base}-{uuid.uuid4().hex[:4]}"
    return f"ws-{uuid.uuid4().hex[:12]}"


async def company_name(db: AsyncSession, tenant_id: str) -> str | None:
    return (await db.execute(
        select(Company.display_name).where(Company.tenant_id == tenant_id).order_by(Company.created_at.asc())
    )).scalars().first()


async def sso_required(db: AsyncSession, tenant_id: str) -> bool:
    if not settings.oidc_enabled:
        return False  # never lock a workspace out when SSO is not configured
    return bool((await db.execute(
        select(func.bool_or(Company.sso_required)).where(Company.tenant_id == tenant_id)
    )).scalar())


async def ensure_demo_workspace(db: AsyncSession, tenant_id: str) -> None:
    """Fresh demo data at sign-in when the shared demo is empty, broken or old.

    Visitors share the demo workspace, so it is reset on a schedule: whatever
    one visitor added or deleted lasts at most ``demo_reset_hours``.
    """
    from app.services.demo_data_service import demo_workspace_is_stale, reset_demo_workspace

    if await _workspace_in_use(db, tenant_id) and not await demo_workspace_is_stale(
        db, tenant_id, settings.demo_reset_hours
    ):
        return
    result = await reset_demo_workspace(db, tenant_id)
    if result is not None:
        await process_demo_data(db, tenant_id, result, "demo-sign-in")


async def process_demo_data(db: AsyncSession, tenant_id: str, result: dict, correlation_id: str) -> None:
    """Project freshly loaded demo data into the graph and queue its bills for audit."""
    from app.worker.tasks import enqueue_bill

    try:
        from app.services.graph_service import get_graph_service

        await get_graph_service().build(db, tenant_id)
    except Exception as exc:  # projection is supplemental
        logger.warning("Graph build after demo load failed: %s", exc)
    for bill in result["bill_payloads"]:
        try:
            enqueue_bill(bill["id"], tenant_id, correlation_id)
        except Exception as exc:  # re-audit from the app recovers a lost message
            logger.warning("Could not queue demo bill %s: %s", bill["id"], exc)
            break


# ── Sign-up, sign-in, session ────────────────────────────────────────────────

login_client_limiter = SlidingWindowLimiter(settings.login_attempts_per_client, settings.login_client_window_seconds)
login_failure_limiter = SlidingWindowLimiter(settings.login_failures_per_account, settings.login_failure_window_seconds)
signup_client_limiter = SlidingWindowLimiter(settings.signups_per_client, settings.signup_window_seconds)
login_network_limiter = SlidingWindowLimiter(settings.login_attempts_per_network, settings.login_client_window_seconds)
signup_network_limiter = SlidingWindowLimiter(settings.signups_per_network, settings.signup_window_seconds)
login_account_limiter = SlidingWindowLimiter(
    settings.login_failures_per_account_all_clients, settings.login_failure_window_seconds
)


@router.post("/auth/signup", response_model=AuthOut, status_code=201)
async def signup(payload: SignupIn, request: Request, db: AsyncSession = Depends(get_db)) -> AuthOut:
    client, network = client_keys(request)
    if wait := signup_client_limiter.retry_after(client) or signup_network_limiter.retry_after(network):
        raise too_many_requests(wait)
    signup_client_limiter.hit(client)
    signup_network_limiter.hit(network)
    if await _email_taken(db, payload.email):
        raise HTTPException(status_code=409, detail="An account with this email already exists; sign in instead")
    if payload.workspace_id:
        tenant_id = payload.workspace_id
        if tenant_id in _reserved_tenants():
            raise HTTPException(status_code=409, detail=f"Workspace ID '{tenant_id}' is reserved; choose another")
        if await _workspace_in_use(db, tenant_id):
            raise HTTPException(status_code=409, detail=f"Workspace ID '{tenant_id}' is already taken")
    else:
        tenant_id = await _new_workspace_id(db, payload.company_name)

    password_hash = await asyncio.to_thread(hash_password, payload.password)
    company = Company(
        id=f"COM-{uuid.uuid4().hex[:10].upper()}",
        tenant_id=tenant_id,
        legal_name=payload.company_name,
        display_name=payload.company_name,
        billing_email=payload.email,
        status="active",
    )
    user = AppUser(
        id=f"USR-{uuid.uuid4().hex[:12].upper()}",
        tenant_id=tenant_id,
        company_id=company.id,
        username=_username_for(payload.email),
        display_name=payload.display_name,
        email=payload.email,
        password_hash=password_hash,
        role="admin",
        status="active",
    )
    db.add(company)
    await db.flush()
    db.add(user)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="An account with this email already exists; sign in instead") from exc

    token, expires_at = await create_session(db, user_identity(user))
    await db.commit()
    return AuthOut(token=token, expires_at=expires_at, user=user_out(user))


@router.post("/auth/login", response_model=AuthOut)
async def login(payload: LoginIn, request: Request, db: AsyncSession = Depends(get_db)) -> AuthOut:
    identifier = payload.email.strip()
    client, network = client_keys(request)
    account = identifier.lower()
    # Failures lock an account for the failing client only, so a stranger
    # cannot lock the owner out; a looser cap covers all clients together.
    account_client = f"{account}|{client}"
    # The demo credentials are public: failures must not lock visitors out.
    counts_failures = account != settings.demo_username.lower()
    wait = login_client_limiter.retry_after(client) or login_network_limiter.retry_after(network)
    if not wait and counts_failures:
        wait = login_failure_limiter.retry_after(account_client) or login_account_limiter.retry_after(account)
    if wait:
        raise too_many_requests(wait)
    login_client_limiter.hit(client)
    login_network_limiter.hit(network)

    identity = bootstrap_sign_in(identifier, payload.password)
    if identity is not None:
        await ensure_demo_workspace(db, identity.tenant_id)
        token, expires_at = await create_session(db, identity)
        await db.commit()
        return AuthOut(token=token, expires_at=expires_at, user=identity_out(identity))

    user = await user_by_email(db, identifier) if "@" in identifier else None
    valid = await asyncio.to_thread(verify_password, payload.password, user.password_hash if user else _DUMMY_HASH)
    if user is None or not valid or user.status != "active":
        if counts_failures:
            login_failure_limiter.hit(account_client)
            login_account_limiter.hit(account)
        raise HTTPException(status_code=401, detail=_SIGN_IN_FAILED)
    login_failure_limiter.reset(account_client)
    # Workspace admins keep password sign-in as the fallback if the provider
    # or their provider email ever breaks; everyone else must use SSO.
    if user.role != "admin" and await sso_required(db, user.tenant_id):
        raise HTTPException(
            status_code=403,
            detail=f"Your workspace signs in with {settings.oidc_provider_name}; use the single sign-on button",
        )

    token, expires_at = await create_session(db, user_identity(user))
    await db.commit()
    return AuthOut(token=token, expires_at=expires_at, user=user_out(user))


@router.post("/auth/logout", status_code=204)
async def logout(
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_current_user),
) -> Response:
    if user.session_hash:
        await db.execute(
            update(UserSession).where(UserSession.token_hash == user.session_hash)
            .values(revoked_at=datetime.utcnow())
        )
        await db.commit()
    return Response(status_code=204)


@router.get("/session", response_model=SessionOut, tags=["Authentication"])
async def current_session(
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_current_user),
) -> SessionOut:
    return SessionOut(
        username=user.username,
        display_name=user.display_name or user.username,
        email=user.email,
        role=user.role,
        tenant_id=user.tenant_id,
        company_name=await company_name(db, user.tenant_id),
        is_demo=user.is_demo,
    )


# ── Team ─────────────────────────────────────────────────────────────────────

@router.get("/users", response_model=list[UserOut])
async def list_users(
    limit: int = Query(200, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(current_tenant),
) -> list[UserOut]:
    rows = (await db.execute(
        select(AppUser).where(AppUser.tenant_id == tenant_id)
        .order_by(AppUser.created_at.asc(), AppUser.id.asc()).limit(limit).offset(offset)
    )).scalars().all()
    return [user_out(u) for u in rows]


async def _tenant_user(db: AsyncSession, tenant_id: str, user_id: str) -> AppUser:
    user = (await db.execute(select(AppUser).where(
        AppUser.tenant_id == tenant_id, AppUser.id == user_id,
    ))).scalars().first()
    if user is None:
        raise HTTPException(status_code=404, detail=f"User {user_id} not found")
    return user


async def _active_admins(db: AsyncSession, tenant_id: str) -> int:
    return (await db.execute(select(func.count()).select_from(AppUser).where(
        AppUser.tenant_id == tenant_id, AppUser.role == "admin", AppUser.status == "active",
    ))).scalar_one()


@router.post("/users", response_model=UserOut, status_code=201)
async def create_user(
    payload: UserCreateIn,
    db: AsyncSession = Depends(get_db),
    admin: AuthenticatedUser = Depends(require_workspace_owner),
) -> UserOut:
    tenant_id = admin.tenant_id
    if await _email_taken(db, payload.email):
        raise HTTPException(status_code=409, detail=f"An account with {payload.email} already exists")
    company_id = (await db.execute(
        select(Company.id).where(Company.tenant_id == tenant_id).order_by(Company.created_at.asc())
    )).scalars().first()
    user = AppUser(
        id=f"USR-{uuid.uuid4().hex[:12].upper()}",
        tenant_id=tenant_id,
        company_id=company_id,
        username=_username_for(payload.email),
        display_name=payload.display_name,
        email=payload.email,
        password_hash=await asyncio.to_thread(hash_password, payload.password),
        role=payload.role,
        status="active",
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail=f"An account with {payload.email} already exists") from exc
    await db.refresh(user)
    return user_out(user)


@router.patch("/users/{user_id}", response_model=UserOut)
async def update_user(
    user_id: str,
    payload: UserUpdateIn,
    db: AsyncSession = Depends(get_db),
    admin: AuthenticatedUser = Depends(require_workspace_owner),
) -> UserOut:
    user = await _tenant_user(db, admin.tenant_id, user_id)
    changes = payload.model_dump(exclude_unset=True)

    loses_admin = (
        user.role == "admin" and user.status == "active"
        and (changes.get("role", "admin") != "admin" or changes.get("status", "active") != "active")
    )
    if loses_admin and await _active_admins(db, admin.tenant_id) <= 1:
        raise HTTPException(status_code=409, detail="A workspace needs at least one active admin")

    if changes.get("email") and await _email_taken(db, changes["email"], except_user_id=user.id):
        raise HTTPException(status_code=409, detail=f"An account with {changes['email']} already exists")

    password = changes.pop("password", None)
    for field, value in changes.items():
        if value is not None:
            setattr(user, field, value)
    if password:
        user.password_hash = await asyncio.to_thread(hash_password, password)
    if password or changes.get("status") == "inactive":
        await revoke_user_sessions(db, user.id)
    await db.commit()
    await db.refresh(user)
    return user_out(user)


@router.delete("/users/{user_id}", status_code=204)
async def delete_user(
    user_id: str,
    db: AsyncSession = Depends(get_db),
    admin: AuthenticatedUser = Depends(require_workspace_owner),
) -> Response:
    user = await _tenant_user(db, admin.tenant_id, user_id)
    if admin.user_id == user.id:
        raise HTTPException(status_code=409, detail="You cannot remove your own account")
    if user.role == "admin" and user.status == "active" and await _active_admins(db, admin.tenant_id) <= 1:
        raise HTTPException(status_code=409, detail="A workspace needs at least one active admin")
    await db.delete(user)
    await db.commit()
    return Response(status_code=204)
