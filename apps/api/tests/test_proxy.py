"""The per-IP rate limit sees the real client behind a trusted proxy (spec 011 D1)."""

from tradex_api.auth.crypto import new_fernet_key
from tradex_api.settings import ApiSettings
from tradex_api.testing import ORIGIN, Rig, build_rig


def rig_trusting(proxies: str) -> Rig:
    api = ApiSettings(
        _env_file=None,
        api_origin=ORIGIN,
        session_secret="s" * 32,
        totp_key=new_fernet_key(),
        trusted_proxies=proxies,
    )
    return build_rig(api=api, rate=2)


def attempts(rig: Rig, ip: str) -> list[int]:
    body = {"username": "me", "password": "wrong password!", "code": "000000"}
    post = rig.client.post
    return [
        post("/auth/login", json=body, headers={"X-Forwarded-For": ip}).status_code for _ in "abc"
    ]


def test_a_trusted_proxy_forwards_the_client_ip() -> None:
    rig = rig_trusting("testclient")  # TestClient's peer address
    with rig.client:
        assert attempts(rig, "203.0.113.1")[-1] == 429
        assert attempts(rig, "203.0.113.2")[0] == 401  # a different client has its own budget


def test_a_forwarded_header_from_anyone_else_is_ignored() -> None:
    rig = rig_trusting("127.0.0.1")
    with rig.client:
        assert attempts(rig, "203.0.113.1")[-1] == 429
        assert attempts(rig, "203.0.113.2")[0] == 429  # spoofing a new IP doesn't reset it
