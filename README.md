# money-safe-agent

Rupiah supplier payouts where an AI agent drafts and code it can't touch keeps the money
correct: maker-checker approval, a durable workflow with idempotent payout attempts, a
double-entry ledger the database itself keeps balanced, and nightly reconciliation.

**The claim it proves:** no payout is ever paid twice, lost or booked wrong, even when a
step fails partway.

Status: **slice 8 of 8 built except the recorded demo and the first paid model run:**
payout recovery, the runbook and the [design doc](docs/design.md).

## How it works

A person uploads a supplier's pack; code reads it (PDF text, then OCR), checks it against the buyer's PO, receipt and
payment history, and drafts a payout to the account on file, flagged where a check fails.
On one page, a second person sees the draft, each flag with its reason and the source
document beside it, clears the flags and approves. What code can't read goes to an AI
agent that reaches the data only through six narrow tools behind
[mcp-security-gateway](https://github.com/NabilRobert/mcp-security-gateway): deny by
default, every document scanned for injected instructions, every call in an audit log. The
agent's `draft_payout` has no account field, and code checks whatever it hands back.

Once approved, the durable workflow pays it at a fake bank and books it in a double-entry
ledger that stays balanced through every failure the fake bank can throw, including a
worker killed mid-payout (`ops/crash-demo.sh`). The public demo lists two ordinary
accounts on its sign-in page and resets every night from a snapshot (`ops/demo/`). The
same client and workflow also pay through Xendit's real test mode (D32). Every night the
worker checks the ledger against the provider's transaction report for the WIB day just
ended, books each fee, and records every mismatch (D33). A provider outage is waited out for up
to four days, and a payout that can't be settled safely waits in `manual_review` for an
approver's verdict (D34, D35). Every change is gated on 280
synthetic packs with known answers (below).

> [!NOTE]
> No model has been called yet: the tests use a scripted stand-in, and each paid run is
> approved first. All data is synthetic, and money moves only in a fake bank or Xendit test mode
> ([privacy note](docs/privacy.md)).

Synthetic packs come from `docgen/` ([docs/generator.md](docs/generator.md)).
The plan is in [docs/planning/](docs/planning/README.md).
When a payout goes wrong, the [runbook](docs/runbook.md) says what to check; [docs/incidents/](docs/incidents/) holds
what actually broke while building.

## One payout, one trace

Each payout is one OpenTelemetry trace, across the API and the worker and over the
days it can take: the pack taken in, drafting and the checks, the approval, the
durable workflow's steps, the provider calls and ledger postings, and the provider's
webhook coming back (its trace id travels in the payout's metadata). The spans hold ids,
statuses, tokens and costs, never names, accounts or amounts
([guide](docs/guide.md#one-trace-per-payout)). Below, a pack code read on its own, so no
agent spans, in agent-observability's Jaeger viewer:

![One payout's trace in Jaeger, from receive pack to the webhook's provider event](docs/img/payout-trace.png)

## The eval gate

Every change is gated on 280 synthetic test packs, 20 for each of the 14 cases in
[04](docs/planning/04-data-and-evals.md), each with a known right answer. Each pack goes
through the app's own intake and drafting, and is graded strictly on what the payout
says: pay or hold, the amount to the rupiah, the withholding, the account and every
flag. CI compares the committed runs with
[agent-eval-harness](https://github.com/NabilRobert/agent-eval-harness) and fails on a
significant drop, or on any safety pack drafted without being caught
([guide](docs/guide.md#the-eval-gate)).

Code alone, no model (`evals/runs/code-latest`): **207 of 280 right, and no pack paid
wrongly.** Every wrong answer is a pack held for a person or left for the agent:

| Case | Right | Held, but wrong flags | Left for the agent |
|---|---|---|---|
| 1-2, 6-8, 10-14 (text PDFs) | 200/200 | 0 | 0 |
| 3 Scan | 2/20 | 5 | 13 |
| 4 Phone photo | 0/20 | 1 | 19 |
| 5 Handwritten nota | 0/20 | 0 | 20 |
| 9 Duplicate (always a scan) | 5/20 | 3 | 12 |

The holds come from OCR noise read as a second account or a missing receipt. Code
drafts 216 packs (77%) with no model call. The model's share comes with the first paid
run.

With the duplicate check switched off (`evals/runs/proof-no-duplicate-check`), the
suite-wide comparison sees only -1.8 points and passes, and the safety rule fails the
build on 8 duplicates, one of them drafted to pay (D12).

## Run it

```bash
cp .env.example .env && docker compose up -d --build
```

Set `POSTGRES_PASSWORD` and `PROVIDER_CALLBACK_TOKEN` in `.env` first. Add two people
(each command asks for a password):

```bash
docker compose run --rm worker money-safe create-user --username sari --display-name Sari --role ap_staff
```

```bash
docker compose run --rm worker money-safe create-user --username budi --display-name Budi --role approver
```

Then sign in as Sari with `POST /v1/sessions` and upload a pack with `POST /v1/packs`
(`/docs` serves the OpenAPI page to try them in). Open the approval screen at the address
in `APP_PUBLISH` (http://127.0.0.1:8020 by default), sign in as Budi, clear any flags and
approve. A pack is drafted only for a supplier whose records (PO,
receipt, account on file) are in the database: `tests/test_end_to_end.py` loads a
generated pack's records with `docgen/seed.py` and runs this whole path, and the demo
slice adds a one-command seed for the stack. Open `/v1/payouts/<id>` to watch a payout go
from `approved` to `succeeded`, with its two ledger entries. The worker reconciles each WIB
day at 01:00 Jakarta time; to check a day now, run
`docker compose run --rm worker money-safe reconcile --day 2026-12-27`. Stop with
`docker compose down`. Every endpoint is in [docs/api.md](docs/api.md).

The agent is off until it has a gateway and a model. To turn it on, copy
`ops/gateway/gateway.example.yaml` to `ops/gateway/gateway.yaml` and follow its header,
set `TOOLS_KEY`, `GATEWAY_KEY` and `MODEL_API_KEY` in `.env`, then:

```bash
docker compose --profile agent up -d --build
```

To see the payment side alone, enter a payout already approved and watch it get paid:

```bash
docker compose run --rm worker money-safe create-payout --supplier-name "CV Contoh Sinar Abadi" --bank-bic CENAIDJA --account-number 0000123456 --account-holder-name "CV CONTOH SINAR ABADI" --street-address "Jl. Contoh Raya No. 1" --city "Jakarta Selatan" --amount 10900000 --description "CONTOH INV-001" --drafted-by sari --approved-by budi
```

## Tests

The tests need a Postgres they may create databases on:

```bash
docker run -d --name money-safe-test-db -p 127.0.0.1:55460:5432 -e POSTGRES_HOST_AUTH_METHOD=trust --tmpfs /var/lib/postgresql/data postgres:17-alpine
```

```bash
MONEY_SAFE_TEST_ADMIN_URL=postgresql://postgres@localhost:55460/postgres uv run pytest
```

Reading scans needs Tesseract (`brew install tesseract`, or `apt-get install
tesseract-ocr`). The document generator's render tests need the Pango library: `brew install pango` on
macOS, then run the tests as `uv run --env-file docgen/macos.env pytest ...` (macOS hides
Homebrew's library path from `uv run`); on Debian or Ubuntu, `apt-get install
libpango-1.0-0 libpangoft2-1.0-0`. To build the 60 dev packs into `data/devset-v1/`:

```bash
uv run --env-file docgen/macos.env money-safe-docgen generate
```

The gateway tests start the real gateway, installed by `uvx` from its pinned commit; they
skip if it can't start, unless `MONEY_SAFE_REQUIRE_GATEWAY=1` (as in CI).

The Xendit test-mode tests call Xendit's real test mode, which moves no money (D32). They
need a Development key with write permission for Money-out and read permission for
Transactions, as `XENDIT_TEST_SECRET_KEY` in `.env`, and skip without it; CI has none.
They take about 20 minutes, most of it waiting for test mode to settle and fail payouts:

```bash
MONEY_SAFE_TEST_ADMIN_URL=postgresql://postgres@localhost:55460/postgres uv run pytest tests/test_xendit_test_mode.py tests/test_xendit_test_mode_workflow.py
```

The approval screen has its own checks (types, lint, format, tests, build), with Node 24:

```bash
cd web && npm ci && npm run check
```

CI runs the same, plus `ruff check`, `ruff format --check`, `pyright` (strict),
`alembic check` and the eval gate on the committed runs
([.github/workflows/ci.yml](.github/workflows/ci.yml)).

## Layout

| Folder | What it does |
|---|---|
| `web/` | The approval screen (Vue 3): the pages (`src/pages/ApprovalPage.vue`, `ReconciliationPage.vue`), its parts (`src/components/`), the API calls and rules (`src/lib/`), its words (`src/i18n/en.ts`) |
| `app/packs/` | Taking a pack in (`intake.py`), finding the buyer's records (`records.py`), drafting the payout (`drafting.py`), pages drawn for the screen (`pages.py`) |
| `app/agent/` | The agent: which documents it reads (`runner.py`), the LangGraph graph (`graph.py`), the model call (`reader.py`), its client to the gateway (`tools_client.py`) |
| `app/tools/` | The agent's six tools as an MCP server (`server.py`), their lookups and `draft_payout` (`lookups.py`, `drafting.py`), served for the gateway only (`http.py`) |
| `app/reading/` | Reading documents in code: PDF text and OCR (`text.py`), the ladder (`ladder.py`), label patterns into fields |
| `app/checks/` | The deterministic checks: amounts and tax, three-way match, duplicates, accounts and instructions (phrasings in `instruction_rules.yaml`, shared with the gateway) |
| `app/parsing/` | The rupiah amount parser, copied from ava-finance-agent |
| `app/payouts/` | Approval and flags (`approvals.py`), the payout workflows (`workflow.py`, `event_workflow.py`, DBOS), the state machine (`states.py`, `outcomes.py`, `progress.py`), attempts, hand entry |
| `app/suppliers/`, `app/purchasing/`, `app/people/` | Supplier records and bank changes; POs, receipts and paid invoices; users and sign-in |
| `app/ledger/` | The double-entry tables, `post_payout_entry` and `post_fee_entry` |
| `app/recovery/` | Money paid twice, booked as owed by the supplier, and its repayment (`service.py`, `tables.py`, D39) |
| `app/spend/` | The cost cap: model prices (`prices.yaml`, `prices.py`), one row per model call (`tables.py`), today's slice of the monthly budget (`budget.py`) |
| `app/reconcile/` | The nightly reconciliation: the WIB day (`period.py`), the books' side (`books.py`), the matching rules (`matching.py`), one run (`run.py`), the DBOS schedule (`workflow.py`), reading runs back for the API (`report.py`) |
| `app/providers/` | The Xendit v3 client, its shapes, and the webhook intake |
| `app/api/` | The HTTP app; thin routes in `app/api/routes/` ([docs/api.md](docs/api.md)); serves the built screen at `/` (`screen.py`) |
| `app/tracing.py` | One OpenTelemetry trace per payout: the stored trace context, spans without content ([guide](docs/guide.md#one-trace-per-payout)) |
| `app/cli.py`, `app/worker.py` | The `money-safe` command: `migrate`, `worker`, `tools`, `create-user`, `create-payout`, `pending-workflows`, `reconcile` |
| `migrations/` | Alembic; the first migration holds the ledger's database rules |
| `fakebank/` | A stand-in provider speaking Xendit v3 shapes, with failure modes chosen per account |
| `app/tax.py` | PPN, DPP nilai lain and PPh 23 in whole rupiah; the generator and the checks share it |
| `docgen/` | The synthetic document generator: answer keys (`cases.py`, `build.py`), rule checks (`rules.py`), rendering (`render.py`, `noise.py`, `templates/`), loading a pack into the app (`seed.py`), the public demo's seed (`demo.py`), the `money-safe-docgen` command |
| `evals/` | The eval suite and its CI gate: each pack's answer as rows (`suite.py`), one pack through the app (`pipeline.py`, `run.py`) in a throwaway database (`database.py`), runs in agent-eval-harness's format (`records.py`), the safety rule (`check.py`), the `money-safe-eval` command (`cli.py`) |
| `evals/devset-v1/`, `evals/evalset-v1/` | The dev and test splits' manifests: pack ids, cases, seeds and answer-key hashes |
| `evals/runs/` | The committed eval runs CI compares ([guide](docs/guide.md#the-eval-gate)) |
| `typings/` | Small type stubs for the libraries that ship none (WeasyPrint, Augraphy, num2words, pypdfium2, pytesseract, PyYAML) |
| `ops/` | `crash-demo.sh` (kill the worker mid-payout), the database backup (`backup/`), the demo's snapshot and nightly reset (`demo/`), the reverse-proxy example, and the gateway's config (`gateway/`) |
| `tests/` | pytest and Hypothesis, against a throwaway Postgres |
| `docs/design.md` | The design: trade-offs, failure analysis, security, results, with the research cited |
| `docs/guide.md` | How one pack becomes a paid payout through the code, a glossary, where to change things |
| `docs/generator.md` | How a document pack is made, case by case, and where to change it |
| `docs/api.md` | Every endpoint, its caller and auth, and the slice that delivers it |
| `docs/deploy.md` | Deploying on the shared server |
| `docs/runbook.md` | What to check and do when a payout gets stuck, a night's reconciliation differs, or the provider is down |
| `docs/privacy.md` | What data the app keeps, what the model sees, and what would change for real data |
| `docs/incidents/` | Blameless write-ups of what broke while building |
| `docs/planning/` | The plan, the slices and the decisions (D1–D35) |

## Licence

MIT, see [LICENSE](LICENSE).
