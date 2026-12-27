"""The SQLAlchemy engine and session factory for the application tables.

One engine per process, made on first use, so importing a module never connects.
"""

from functools import lru_cache
from importlib import import_module

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.settings import get_settings


class Base(DeclarativeBase):
    """The parent of every table class; Alembic compares migrations against its metadata."""


@lru_cache
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True)


@lru_cache
def get_sessionmaker() -> sessionmaker[Session]:
    # Loads every table, so foreign keys between areas resolve. Imported here, not at the
    # top, because every table module imports Base from this module.
    import_module("app.tables")

    return sessionmaker(get_engine(), expire_on_commit=False)
