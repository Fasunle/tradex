from datetime import UTC, datetime, timedelta

import pyotp
import pytest

from tradex_api.auth.crypto import (
    SecretBox,
    SecretKeyError,
    csrf_token,
    enrolment_uri,
    hash_password,
    new_fernet_key,
    new_token,
    new_totp_secret,
    same,
    token_hash,
    totp_step,
    verify_password,
    verify_totp,
)

AT = datetime(2026, 12, 7, 15, 0, 10, tzinfo=UTC)


def test_passwords_are_argon2id_and_verify() -> None:
    h = hash_password("a long passphrase")
    assert h.startswith("$argon2id$")
    assert verify_password(h, "a long passphrase")
    assert not verify_password(h, "wrong")
    assert not verify_password("not-a-hash", "x")


def test_totp_accepts_one_step_of_drift_and_never_a_reused_step() -> None:
    secret = new_totp_secret()
    totp = pyotp.TOTP(secret)
    now = totp_step(AT)
    assert verify_totp(secret, totp.at(AT), AT, None) == now
    assert verify_totp(secret, totp.at(AT - timedelta(seconds=30)), AT, None) == now - 1
    assert verify_totp(secret, totp.at(AT + timedelta(seconds=30)), AT, None) == now + 1
    assert verify_totp(secret, totp.at(AT - timedelta(seconds=90)), AT, None) is None
    # replay: the same step (or an older one) is refused once used
    assert verify_totp(secret, totp.at(AT), AT, now) is None
    assert verify_totp(secret, totp.at(AT - timedelta(seconds=30)), AT, now) is None
    assert verify_totp(secret, totp.at(AT + timedelta(seconds=30)), AT, now) == now + 1


@pytest.mark.parametrize("code", ["", "12345", "1234567", "abcdef", "12 456"])
def test_totp_rejects_malformed_codes(code: str) -> None:
    assert verify_totp(new_totp_secret(), code, AT, None) is None


def test_secret_box_round_trips_and_fails_closed() -> None:
    key = new_fernet_key()
    box = SecretBox(key)
    sealed = box.seal("SECRET")
    assert sealed != "SECRET"
    assert box.open(sealed) == "SECRET"
    with pytest.raises(SecretKeyError, match="not set"):
        SecretBox(None)
    with pytest.raises(SecretKeyError, match="valid Fernet"):
        SecretBox("short")
    with pytest.raises(SecretKeyError, match="decrypt"):
        SecretBox(new_fernet_key()).open(sealed)


def test_tokens_hashes_and_csrf() -> None:
    a, b = new_token(), new_token()
    assert a != b
    assert len(a) >= 43
    assert token_hash(a) != a
    assert len(token_hash(a)) == 64
    assert csrf_token("k", "h1") != csrf_token("k", "h2")
    assert csrf_token("k", "h1") != csrf_token("other", "h1")
    assert same("x", "x")
    assert not same("x", "y")


def test_enrolment_uri_names_the_issuer() -> None:
    uri = enrolment_uri(new_totp_secret(), "me")
    assert uri.startswith("otpauth://totp/Tradex:me?")
    assert "issuer=Tradex" in uri
