"""Password hashing, TOTP and token helpers (doc 08 §2.3).

- Passwords: argon2id (``argon2-cffi`` defaults, RFC 9106 low-memory profile).
- TOTP: RFC 6238, 30 s steps, ±1 step of clock drift. A step is accepted once: the caller
  stores the last accepted step and passes it back, so a code can't be replayed.
- The TOTP secret is stored encrypted (Fernet) with a key from the environment.
- Session tokens are 256-bit random; only their SHA-256 is stored.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet, InvalidToken

ISSUER = "Tradex"
STEP_SECONDS = 30
DRIFT_STEPS = 1
CODE_DIGITS = 6

_hasher = PasswordHasher()


class SecretKeyError(RuntimeError):
    """The TOTP key is missing or can't decrypt the stored secret: fail closed."""


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def new_totp_secret() -> str:
    return pyotp.random_base32()


def enrolment_uri(secret: str, username: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=username, issuer_name=ISSUER)


def totp_step(at: datetime) -> int:
    return int(at.timestamp()) // STEP_SECONDS


def verify_totp(secret: str, code: str, at: datetime, last_step: int | None) -> int | None:
    """The matched step if ``code`` is valid at ``at`` and newer than ``last_step``, else None."""
    if len(code) != CODE_DIGITS or not code.isdigit():
        return None
    totp = pyotp.TOTP(secret)
    now = totp_step(at)
    for step in range(now - DRIFT_STEPS, now + DRIFT_STEPS + 1):
        if last_step is not None and step <= last_step:
            continue  # already used (or older than a used code): no replays
        if hmac.compare_digest(totp.generate_otp(step), code):
            return step
    return None


class SecretBox:
    """Encrypts the TOTP secret at rest with ``TRADEX_TOTP_KEY`` (a Fernet key)."""

    def __init__(self, key: str | None) -> None:
        if not key:
            raise SecretKeyError("TRADEX_TOTP_KEY is not set")
        try:
            self._fernet = Fernet(key.encode())
        except ValueError as exc:
            raise SecretKeyError("TRADEX_TOTP_KEY is not a valid Fernet key") from exc

    def seal(self, secret: str) -> str:
        return self._fernet.encrypt(secret.encode()).decode()

    def open(self, sealed: str) -> str:
        try:
            return self._fernet.decrypt(sealed.encode()).decode()
        except InvalidToken as exc:
            raise SecretKeyError("TRADEX_TOTP_KEY can't decrypt the stored secret") from exc


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def csrf_token(secret: str, session_hash: str) -> str:
    """CSRF token bound to the session: an attacker can't mint one without the secret."""
    return hmac.new(secret.encode(), session_hash.encode(), hashlib.sha256).hexdigest()


def same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def new_fernet_key() -> str:
    return Fernet.generate_key().decode()
