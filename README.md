# money-safe-agent

Rupiah supplier payouts where an AI agent drafts and code it can't touch keeps the money
correct: maker-checker approval, a durable workflow with idempotent payout attempts, a
double-entry ledger the database itself keeps balanced, and nightly reconciliation.

**The claim it proves:** no payout is ever paid twice, lost or booked wrong, even when a
step fails partway.

Status: **slice 1 of 8, the deployed skeleton.** An approved payout, entered by hand,
runs through the workflow to a fake bank and is booked in the ledger. No AI yet; that
comes in week 2. The plan is in [docs/planning/](docs/planning/README.md).
All data is synthetic, and money moves only in a fake bank or Xendit test mode.

## Run it

```bash
cp .env.example .env && docker compose up -d --build
```

Set `POSTGRES_PASSWORD` and `PROVIDER_CALLBACK_TOKEN` in `.env` first. Then pay a made-up
supplier:

```bash
docker compose run --rm worker money-safe create-payout --supplier-name "CV Contoh Sinar Abadi" --bank-bic CENAIDJA --account-number 0000123456 --account-holder-name "CV CONTOH SINAR ABADI" --amount 10900000 --description "CONTOH INV-001" --drafted-by sari --approved-by budi
```

It prints the payout's id. Open `http://127.0.0.1:8020/v1/payouts/<id>` to watch it go from
`submitted` to `succeeded`, with its two ledger entries; the fake bank's webhook wakes the
workflow when the payout settles. Stop with `docker compose down`. Every endpoint, and the
slice that brings it, is in [docs/api.md](docs/api.md); `/docs` serves the OpenAPI page.

## Tests

The tests need a Postgres they may create databases on:

```bash
docker run -d --name money-safe-test-db -p 127.0.0.1:55460:5432 -e POSTGRES_HOST_AUTH_METHOD=trust --tmpfs /var/lib/postgresql/data postgres:17-alpine
```

```bash
MONEY_SAFE_TEST_ADMIN_URL=postgresql://postgres@localhost:55460/postgres uv run pytest
```

CI runs the same, plus `ruff check`, `ruff format --check`, `pyright` (strict) and
`alembic check` ([.github/workflows/ci.yml](.github/workflows/ci.yml)).

## Layout

| Folder | What it does |
|---|---|
| `app/payouts/` | The payout workflow (`workflow.py`, DBOS), attempts (`attempts.py`), hand entry |
| `app/ledger/` | The double-entry tables and `post_payout_entry` |
| `app/providers/` | The Xendit v3 client, its shapes, and the webhook intake |
| `app/api/` | The HTTP app; thin routes in `app/api/routes/` ([docs/api.md](docs/api.md)) |
| `app/cli.py`, `app/worker.py` | The `money-safe` command: `migrate`, `worker`, `create-payout` |
| `migrations/` | Alembic; the first migration holds the ledger's database rules |
| `fakebank/` | A stand-in provider speaking Xendit v3 shapes |
| `tests/` | pytest and Hypothesis, against a throwaway Postgres |
| `docs/guide.md` | How one payout flows through the code, a glossary, where to change things |
| `docs/api.md` | Every endpoint, its caller and auth, and the slice that delivers it |
| `docs/deploy.md` | Deploying on the shared server |
| `docs/planning/` | The plan, the slices and the decisions (D1–D26) |

## Licence

MIT, see [LICENSE](LICENSE).
