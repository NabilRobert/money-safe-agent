# money-safe-agent

Rupiah supplier payouts where an AI agent drafts and code it can't touch keeps the money
correct: maker-checker approval, a durable workflow with idempotent payout attempts, a
double-entry ledger the database itself keeps balanced, and nightly reconciliation.

**The claim it proves:** no payout is ever paid twice, lost or booked wrong, even when a
step fails partway.

Status: **slice 3 of 8, a document generator and dev set.** An approved payout, entered
by hand, runs through the workflow to a fake bank and is booked in the ledger, and the
ledger stays balanced through every failure the fake bank can throw, including a worker
killed mid-payout (`ops/crash-demo.sh`). Slice 3 adds `docgen/`, which writes synthetic
Indonesian supplier packs (PO, delivery note, invoice, faktur pajak) answer key first, as
PDFs or scanned, photographed and handwritten images: 60 dev packs across the 14 eval
cases ([docs/generator.md](docs/generator.md)). No AI yet; that comes in slice 4. The plan
is in [docs/planning/](docs/planning/README.md).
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

The document generator's render tests need the Pango library: `brew install pango` on
macOS, then run the tests as `uv run --env-file docgen/macos.env pytest ...` (macOS hides
Homebrew's library path from `uv run`); on Debian or Ubuntu, `apt-get install
libpango-1.0-0 libpangoft2-1.0-0`. To build the 60 dev packs into `data/devset-v1/`:

```bash
uv run --env-file docgen/macos.env money-safe-docgen generate
```

CI runs the same, plus `ruff check`, `ruff format --check`, `pyright` (strict) and
`alembic check` ([.github/workflows/ci.yml](.github/workflows/ci.yml)).

## Layout

| Folder | What it does |
|---|---|
| `app/payouts/` | The payout workflows (`workflow.py`, `event_workflow.py`, DBOS), the state machine (`states.py`, `outcomes.py`, `progress.py`), attempts, hand entry |
| `app/ledger/` | The double-entry tables and `post_payout_entry` |
| `app/providers/` | The Xendit v3 client, its shapes, and the webhook intake |
| `app/api/` | The HTTP app; thin routes in `app/api/routes/` ([docs/api.md](docs/api.md)) |
| `app/cli.py`, `app/worker.py` | The `money-safe` command: `migrate`, `worker`, `create-payout`, `pending-workflows` |
| `migrations/` | Alembic; the first migration holds the ledger's database rules |
| `fakebank/` | A stand-in provider speaking Xendit v3 shapes, with failure modes chosen per account |
| `app/tax.py` | PPN, DPP nilai lain and PPh 23 in whole rupiah; the generator and the checks share it |
| `docgen/` | The synthetic document generator: answer keys (`cases.py`, `build.py`), rule checks (`rules.py`), rendering (`render.py`, `noise.py`, `templates/`), the `money-safe-docgen` command |
| `evals/devset-v1/` | The dev split's manifest: pack ids, cases, seeds and answer-key hashes |
| `typings/` | Small type stubs for the libraries that ship none (WeasyPrint, Augraphy, num2words, pypdfium2) |
| `ops/` | `crash-demo.sh` (kill the worker mid-payout) and the reverse-proxy example |
| `tests/` | pytest and Hypothesis, against a throwaway Postgres |
| `docs/guide.md` | How one payout flows through the code, a glossary, where to change things |
| `docs/generator.md` | How a document pack is made, case by case, and where to change it |
| `docs/api.md` | Every endpoint, its caller and auth, and the slice that delivers it |
| `docs/deploy.md` | Deploying on the shared server |
| `docs/planning/` | The plan, the slices and the decisions (D1–D27) |

## Licence

MIT, see [LICENSE](LICENSE).
