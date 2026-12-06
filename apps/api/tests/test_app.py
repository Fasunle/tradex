"""Production wiring (``default_context``) and CORS."""

from tradex_api.auth.crypto import new_fernet_key
from tradex_api.auth.service import AuthService
from tradex_api.main import default_context
from tradex_api.settings import ApiSettings
from tradex_api.testing import ORIGIN, Rig
from tradex_core.settings import Environment, Settings


def _settings() -> Settings:
    return Settings(_env_file=None, database_url="sqlite://")


def test_default_context_fails_closed_without_a_totp_key() -> None:
    ctx = default_context(_settings(), ApiSettings(_env_file=None))
    assert ctx.auth is None
    ctx = default_context(_settings(), ApiSettings(_env_file=None, totp_key="not-a-key"))
    assert ctx.auth is None


def test_default_context_with_keys() -> None:
    api = ApiSettings(_env_file=None, totp_key=new_fernet_key(), auth_rate_per_minute=7)
    ctx = default_context(_settings(), api)
    assert isinstance(ctx.auth, AuthService)
    assert ctx.limiter.per_minute == 7


def test_secure_cookie_setting() -> None:
    api = ApiSettings(_env_file=None)
    assert api.secure_cookies(Environment.PROD)
    assert not api.secure_cookies(Environment.DEV)
    assert ApiSettings(_env_file=None, cookie_secure=True).secure_cookies(Environment.DEV)


def test_cors_allows_only_the_dashboard_origin(rig: Rig) -> None:
    def preflight(origin: str) -> str | None:
        r = rig.client.options(
            "/bots",
            headers={"Origin": origin, "Access-Control-Request-Method": "POST"},
        )
        return r.headers.get("access-control-allow-origin")

    assert preflight(ORIGIN) == ORIGIN
    assert preflight("https://evil.example") is None
