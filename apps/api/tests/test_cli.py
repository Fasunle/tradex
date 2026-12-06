"""``pnpm api:create-user`` (spec 010)."""

import io
from collections.abc import Iterator
from pathlib import Path

import pyotp
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from tradex_api.auth.crypto import new_fernet_key
from tradex_api.cli import main
from tradex_api.settings import ApiSettings
from tradex_api.testing import T0, make_db
from tradex_core.clock import FixedClock
from tradex_db.models import UserRow

PASSWORD = "a long enough password"


def answers(*values: str) -> object:
    it: Iterator[str] = iter(values)
    return lambda _prompt: next(it)


def run(
    *argv: str, prompt: object = None, key: str | None = "gen", db: Engine | None = None
) -> tuple[int, str, object]:
    out, db = io.StringIO(), db or make_db()
    api = ApiSettings(_env_file=None, totp_key=new_fernet_key() if key == "gen" else key)
    code = main(
        list(argv),
        out=out,
        prompt=prompt or answers(PASSWORD, PASSWORD),  # type: ignore[arg-type]
        engine=db,
        api=api,
        clock=FixedClock(T0),
    )
    return code, out.getvalue(), db


def test_create_user_prints_the_enrolment_uri_once_and_stores_hashes() -> None:
    code, text, db = run("create-user", "--username", "me")
    assert code == 0
    uri = text.strip().splitlines()[-1]
    assert pyotp.parse_uri(uri).secret
    with Session(db) as s:  # type: ignore[arg-type]
        user = s.query(UserRow).one()
    assert user.password_hash.startswith("$argon2id$")
    assert PASSWORD not in text
    assert pyotp.parse_uri(uri).secret not in user.totp_secret  # encrypted at rest


def test_password_mismatch_and_weak_password() -> None:
    code, text, _ = run("create-user", "--username", "me", prompt=answers(PASSWORD, "other"))
    assert (code, text) == (2, "error: passwords don't match\n")
    code, text, _ = run("create-user", "--username", "me", prompt=answers("short", "short"))
    assert code == 2
    assert "at least 12" in text


def test_missing_totp_key_is_a_clean_error() -> None:
    code, text, _ = run("create-user", "--username", "me", key=None)
    assert code == 2
    assert "TRADEX_TOTP_KEY" in text
    assert "generate-keys" in text


def test_generate_keys() -> None:
    code, text, _ = run("generate-keys")
    assert code == 0
    lines = dict(line.split("=", 1) for line in text.strip().splitlines())
    assert set(lines) == {"TRADEX_TOTP_KEY", "TRADEX_SESSION_SECRET"}
    ApiSettings(_env_file=None, totp_key=lines["TRADEX_TOTP_KEY"])  # a valid Fernet key


def never_prompt(_text: str) -> str:
    raise AssertionError("asked for a password before checking the database")


def test_unmigrated_database_is_a_clean_error_before_the_password_prompt() -> None:
    no_tables = create_engine("sqlite://")
    code, text, _ = run("create-user", "--username", "me", prompt=never_prompt, db=no_tables)
    assert code == 2
    assert text == "error: the database isn't migrated (run: pnpm db:migrate)\n"


def test_unreachable_database_is_a_clean_error(tmp_path: Path) -> None:
    down = create_engine(f"sqlite:///{tmp_path}/missing/x.db")
    code, text, _ = run("create-user", "--username", "me", prompt=never_prompt, db=down)
    assert code == 2
    assert text == "error: can't reach the database (is pnpm dev:infra running?)\n"
