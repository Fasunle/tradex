"""API-only settings (spec 010). Secrets come from the environment only, never from code.

- ``TRADEX_API_ORIGIN``: the dashboard origin (CORS and the WebSocket origin check).
- ``TRADEX_SESSION_SECRET``: signs CSRF tokens (bound to the session).
- ``TRADEX_TOTP_KEY``: Fernet key that encrypts the TOTP secret at rest.
- ``TRADEX_COOKIE_SECURE``: ``Secure`` cookies; defaults to true outside dev/test.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Final

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from tradex_core.settings import Environment

SESSION_IDLE: Final = timedelta(minutes=30)
SESSION_ABSOLUTE: Final = timedelta(hours=12)
REAUTH_WINDOW: Final = timedelta(minutes=5)
LOCKOUT_FAILURES: Final = 5
LOCKOUT_WINDOW: Final = timedelta(minutes=15)
LOCKOUT_DURATION: Final = timedelta(minutes=15)


class ApiSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TRADEX_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    api_origin: str = "http://localhost:3000"
    session_secret: SecretStr | None = None
    totp_key: SecretStr | None = None
    cookie_secure: bool | None = None
    # Per-IP requests to /auth/* per minute (brute force is also capped per account).
    auth_rate_per_minute: int = 20
    # Benchmark for the overview chart and the feasibility proxy (daily bars from pnpm backfill).
    benchmark: str = "SPY"
    # Proxies whose X-Forwarded-For is trusted (comma-separated IPs): the Next.js server in dev,
    # Caddy in prod. A forwarded header from anyone else is ignored (spec 011 D1).
    trusted_proxies: str = "127.0.0.1"

    def secure_cookies(self, environment: Environment) -> bool:
        if self.cookie_secure is not None:
            return self.cookie_secure
        return environment is Environment.PROD


__all__ = [
    "LOCKOUT_DURATION",
    "LOCKOUT_FAILURES",
    "LOCKOUT_WINDOW",
    "REAUTH_WINDOW",
    "SESSION_ABSOLUTE",
    "SESSION_IDLE",
    "ApiSettings",
]
