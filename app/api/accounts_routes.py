"""Workspace sign-up, sign-in, sessions and team management."""

from __future__ import annotations

import asyncio
import re
import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import (
    AuthenticatedUser,
    bootstrap_identity,
    create_session,
    current_tenant,
    hash_password,
    require_admin,
    require_current_user,
    revoke_user_sessions,
    verify_password,
)
from app.config import get_settings
from app.db.session import get_db
from app.models.db_models import AppUser, Carrier, Company, FreightBill, UserSession
from app.tenancy import normalize_tenant_id

router = APIRouter(tags=["Accounts"])
settings = get_settings()

USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{1,79}$")
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
Role = Literal["viewer", "reviewer", "admin"]
# Spend comparable time on unknown usernames so timing does not reveal accounts.
_DUMMY_HASH = hash_password("timing-equaliser", iterations=600_000)


def _username(value: str) -> str:
    value = value.strip().lower()
    if not USERNAME_PATTERN.fullmatch(value):
        raise ValueError("username must be 2-80 characters: lowercase letters, numbers, '.', '_' or '-'")
    return value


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
    is_demo: bool


class LoginIn(BaseModel):
    tenant_id: str = Field(min_length=1, max_length=64)
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


class SignupIn(BaseModel):
    workspace_id: str = Field(min_length=2, max_length=64)
    company_name: str = Field(min_length=2, max_length=200)
    display_name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=3, max_length=200)
    username: str = Field(min_length=2, max_length=80)
    password: str = Field(min_length=8, max_length=256)

    _check_username = field_validator("username")(classmethod(lambda cls, v: _username(v)))
    _check_email = field_validator("email")(classmethod(lambda cls, v: _email(v)))

    @field_validator("workspace_id")
    @classmethod
    def _workspace(cls, value: str) -> str:
        value = value.strip().lower()
        normalize_tenant_id(value)
        return value


class UserCreateIn(BaseModel):
    username: str = Field(min_length=2, max_length=80)
    display_name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=3, max_length=200)
    role: Role = "reviewer"
    password: str = Field(min_length=8, max_length=256)

    _check_username = field_validator("username")(classmethod(lambda cls, v: _username(v)))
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


def _reserved_tenants() -> set[str]:
    reserved = {t.strip().lower() for t in settings.reserved_tenant_ids.split(",") if t.strip()}
    return reserved | {settings.default_tenant_id.lower(), settings.demo_tenant_id.lower()}


# ── Sign-up, sign-in, session ────────────────────────────────────────────────

@router.post("/auth/signup", response_model=AuthOut, status_code=201)
async def signup(payload: SignupIn, db: AsyncSession = Depends(get_db)) -> AuthOut:
    tenant_id = payload.workspace_id
    if tenant_id in _reserved_tenants():
        raise HTTPException(status_code=409, detail=f"Workspace ID '{tenant_id}' is reserved; choose another")

    # A workspace that already holds users or data belongs to someone.
    for model in (AppUser, Company, Carrier, FreightBill):
        exists = (await db.execute(
            select(func.count()).select_from(model).where(model.tenant_id == tenant_id)
        )).scalar_one()
        if exists:
            raise HTTPException(status_code=409, detail=f"Workspace ID '{tenant_id}' is already taken")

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
        username=payload.username,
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
        raise HTTPException(status_code=409, detail=f"Workspace ID '{tenant_id}' is already taken") from exc

    identity = AuthenticatedUser(
        username=user.username, role=user.role, tenant_id=tenant_id,
        display_name=user.display_name, email=user.email, user_id=user.id,
    )
    token, expires_at = await create_session(db, identity)
    await db.commit()
    return AuthOut(token=token, expires_at=expires_at, user=user_out(user))


@router.post("/auth/login", response_model=AuthOut)
async def login(payload: LoginIn, db: AsyncSession = Depends(get_db)) -> AuthOut:
    try:
        tenant_id = normalize_tenant_id(payload.tenant_id.strip())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    username = payload.username.strip()

    identity = bootstrap_identity(username, payload.password, tenant_id)
    if identity is not None:
        token, expires_at = await create_session(db, identity)
        await db.commit()
        return AuthOut(token=token, expires_at=expires_at, user=identity_out(identity))

    user = (await db.execute(select(AppUser).where(
        AppUser.tenant_id == tenant_id, AppUser.username == username.lower(),
    ))).scalars().first()
    valid = await asyncio.to_thread(verify_password, payload.password, user.password_hash if user else _DUMMY_HASH)
    if user is None or not valid or user.status != "active":
        raise HTTPException(status_code=401, detail="Workspace, username or password is incorrect")

    identity = AuthenticatedUser(
        username=user.username, role=user.role, tenant_id=tenant_id,
        display_name=user.display_name, email=user.email, user_id=user.id,
    )
    token, expires_at = await create_session(db, identity)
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
async def current_session(user: AuthenticatedUser = Depends(require_current_user)) -> SessionOut:
    return SessionOut(
        username=user.username,
        display_name=user.display_name or user.username,
        email=user.email,
        role=user.role,
        tenant_id=user.tenant_id,
        is_demo=user.is_demo,
    )


# ── Team ─────────────────────────────────────────────────────────────────────

@router.get("/users", response_model=list[UserOut])
async def list_users(
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(current_tenant),
) -> list[UserOut]:
    rows = (await db.execute(
        select(AppUser).where(AppUser.tenant_id == tenant_id).order_by(AppUser.created_at.asc())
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
    admin: AuthenticatedUser = Depends(require_admin),
) -> UserOut:
    tenant_id = admin.tenant_id
    taken = (await db.execute(select(AppUser.id).where(
        AppUser.tenant_id == tenant_id, AppUser.username == payload.username,
    ))).first()
    if taken:
        raise HTTPException(status_code=409, detail=f"Username '{payload.username}' is already in use")
    company_id = (await db.execute(
        select(Company.id).where(Company.tenant_id == tenant_id).order_by(Company.created_at.asc())
    )).scalars().first()
    user = AppUser(
        id=f"USR-{uuid.uuid4().hex[:12].upper()}",
        tenant_id=tenant_id,
        company_id=company_id,
        username=payload.username,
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
        raise HTTPException(status_code=409, detail=f"Username '{payload.username}' is already in use") from exc
    await db.refresh(user)
    return user_out(user)


@router.patch("/users/{user_id}", response_model=UserOut)
async def update_user(
    user_id: str,
    payload: UserUpdateIn,
    db: AsyncSession = Depends(get_db),
    admin: AuthenticatedUser = Depends(require_admin),
) -> UserOut:
    user = await _tenant_user(db, admin.tenant_id, user_id)
    changes = payload.model_dump(exclude_unset=True)

    loses_admin = (
        user.role == "admin" and user.status == "active"
        and (changes.get("role", "admin") != "admin" or changes.get("status", "active") != "active")
    )
    if loses_admin and await _active_admins(db, admin.tenant_id) <= 1:
        raise HTTPException(status_code=409, detail="A workspace needs at least one active admin")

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
    admin: AuthenticatedUser = Depends(require_admin),
) -> Response:
    user = await _tenant_user(db, admin.tenant_id, user_id)
    if admin.user_id == user.id:
        raise HTTPException(status_code=409, detail="You cannot remove your own account")
    if user.role == "admin" and user.status == "active" and await _active_admins(db, admin.tenant_id) <= 1:
        raise HTTPException(status_code=409, detail="A workspace needs at least one active admin")
    await db.delete(user)
    await db.commit()
    return Response(status_code=204)
