from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine

import app.models  # noqa: F401 - import rejestruje tabele w Base.metadata
from app.core.config import get_settings
from app.core.db import Base

config = context.config

if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _url() -> str:
    # testy podaja wlasna baze przez config.attributes, normalnie bierzemy DATABASE_URL z .env
    return config.attributes.get("url") or get_settings().database_url


def run_migrations_offline() -> None:
    """`alembic upgrade head --sql` - generuje SQL bez laczenia sie z baza."""
    context.configure(
        url=_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_url())
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            # SQLite nie umie ALTER CONSTRAINT - batch przebudowuje tabele (dla Postgresa bez znaczenia)
            render_as_batch=connection.dialect.name == "sqlite",
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
