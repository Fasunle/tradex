"""``/auth``: login (password + TOTP), logout, who am I, re-authenticate (spec 010).

There is no sign-up endpoint: the single user is created with ``pnpm api:create-user``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from tradex_api.auth.deps import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    Ctx,
    CurrentSession,
    WriteSession,
    auth_service,
    client_ip,
    expected_csrf,
    rate_limit,
)
from tradex_api.auth.service import LoginError, LoginFailure, SessionInfo
from tradex_api.settings import REAUTH_WINDOW, SESSION_ABSOLUTE

router = APIRouter(prefix="/auth", tags=["auth"], dependencies=[Depends(rate_limit)])

Code = Annotated[str, Field(pattern=r"^\d{6}$")]


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    code: Code


class ReauthIn(BaseModel):
    code: Code


class MeOut(BaseModel):
    username: str
    session_started_at: datetime
    reauthenticated_until: datetime | None


def _me(info: SessionInfo) -> MeOut:
    until = info.reauth_at + REAUTH_WINDOW if info.reauth_at else None
    return MeOut(
        username=info.username, session_started_at=info.created_at, reauthenticated_until=until
    )


def _set_cookies(response: Response, ctx: Ctx, token: str, csrf: str) -> None:
    secure = ctx.api.secure_cookies(ctx.settings.environment)
    age = int(SESSION_ABSOLUTE.total_seconds())
    response.set_cookie(
        SESSION_COOKIE, token, max_age=age, httponly=True, secure=secure, samesite="strict"
    )
    # Readable by the dashboard's JS, which echoes it in X-CSRF-Token (double submit).
    response.set_cookie(
        CSRF_COOKIE, csrf, max_age=age, httponly=False, secure=secure, samesite="strict"
    )


@router.post("/login", response_model=MeOut)
def login(body: LoginIn, request: Request, response: Response, ctx: Ctx) -> MeOut:
    """Password + 6-digit TOTP. 5 failures in 15 min lock the account for 15 min."""
    service = auth_service(ctx)
    if ctx.api.session_secret is None:  # no CSRF tokens without it: fail closed
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "TRADEX_SESSION_SECRET is not set")
    try:
        token, info = service.login(body.username, body.password, body.code, client_ip(request))
    except LoginError as exc:
        if exc.failure is LoginFailure.LOCKED:
            raise HTTPException(status.HTTP_423_LOCKED, "account locked, try later") from exc
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid credentials") from exc
    _set_cookies(response, ctx, token, expected_csrf(ctx, info))
    return _me(info)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response, ctx: Ctx, info: WriteSession) -> None:
    auth_service(ctx).logout(info)
    response.delete_cookie(SESSION_COOKIE)
    response.delete_cookie(CSRF_COOKIE)


@router.get("/me", response_model=MeOut)
def me(info: CurrentSession) -> MeOut:
    return _me(info)


@router.post("/reauth", response_model=MeOut)
def reauth(body: ReauthIn, ctx: Ctx, info: WriteSession) -> MeOut:
    """Re-authenticate with a fresh code: sensitive commands are allowed for 5 minutes."""
    fresh = auth_service(ctx).reauthenticate(info, body.code)
    if fresh is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "re-authentication failed")
    return _me(fresh)


__all__ = ["router"]
