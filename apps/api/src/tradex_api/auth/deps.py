"""FastAPI dependencies: session, CSRF and re-authentication (spec 010, doc 08 §2.3)."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status

from tradex_api.auth.crypto import csrf_token, same
from tradex_api.auth.service import AuthService, SessionInfo
from tradex_api.context import ApiContext, get_ctx

SESSION_COOKIE = "tradex_session"
CSRF_COOKIE = "tradex_csrf"
CSRF_HEADER = "X-CSRF-Token"
REAUTH_HEADER = "X-Reauth-TOTP"
# The one 403 detail that means "ask for a fresh code and retry" (the dashboard matches on it).
REAUTH_REQUIRED = "re-authentication required"

Ctx = Annotated[ApiContext, Depends(get_ctx)]


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def auth_service(ctx: Ctx) -> AuthService:
    if ctx.auth is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "auth is not configured")
    return ctx.auth


def rate_limit(request: Request, ctx: Ctx) -> None:
    if not ctx.limiter.allow(client_ip(request), ctx.clock.now()):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too many requests")


def current_session(request: Request, ctx: Ctx) -> SessionInfo:
    token = request.cookies.get(SESSION_COOKIE)
    info = auth_service(ctx).session(token) if token else None
    if info is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not signed in")
    return info


CurrentSession = Annotated[SessionInfo, Depends(current_session)]


def expected_csrf(ctx: ApiContext, info: SessionInfo) -> str:
    secret = ctx.api.session_secret
    if secret is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "TRADEX_SESSION_SECRET is not set")
    return csrf_token(secret.get_secret_value(), info.token_hash)


def require_csrf(
    request: Request,
    ctx: Ctx,
    info: CurrentSession,
    header: Annotated[str | None, Header(alias=CSRF_HEADER, max_length=128)] = None,
) -> SessionInfo:
    """Double submit: the header must match the cookie, and both the session-bound token."""
    cookie = request.cookies.get(CSRF_COOKIE)
    expected = expected_csrf(ctx, info)
    if not header or not cookie or not same(header, cookie) or not same(header, expected):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "CSRF check failed")
    return info


WriteSession = Annotated[SessionInfo, Depends(require_csrf)]


def reauthenticated(
    ctx: Ctx,
    info: WriteSession,
    code: Annotated[str | None, Header(alias=REAUTH_HEADER, max_length=6)] = None,
) -> bool:
    """True if the request carries a fresh TOTP (consumed) or the session re-authenticated in
    the last 5 minutes. A wrong code is an error, not a silent ``False``."""
    if code:
        if auth_service(ctx).reauthenticate(info, code) is None:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "re-authentication failed")
        return True
    return info.reauthenticated(ctx.clock.now())


Reauth = Annotated[bool, Depends(reauthenticated)]


def require_reauth(fresh: Reauth) -> None:
    if not fresh:
        raise HTTPException(status.HTTP_403_FORBIDDEN, REAUTH_REQUIRED)


__all__ = [
    "CSRF_COOKIE",
    "CSRF_HEADER",
    "REAUTH_HEADER",
    "REAUTH_REQUIRED",
    "SESSION_COOKIE",
    "CurrentSession",
    "Reauth",
    "WriteSession",
    "client_ip",
    "current_session",
    "expected_csrf",
    "rate_limit",
    "require_reauth",
]
