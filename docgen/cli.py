"""`money-safe-docgen`: build the dev split's answer keys, render its documents, seed the demo.

A local and CI tool, not part of the server. On macOS, run it as
`uv run --env-file docgen/macos.env money-safe-docgen ...` so WeasyPrint finds Pango.
"""

from pathlib import Path
from typing import Annotated

import typer

from app.db import get_sessionmaker
from docgen.demo import parse_demo_accounts, seed_demo
from docgen.keys import Pack
from docgen.render import render_pack
from docgen.seed import load_records
from docgen.splits import DEV_MANIFEST, build_dev_split, manifest_for

cli = typer.Typer(
    help="Generate synthetic Indonesian supplier-invoice packs.", no_args_is_help=True
)

DEFAULT_OUT = Path("data/devset-v1")


@cli.command()
def generate(
    out: Annotated[Path, typer.Option(help="Folder for the packs (gitignored).")] = DEFAULT_OUT,
    render: Annotated[bool, typer.Option(help="Render documents, not only answer keys.")] = True,
) -> None:
    """Write each dev pack's answer.json (and its documents) under OUT, plus the manifest."""
    packs = build_dev_split()
    for pack in packs:
        folder = out / pack.pack_id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "answer.json").write_text(pack.model_dump_json(indent=2) + "\n")
        if render:
            render_pack(pack, folder)
        typer.echo(f"{pack.pack_id}  case {pack.case:2d}  {pack.rendering.invoice_style}")
    (out / "manifest.json").write_text(manifest_for(packs).model_dump_json(indent=2) + "\n")
    typer.echo(f"{len(packs)} packs in {out}")


@cli.command()
def write_manifest() -> None:
    """Rewrite the committed dev manifest after a deliberate change to the generator."""
    DEV_MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    DEV_MANIFEST.write_text(manifest_for(build_dev_split()).model_dump_json(indent=2) + "\n")
    typer.echo(f"wrote {DEV_MANIFEST}")


@cli.command("load-records")
def load_records_for(
    pack_folder: Annotated[Path, typer.Argument(help="A pack folder made by `generate`.")],
) -> None:
    """Load a pack's buyer records (supplier, PO, receipt, history) into DATABASE_URL.

    Then submit the pack's files through POST /v1/packs. Synthetic data only.
    """
    pack = Pack.model_validate_json((pack_folder / "answer.json").read_text())
    with get_sessionmaker().begin() as session:
        supplier = load_records(session, pack)
        typer.echo(f"Loaded records for {supplier.name}; now submit {pack_folder}'s files.")


@cli.command("seed-demo")
def seed_demo_database(
    accounts: Annotated[
        str,
        typer.Option(
            envvar="DEMO_ACCOUNTS",
            help="JSON list of {username, display_name, role, password}; see .env.example.",
        ),
    ],
    out: Annotated[Path, typer.Option(help="Folder for the rendered packs.")] = Path("data/demo"),
) -> None:
    """Fill an empty, migrated DATABASE_URL with the demo accounts and drafted demo packs.

    ops/demo/make-snapshot.sh runs this and dumps the result. Synthetic data only.
    """
    try:
        demo_accounts = parse_demo_accounts(accounts)
    except ValueError as refused:  # Pydantic's ValidationError is a ValueError too.
        raise typer.BadParameter(str(refused), param_hint="DEMO_ACCOUNTS") from refused
    with get_sessionmaker().begin() as session:
        for seeded in seed_demo(session, demo_accounts, out):
            typer.echo(f"case {seeded.case:2d}  {seeded.result:16s}  {seeded.folder}")
    typer.echo(f"Seeded {len(demo_accounts)} accounts.")
