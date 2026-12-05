"""Alembic environment. URL comes from settings (TRADEX_DATABASE_URL), never from alembic.ini."""

from alembic import context
from sqlalchemy import engine_from_config, pool

from tradex_core.settings import Settings
from tradex_db import models  # noqa: F401  (register models on Base.metadata)
from tradex_db.base import Base

config = context.config
url = config.attributes.get("url") or Settings().database_url.get_secret_value()
target_metadata = Base.metadata


def run_offline() -> None:
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    connectable = engine_from_config(
        {"sqlalchemy.url": url}, prefix="sqlalchemy.", poolclass=pool.NullPool
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_offline()
else:
    run_online()
