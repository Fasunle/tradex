"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import anyio
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from tradex_api.auth.crypto import SecretBox, SecretKeyError
from tradex_api.auth.deps import CSRF_HEADER, REAUTH_HEADER
from tradex_api.auth.service import AuthService
from tradex_api.commands import IDEMPOTENCY_HEADER
from tradex_api.context import ApiContext, RateLimiter
from tradex_api.events import RedisEventSource
from tradex_api.health import Check, ReadinessChecks
from tradex_api.health import router as health_router
from tradex_api.market import PublicCryptoData
from tradex_api.routers import (
    analytics,
    audit,
    auth,
    backtests,
    bots,
    capital,
    commands,
    controls,
    goals,
    journal,
    market,
    portfolio,
    proposals,
    research,
    ws,
)
from tradex_api.settings import ApiSettings
from tradex_core.clock import SystemClock
from tradex_core.logging import configure_logging
from tradex_core.settings import Environment, Settings, get_settings
from tradex_db.audit_store import SqlAuditLog
from tradex_db.commands import SqlCommandStore
from tradex_db.session import make_engine, ping
from tradex_db.snapshot_store import SqlSnapshotStore

ROUTERS = (
    auth,
    portfolio,
    analytics,
    backtests,
    bots,
    proposals,
    journal,
    research,
    capital,
    controls,
    audit,
    goals,
    market,
    commands,
)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Strict-Transport-Security": "max-age=63072000; includeSubDomains",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Cache-Control": "no-store",
}


def default_checks(settings: Settings) -> ReadinessChecks:
    engine = make_engine(settings)

    async def db() -> bool:
        return await anyio.to_thread.run_sync(ping, engine)

    async def redis() -> bool:
        client: Redis = Redis.from_url(settings.redis_url.get_secret_value(), socket_timeout=2)
        try:
            return bool(await client.ping())
        except Exception:
            return False
        finally:
            await client.aclose()

    checks: dict[str, Check] = {"database": db, "redis": redis}
    return ReadinessChecks(checks=checks)


def default_context(settings: Settings, api: ApiSettings | None = None) -> ApiContext:
    """The production wiring: Postgres, Redis, the system clock."""
    api = api or ApiSettings()
    db = make_engine(settings)
    clock = SystemClock()
    audit_log = SqlAuditLog(db)
    key = api.totp_key.get_secret_value() if api.totp_key else None
    try:
        service: AuthService | None = AuthService(db, clock, SecretBox(key), audit_log)
    except SecretKeyError:
        service = None  # fail closed: no logins until TRADEX_TOTP_KEY is set
    return ApiContext(
        settings=settings,
        api=api,
        db=db,
        clock=clock,
        auth=service,
        audit=audit_log,
        commands=SqlCommandStore(db),
        snapshots=SqlSnapshotStore(db),
        events=RedisEventSource(settings.redis_url.get_secret_value()),
        limiter=RateLimiter(api.auth_rate_per_minute),
        market=PublicCryptoData(clock),
    )


def create_app(
    settings: Settings | None = None,
    checks: ReadinessChecks | None = None,
    context: ApiContext | None = None,
    ws_config: ws.WsConfig | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    ctx = context or default_context(settings)
    app = FastAPI(
        title="Tradex API",
        version="0.1.0",
        docs_url=None if settings.environment is Environment.PROD else "/docs",
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.readiness = checks or default_checks(settings)
    app.state.ctx = ctx
    app.state.ws = ws_config or ws.WsConfig()
    # Only the dashboard origin, with credentials (the session cookie).
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[ctx.api.api_origin],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH"],
        allow_headers=["Content-Type", CSRF_HEADER, REAUTH_HEADER, IDEMPOTENCY_HEADER],
    )
    # Added last, so it runs first: behind the Next.js rewrite (dev) or Caddy (prod) every request
    # comes from the proxy, so the per-IP rate limit needs the forwarded client address. Only the
    # configured proxies are believed; anyone else's X-Forwarded-For is ignored.
    trusted = [ip.strip() for ip in ctx.api.trusted_proxies.split(",") if ip.strip()]
    app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=trusted)

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        if request.url.path not in {"/docs", "/openapi.json"}:
            response.headers.update(SECURITY_HEADERS)
        return response

    app.include_router(health_router)
    for module in ROUTERS:
        app.include_router(module.router)
    app.include_router(ws.router)
    return app
