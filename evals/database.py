"""A throwaway Postgres database with every migration applied, for one eval run or test run.

Eval runs commit their packs (`evals/pipeline.py`), so each run gets a database of its own,
dropped afterwards: no run can see another's suppliers or history. The tests make theirs
the same way (`tests/servers.py`).
"""

import uuid
from collections.abc import Generator
from contextlib import contextmanager

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, make_url, text


@contextmanager
def migrated_database(admin_url: str, prefix: str) -> Generator[str]:
    """Create `<prefix>_<random>` on the server at `admin_url`, migrate it, yield its URL,
    then drop it, even when the run fails."""
    server_url = make_url(admin_url).set(drivername="postgresql+psycopg")
    name = f"{prefix}_{uuid.uuid4().hex[:12]}"
    admin_engine = create_engine(server_url, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    url = server_url.set(database=name).render_as_string(hide_password=False)
    alembic_config = Config("alembic.ini")
    alembic_config.set_main_option("sqlalchemy.url", url)
    try:
        command.upgrade(alembic_config, "head")
        yield url
    finally:
        with admin_engine.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin_engine.dispose()
