"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import anyio
from fastapi import FastAPI, Request, Response
from redis.asyncio import Redis

from tradex_api.health import Check, ReadinessChecks
from tradex_api.health import router as health_router
from tradex_core.logging import configure_logging
from tradex_core.settings import Environment, Settings, get_settings
from tradex_db.session import make_engine, ping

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


def create_app(settings: Settings | None = None, checks: ReadinessChecks | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(
        title="Tradex API",
        version="0.1.0",
        docs_url=None if settings.environment is Environment.PROD else "/docs",
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.readiness = checks or default_checks(settings)

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        if request.url.path not in {"/docs", "/openapi.json"}:
            response.headers.update(SECURITY_HEADERS)
        return response

    app.include_router(health_router)
    return app
