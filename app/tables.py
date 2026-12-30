"""Every table module, imported in one place.

Tables in one area point at tables in another (a payout at its pack and supplier), and
SQLAlchemy can only resolve a foreign key when both tables are loaded. The session
factory and Alembic import this module, so no caller has to know which areas a table
leans on.
"""

from sqlalchemy import MetaData

from app.db import Base
from app.ledger import tables as ledger_tables
from app.packs import tables as pack_tables
from app.payouts import tables as payout_tables
from app.people import tables as people_tables
from app.providers import tables as provider_tables
from app.purchasing import tables as purchasing_tables
from app.reconcile import tables as reconcile_tables
from app.recovery import tables as recovery_tables
from app.spend import tables as spend_tables
from app.suppliers import tables as supplier_tables

TABLE_MODULES = (
    ledger_tables,
    pack_tables,
    payout_tables,
    people_tables,
    provider_tables,
    purchasing_tables,
    reconcile_tables,
    recovery_tables,
    spend_tables,
    supplier_tables,
)


def application_metadata() -> MetaData:
    """Every application table, all loaded: what Alembic compares migrations against."""
    return Base.metadata
