from sqlalchemy import create_engine, text

from tradex_core.settings import Settings
from tradex_db.session import make_engine, make_session_factory, ping


def test_ping_true_on_working_engine() -> None:
    assert ping(create_engine("sqlite://"))


def test_ping_false_on_unreachable_db() -> None:
    engine = create_engine(
        "postgresql+psycopg://x:y@127.0.0.1:1/none", connect_args={"connect_timeout": 1}
    )
    assert ping(engine) is False


def test_make_engine_uses_secret_url() -> None:
    s = Settings(_env_file=None, database_url="sqlite://")
    engine = make_engine(s)
    assert engine.url.drivername == "sqlite"


def test_session_factory_works() -> None:
    factory = make_session_factory(create_engine("sqlite://"))
    with factory() as session:
        assert session.execute(text("SELECT 1")).scalar_one() == 1
