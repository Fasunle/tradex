"""``pnpm api:create-user``: create (or replace) the single dashboard user (spec 010).

    python -m tradex_api.cli create-user --username me

Asks for the password twice (never echoed, never logged), stores its argon2id hash, and prints
the TOTP enrolment URI once: add it to your authenticator app, then it's gone. Replacing the
user signs out every session. Needs ``TRADEX_TOTP_KEY``; ``generate-keys`` prints fresh values
for it and ``TRADEX_SESSION_SECRET``.
"""

from __future__ import annotations

import argparse
import getpass
import secrets
import sys
from collections.abc import Callable, Sequence
from typing import TextIO

from sqlalchemy import Engine, inspect
from sqlalchemy.exc import OperationalError

from tradex_api.auth.crypto import SecretBox, SecretKeyError, new_fernet_key
from tradex_api.auth.service import AuthService
from tradex_api.settings import ApiSettings
from tradex_core.clock import Clock, SystemClock
from tradex_core.settings import Settings
from tradex_db.audit_store import SqlAuditLog
from tradex_db.models import SessionRow, UserRow
from tradex_db.session import make_engine

PasswordPrompt = Callable[[str], str]
# Tables create-user writes; missing ones mean ``pnpm db:migrate`` hasn't run (migration 0007).
_TABLES = (UserRow.__tablename__, SessionRow.__tablename__)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tradex-api")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create-user", help="create or replace the dashboard user")
    create.add_argument("--username", required=True)
    sub.add_parser("generate-keys", help="print new TRADEX_TOTP_KEY / TRADEX_SESSION_SECRET")
    return parser


def _schema_problem(db: Engine) -> str | None:
    """Say what's wrong with the database before asking for a password, or None if it's ready."""
    try:
        tables = set(inspect(db).get_table_names())
    except OperationalError:
        return "can't reach the database (is pnpm dev:infra running?)"
    if not tables.issuperset(_TABLES):
        return "the database isn't migrated (run: pnpm db:migrate)"
    return None


def main(
    argv: Sequence[str] | None = None,
    *,
    out: TextIO | None = None,
    prompt: PasswordPrompt = getpass.getpass,
    engine: Engine | None = None,
    api: ApiSettings | None = None,
    clock: Clock | None = None,
) -> int:
    args = _parser().parse_args(argv)
    stream = out or sys.stdout
    if args.command == "generate-keys":
        stream.write(f"TRADEX_TOTP_KEY={new_fernet_key()}\n")
        stream.write(f"TRADEX_SESSION_SECRET={secrets.token_urlsafe(48)}\n")
        return 0
    api = api or ApiSettings()
    try:
        box = SecretBox(api.totp_key.get_secret_value() if api.totp_key else None)
    except SecretKeyError as exc:
        stream.write(f"error: {exc} (run: python -m tradex_api.cli generate-keys)\n")
        return 2
    db = engine or make_engine(Settings())
    if problem := _schema_problem(db):
        stream.write(f"error: {problem}\n")
        return 2
    password = prompt("Password: ")
    if prompt("Repeat password: ") != password:
        stream.write("error: passwords don't match\n")
        return 2
    service = AuthService(db, clock or SystemClock(), box, SqlAuditLog(db))
    try:
        uri = service.create_user(args.username, password)
    except ValueError as exc:
        stream.write(f"error: {exc}\n")
        return 2
    stream.write(
        f"user {args.username.strip()} created. Add this to your authenticator app now "
        f"(it won't be shown again):\n{uri}\n"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover - entry point
    raise SystemExit(main())
