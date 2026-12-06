"""Login, lockout, sessions, CSRF and re-authentication (spec 010, doc 08 §2.3)."""

from datetime import timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tradex_api.auth.crypto import token_hash
from tradex_api.auth.service import AuthService, LoginError, LoginFailure
from tradex_api.settings import ApiSettings
from tradex_api.testing import ORIGIN, PASSWORD, USER, Rig, build_rig
from tradex_core.settings import Environment


def _login(rig: Rig, password: str = PASSWORD, code: str | None = None) -> int:
    body = {"username": USER, "password": password, "code": code or rig.next_code()}
    return rig.client.post("/auth/login", json=body).status_code


def test_login_sets_strict_http_only_cookies_and_me_works(rig: Rig) -> None:
    r = rig.client.post(
        "/auth/login", json={"username": USER, "password": PASSWORD, "code": rig.next_code()}
    )
    assert r.status_code == 200
    assert r.json()["username"] == USER
    cookies = r.headers.get_list("set-cookie")
    session = next(c for c in cookies if c.startswith("tradex_session="))
    csrf = next(c for c in cookies if c.startswith("tradex_csrf="))
    assert "HttpOnly" in session
    assert "samesite=strict" in session.lower()
    assert "HttpOnly" not in csrf  # the dashboard reads it to echo the header
    assert "Secure" not in session  # test environment, plain http
    me = rig.client.get("/auth/me")
    assert me.status_code == 200
    assert me.json()["reauthenticated_until"] is not None
    actions = [e.action for e in rig.ctx.audit.page()]
    assert "login" in actions


def test_cookies_are_secure_in_prod() -> None:
    r = build_rig(environment=Environment.PROD)
    with r.client:
        resp = r.client.post(
            "/auth/login", json={"username": USER, "password": PASSWORD, "code": r.next_code()}
        )
    assert all("Secure" in c for c in resp.headers.get_list("set-cookie"))


def test_only_the_token_hash_is_stored(signed_in: Rig) -> None:
    token = signed_in.client.cookies.get("tradex_session")
    assert token is not None
    assert signed_in.ctx.auth is not None
    info = signed_in.ctx.auth.session(token)
    assert info is not None
    assert info.token_hash == token_hash(token)


@pytest.mark.parametrize(
    ("username", "password"), [(USER, "wrong password"), ("someone", PASSWORD)]
)
def test_bad_credentials_are_401_and_audited(rig: Rig, username: str, password: str) -> None:
    body = {"username": username, "password": password, "code": rig.next_code()}
    assert rig.client.post("/auth/login", json=body).status_code == 401
    assert rig.client.get("/auth/me").status_code == 401
    assert rig.ctx.audit.page()[0].action == "login_failed"


def test_wrong_totp_code_is_401(rig: Rig) -> None:
    rig.next_code()
    assert _login(rig, code=rig.wrong_code()) == 401


def test_a_totp_code_cannot_be_reused(rig: Rig) -> None:
    code = rig.next_code()
    assert _login(rig, code=code) == 200
    rig.client.cookies.clear()
    assert _login(rig, code=code) == 401


def test_five_failures_lock_the_account_for_15_minutes(rig: Rig) -> None:
    for _ in range(4):
        assert _login(rig, password="nope nope nope") == 401
    assert _login(rig, password="nope nope nope") == 423
    assert _login(rig) == 423  # even the right password while locked
    rig.clock.advance(timedelta(minutes=15))
    assert _login(rig) == 200
    actions = [e.action for e in rig.ctx.audit.page(limit=100)]
    assert "account_locked" in actions
    assert "login_locked" in actions


def test_failures_outside_the_window_do_not_add_up(rig: Rig) -> None:
    for _ in range(4):
        assert _login(rig, password="nope nope nope") == 401
    rig.clock.advance(timedelta(minutes=16))
    assert _login(rig, password="nope nope nope") == 401  # a new window: 1 failure
    assert _login(rig) == 200


def test_lockout_survives_a_restart(rig: Rig) -> None:
    for _ in range(5):
        _login(rig, password="nope nope nope")
    assert rig.ctx.auth is not None
    box = rig.ctx.auth._box
    restarted = AuthService(rig.db, rig.clock, box, rig.ctx.audit)  # new process, same DB
    with pytest.raises(LoginError) as exc:
        restarted.login(USER, PASSWORD, rig.next_code(), "1.2.3.4")
    assert exc.value.failure is LoginFailure.LOCKED


def test_sessions_expire_when_idle_and_absolutely(rig: Rig) -> None:
    rig.login()
    rig.clock.advance(timedelta(minutes=29))
    assert rig.client.get("/auth/me").status_code == 200  # touched: idle timer resets
    rig.clock.advance(timedelta(minutes=31))
    assert rig.client.get("/auth/me").status_code == 401
    rig.login()
    for _ in range(25):  # active all along, but 12 h is the absolute limit
        rig.clock.advance(timedelta(minutes=29))
        rig.client.get("/auth/me")
    assert rig.client.get("/auth/me").status_code == 401


def test_logout_needs_csrf_and_ends_the_session(signed_in: Rig) -> None:
    assert signed_in.client.post("/auth/logout").status_code == 403
    assert signed_in.client.post("/auth/logout", headers={"X-CSRF-Token": "x"}).status_code == 403
    token = signed_in.client.cookies.get("tradex_session")
    r = signed_in.client.post("/auth/logout", headers=signed_in.csrf())
    assert r.status_code == 204
    signed_in.client.cookies.set("tradex_session", token or "")
    assert signed_in.client.get("/auth/me").status_code == 401


