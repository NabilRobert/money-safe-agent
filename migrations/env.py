"""Alembic's entry point: runs migrations against DATABASE_URL.

The table classes are imported so `alembic check` can compare them with the migrations.
DBOS's own tables live in the `dbos` schema, which Alembic leaves alone.
"""

from alembic import context
from sqlalchemy import create_engine

from app.db import Base
from app.ledger import tables as ledger_tables
from app.payouts import tables as payout_tables
from app.providers import tables as provider_tables
from app.settings import get_settings

# Importing these modules is what puts their tables on Base.metadata.
TABLE_MODULES = (ledger_tables, payout_tables, provider_tables)


def run_migrations() -> None:
    url = context.config.get_main_option("sqlalchemy.url") or get_settings().database_url
    engine = create_engine(url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run_migrations()
