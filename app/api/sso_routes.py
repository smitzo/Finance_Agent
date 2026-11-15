"""OpenID Connect single sign-on endpoints.

The browser goes ``/auth/oidc/start`` -> provider -> ``/auth/oidc/callback``,
which redirects to the app with a one-time, 60-second ticket. The app trades
the ticket for a session with ``POST /auth/oidc/exchange``, so the session
token never appears in a URL, browser history or proxy logs.
"""

from __future__ import annotations

import logging
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.accounts_routes import AuthOut, user_by_email, user_identity, user_out
from app.auth import create_session
from app.config import get_settings
from app.db.session import get_db
from app.models.db_models import AppUser
from app.services import oidc

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth/oidc", tags=["Accounts"])
settings = get_settings()


class OidcConfigOut(BaseModel):
    enabled: bool
    provider_name: str


class TicketIn(BaseModel):
    ticket: str = Field(min_length=10, max_length=200)


def _app_url(fragment: str) -> str:
    return f"{settings.frontend_url.rstrip('/')}/#/{fragment}"


def _fail(code: str) -> RedirectResponse:
    return RedirectResponse(_app_url(f"signin?sso_error={quote(code)}"), status_code=302)


def _require_enabled() -> None:
    if not settings.oidc_enabled:
        raise HTTPException(status_code=404, detail="Single sign-on is not configured")


@router.get("/config", response_model=OidcConfigOut)
async def oidc_config() -> OidcConfigOut:
    return OidcConfigOut(enabled=settings.oidc_enabled, provider_name=settings.oidc_provider_name)


@router.get("/start")
async def oidc_start(db: AsyncSession = Depends(get_db)) -> RedirectResponse:
    _require_enabled()
    try:
        url = await oidc.authorization_url(db)
    except oidc.OidcError as exc:
        logger.warning("SSO start failed: %s", exc)
        return _fail(exc.code)
    await db.commit()
    return RedirectResponse(url, status_code=302)


@router.get("/callback")
async def oidc_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    _require_enabled()
    if error or not code or not state:
        # The provider reported a problem (user cancelled, consent denied).
        logger.info("SSO callback without code: %s", error)
        return _fail("cancelled" if error == "access_denied" else "provider_error")
    try:
        identity = await oidc.complete_sign_in(db, code, state)
    except oidc.OidcError as exc:
        await db.commit()  # the login state stays consumed
        logger.warning("SSO sign-in rejected (%s): %s", exc.code, exc)
        return _fail(exc.code)

    user = await user_by_email(db, identity.email)
    if user is None or user.status != "active":
        await db.commit()
        logger.info("SSO sign-in for an email without an active account")
        return _fail("no_account")
    ticket = await oidc.issue_ticket(db, user.id)
    await db.commit()
    return RedirectResponse(_app_url(f"sso?ticket={quote(ticket)}"), status_code=302)


@router.post("/exchange", response_model=AuthOut)
async def oidc_exchange(payload: TicketIn, db: AsyncSession = Depends(get_db)) -> AuthOut:
    data = await oidc.consume(db, "sso_ticket", payload.ticket)
    user = await db.get(AppUser, data["user_id"]) if data else None
    if user is None or user.status != "active":
        await db.commit()
        raise HTTPException(status_code=401, detail="This sign-in link has expired; sign in again")
    token, expires_at = await create_session(db, user_identity(user))
    await db.commit()
    return AuthOut(token=token, expires_at=expires_at, user=user_out(user))
