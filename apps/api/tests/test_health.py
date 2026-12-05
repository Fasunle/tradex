import anyio
from fastapi.testclient import TestClient

from tradex_api.health import ReadinessChecks
from tradex_api.main import SECURITY_HEADERS, create_app, default_checks
from tradex_core.settings import Environment, Settings


def _ok() -> "object":
    async def check() -> bool:
        return True

    return check


def _fail() -> "object":
    async def check() -> bool:
        return False

    return check


def _client(checks: dict[str, object], env: Environment = Environment.TEST) -> TestClient:
    settings = Settings(_env_file=None, environment=env)
    return TestClient(create_app(settings, ReadinessChecks(checks=checks)))  # type: ignore[arg-type]


def test_health_is_ok_and_has_security_headers() -> None:
    r = _client({}).get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
    for k, v in SECURITY_HEADERS.items():
        assert r.headers[k] == v


def test_ready_ok_when_all_checks_pass() -> None:
    r = _client({"database": _ok(), "redis": _ok()}).get("/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "checks": {"database": True, "redis": True}}


def test_ready_503_when_a_check_fails() -> None:
    r = _client({"database": _ok(), "redis": _fail()}).get("/ready")
    assert r.status_code == 503
    assert r.json()["status"] == "degraded"
    assert r.json()["checks"]["redis"] is False


def test_docs_disabled_in_prod() -> None:
    assert _client({}, Environment.PROD).get("/docs").status_code == 404
    assert _client({}, Environment.DEV).get("/docs").status_code == 200


def test_default_checks_report_false_when_services_unreachable() -> None:
    settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://x:y@127.0.0.1:1/none?connect_timeout=1",
        redis_url="redis://127.0.0.1:1/0",
    )
    checks = default_checks(settings)
    assert set(checks.checks) == {"database", "redis"}
    assert anyio.run(checks.checks["database"]) is False
    assert anyio.run(checks.checks["redis"]) is False