def test_csrf_token_must_match_the_session(signed_in: Rig) -> None:
    forged = "f" * 64
    signed_in.client.cookies.set("tradex_csrf", forged)
    r = signed_in.client.post("/auth/logout", headers={"X-CSRF-Token": forged})
    assert r.status_code == 403  # cookie == header, but not minted for this session


def test_reauth_endpoint_and_failures_count_toward_lockout(signed_in: Rig) -> None:
    signed_in.stale_reauth()
    assert signed_in.client.get("/auth/me").json()["reauthenticated_until"] is not None
    wrong = {"code": signed_in.wrong_code()}
    r = signed_in.client.post("/auth/reauth", json=wrong, headers=signed_in.csrf())
    assert r.status_code == 403
    r = signed_in.client.post(
        "/auth/reauth", json={"code": signed_in.next_code()}, headers=signed_in.csrf()
    )
    assert r.status_code == 200
    for _ in range(5):
        wrong = {"code": signed_in.wrong_code()}
        signed_in.client.post("/auth/reauth", json=wrong, headers=signed_in.csrf())
    r = signed_in.client.post(
        "/auth/reauth", json={"code": signed_in.next_code()}, headers=signed_in.csrf()
    )
    assert r.status_code == 403  # locked by failed re-auths
    assert "account_locked" in [e.action for e in signed_in.ctx.audit.page(limit=100)]


def test_reauth_needs_a_known_session(signed_in: Rig) -> None:
    auth = signed_in.ctx.auth
    assert auth is not None
    info = auth.session(signed_in.client.cookies.get("tradex_session") or "")
    assert info is not None
    auth.logout(info)
    assert auth.reauthenticate(info, signed_in.next_code()) is None


def test_auth_endpoints_are_rate_limited_per_ip() -> None:
    r = build_rig(rate=3)
    with r.client:
        codes = [
            r.client.post("/auth/login", json={"username": "x", "password": "y", "code": "123456"})
            for _ in range(4)
        ]
        assert [c.status_code for c in codes] == [401, 401, 401, 429]
        r.clock.advance(timedelta(minutes=1))
        assert _login(r) == 200


def test_auth_fails_closed_without_keys() -> None:
    no_totp = build_rig(with_auth=False)
    with no_totp.client:
        body = {"username": USER, "password": PASSWORD, "code": "123456"}
        assert no_totp.client.post("/auth/login", json=body).status_code == 503
        assert no_totp.client.get("/portfolio").status_code == 401  # no cookie at all
        no_totp.client.cookies.set("tradex_session", "anything")
        assert no_totp.client.get("/portfolio").status_code == 503  # can't check it: closed
    no_secret = build_rig(
        api=ApiSettings(_env_file=None, api_origin=ORIGIN, totp_key=None, session_secret=None)
    )
    assert no_secret.ctx.auth is None


def test_login_without_session_secret_is_503() -> None:
    from tradex_api.auth.crypto import new_fernet_key  # noqa: PLC0415

    r = build_rig(api=ApiSettings(_env_file=None, api_origin=ORIGIN, totp_key=new_fernet_key()))
    with r.client:
        body = {"username": USER, "password": PASSWORD, "code": r.next_code()}
        assert r.client.post("/auth/login", json=body).status_code == 503


def test_create_user_validates_and_replaces(rig: Rig) -> None:
    auth = rig.ctx.auth
    assert auth is not None
    with pytest.raises(ValueError, match="username"):
        auth.create_user("  ", PASSWORD)
    with pytest.raises(ValueError, match="at least"):
        auth.create_user("me", "short")
    rig.login()
    auth.create_user("me", "another long password")  # replacing signs everyone out
    assert rig.client.get("/auth/me").status_code == 401


def test_login_payload_is_bounded(rig: Rig) -> None:
    body = {"username": USER, "password": PASSWORD, "code": "12345"}
    assert rig.client.post("/auth/login", json=body).status_code == 422
    body = {"username": "x" * 65, "password": PASSWORD, "code": "123456"}
    assert rig.client.post("/auth/login", json=body).status_code == 422


# -------------------------------------------------------------- property: the state machine

ACTIONS = st.lists(
    st.sampled_from(["good", "bad_password", "replay", "wait_1m", "wait_16m"]), max_size=25
)
WINDOW = timedelta(minutes=15)


@settings(max_examples=40, deadline=None)
@given(ACTIONS)
def test_never_authenticates_while_locked_or_with_a_reused_step(actions: list[str]) -> None:
    """A reference model of the lockout rules: 5 failures within 15 min of the first failure
    lock for 15 min. The service must never let a login through that the model refuses."""
    rig = build_rig()
    auth = rig.ctx.auth
    assert auth is not None
    first_failure, failures, locked_until = None, 0, None
    used: set[str] = set()
    last_code: str | None = None
    for action in actions:
        if action.startswith("wait"):
            rig.clock.advance(timedelta(minutes=1 if action == "wait_1m" else 16))
            continue
        replay = action == "replay" and last_code is not None
        code = last_code if replay and last_code else rig.next_code()
        password = "wrong wrong wrong" if action == "bad_password" else PASSWORD
        now = rig.clock.now()
        locked = locked_until is not None and now < locked_until
        try:
            auth.login(USER, password, code, "ip")
            ok = True
        except LoginError:
            ok = False
        if ok:
            assert not locked, "authenticated while locked"
            assert code not in used, "a TOTP step was accepted twice"
            used.add(code)
            last_code = code
            first_failure, failures = None, 0
        elif not locked:
            if first_failure is None or now - first_failure > WINDOW:
                first_failure, failures = now, 0
            failures += 1
            if failures >= 5:
                locked_until, first_failure, failures = now + WINDOW, None, 0
