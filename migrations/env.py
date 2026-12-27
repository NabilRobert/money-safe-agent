"""Alembic's entry point: runs migrations against DATABASE_URL.

The table classes are imported so `alembic check` can compare them with the migrations.
DBOS's own tables live in the `dbos` schema, which Alembic leaves alone.
"""

from alembic import context
from sqlalchemy import create_engine

from app.settings import get_settings
from app.tables import application_metadata


def run_migrations() -> None:
    url = context.config.get_main_option("sqlalchemy.url") or get_settings().database_url
    engine = create_engine(url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=application_metadata())
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run_migrations()
