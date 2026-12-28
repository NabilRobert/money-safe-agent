"""The `money-safe` command: migrate the database, run the worker, enter a payout.

money-safe migrate
money-safe worker
money-safe tools --host 0.0.0.0 --port 8200
money-safe pending-workflows
money-safe reconcile --day 2026-12-27
money-safe create-payout --supplier-name "CV Contoh Sinar" ... --drafted-by sari --approved-by budi
money-safe create-user --username budi --display-name Budi --role approver
"""

from datetime import UTC, datetime
from typing import Annotated

import typer
import uvicorn
from alembic import command
from alembic.config import Config
from dbos import DBOS

from app.db import get_sessionmaker
from app.payouts.dbos_client import count_unfinished_workflows, enqueue_payout
from app.payouts.hand_entry import HandEnteredPayout, insert_approved_payout
from app.people.auth import create_user as add_user
from app.people.tables import Role
from app.providers.xendit import XenditClient
from app.reconcile.period import day_before_in_wib, wib_day
from app.reconcile.run import describe_run, reconcile_period, tariff_from
from app.settings import get_settings
from app.tools.http import create_tools_app
from app.tracing import TOOLS_SERVICE, install_tracing
from app.worker import run_worker

cli = typer.Typer(help="Rupiah supplier payouts that are never paid twice.", no_args_is_help=True)


@cli.command()
def migrate() -> None:
    """Bring the app tables (Alembic) and DBOS's own tables up to date."""
    command.upgrade(Config("alembic.ini"), "head")
    DBOS.migrate(get_settings().dbos_database_url)
    typer.echo("Database is up to date.")


@cli.command()
def worker() -> None:
    """Run payout workflows until stopped."""
    run_worker(get_settings())


@cli.command()
def tools(
    host: Annotated[str, typer.Option(help="0.0.0.0 inside Docker; loopback otherwise.")] = (
        "127.0.0.1"
    ),
    port: Annotated[int, typer.Option()] = 8200,
) -> None:
    """Serve the agent's tools for the gateway (needs TOOLS_KEY)."""
    settings = get_settings()
    # The MCP SDK makes the tool calls' server spans itself, in the agent's trace.
    install_tracing(TOOLS_SERVICE, settings.otel_exporter_otlp_traces_endpoint)
    app = create_tools_app(get_sessionmaker(), settings.tools_key, settings.tools_allowed_hosts)
    uvicorn.run(app, host=host, port=port)


@cli.command("pending-workflows")
def pending_workflows() -> None:
    """Count unfinished workflows per version, to drain one before bumping WORKFLOW_VERSION."""
    counts = count_unfinished_workflows()
    if not counts:
        typer.echo("No unfinished workflows.")
    for version, count in sorted(counts.items()):
        typer.echo(f"version {version}: {count} unfinished")


@cli.command()
def reconcile(
    day: Annotated[
        datetime | None,
        typer.Option(formats=["%Y-%m-%d"], help="The WIB date to check; yesterday if left out."),
    ] = None,
) -> None:
    """Check one WIB day of the provider's report against the books, as the worker does
    each night, and print what differs. Running a day again is safe."""
    checked_day = day.date() if day is not None else day_before_in_wib(datetime.now(UTC))
    settings = get_settings()
    client = XenditClient(settings)
    try:
        result = reconcile_period(
            get_sessionmaker(), client, wib_day(checked_day), tariff_from(settings)
        )
    finally:
        client.close()
    typer.echo(f"WIB day {checked_day}:")
    for line in describe_run(result):
        typer.echo(line)


@cli.command("create-payout")
def create_payout(  # noqa: PLR0913 - one argument per field of a hand-entered payout.
    supplier_name: Annotated[str, typer.Option()],
    bank_bic: Annotated[str, typer.Option(help="The bank's SWIFT/BIC code, e.g. CENAIDJA.")],
    account_number: Annotated[str, typer.Option()],
    account_holder_name: Annotated[str, typer.Option()],
    street_address: Annotated[str, typer.Option(help="The supplier's street, e.g. Jl. ...")],
    city: Annotated[str, typer.Option()],
    amount: Annotated[int, typer.Option(min=1, help="Whole rupiah, e.g. 10900000.")],
    description: Annotated[str, typer.Option(max=100)],
    drafted_by: Annotated[str, typer.Option()],
    approved_by: Annotated[str, typer.Option(help="Must differ from --drafted-by (D19).")],
) -> None:
    """Enter an approved payout by hand and queue it for payment. Synthetic data only."""
    entry = HandEnteredPayout(
        supplier_name=supplier_name,
        bank_bic=bank_bic,
        account_number=account_number,
        account_holder_name=account_holder_name,
        street_address=street_address,
        city=city,
        amount=amount,
        description=description,
        drafted_by=drafted_by,
        approved_by=approved_by,
    )
    with get_sessionmaker().begin() as session:
        payout_id = insert_approved_payout(session, entry)
    enqueue_payout(payout_id)
    typer.echo(f"Payout {payout_id} queued. Follow it at /v1/payouts/{payout_id}.")


@cli.command("create-user")
def create_user(
    username: Annotated[str, typer.Option()],
    display_name: Annotated[str, typer.Option()],
    role: Annotated[Role, typer.Option(help="ap_staff submits packs; approver approves.")],
    password: Annotated[str, typer.Option(prompt=True, hide_input=True, confirmation_prompt=True)],
) -> None:
    """Add a person who signs in to the API. The password is asked for, never echoed."""
    with get_sessionmaker().begin() as session:
        add_user(session, username, display_name, role, password)
    typer.echo(f"{username} can now sign in as {role}.")
