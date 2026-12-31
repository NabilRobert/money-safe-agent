# 08. Phase 5 decisions

Each decision lists the options considered, the one chosen, and why. Decisions D1–D20 were
approved on 2026-12-25. D21–D26, and the changes to D5, D10, D17 and D20, were approved on
2026-12-26 after a review of the whole plan.

## Target and scope

**D1. Target: payments with an AI layer, Southeast Asia.**
- Options: an AI platform that only joins the existing repos; a healthtech answer validator;
  a payments service with no AI.
- Chosen: an agent inside a payments system.
- Why:
  - The existing repos already show the AI-platform parts.
  - The gap is correctness when money moves.
  - Payments plus an agent serves both kinds of team: agent platform and payments.

**D2. Scenario: supplier invoice payouts (accounts payable).**
- Options: customer refunds; expense reimbursements.
- Chosen: supplier payouts.
- Why: it has the richest real process (three-way match, VAT, withholding, maker-checker).
  Refunds are thinner. Reimbursements overlap with Yosan's receipt parsing.

**D3. Synthetic data and test-mode money only.**
- No real company, person, tax ID or bank account.
- No live provider keys: the app refuses to start with one.

## Stack (stays within the existing stack; new frameworks approved)

**D4. Python 3.12, FastAPI, Pydantic, SQLAlchemy 2, Alembic, pytest, uv, ruff, pyright strict.**
- Rejected: Go. Project 21 covers Go.
- Python is named by most of the target teams' postings and is the owner's main language.

**D5. Agent loop: LangGraph.**
- Options: PydanticAI; a hand-written loop.
- Why LangGraph: the most-named agent framework in the target region's public posts and
  postings. Its graph states map cleanly onto the draft → check → flag steps.
- Rejected: PydanticAI (not named by any target); a hand-written loop (framework rule).
- Model client: the official `openai` Python SDK, with `base_url` set to Sumopod's
  OpenAI-compatible endpoint. Nothing is installed until slice 4.
  - Model ids follow agent-eval-harness `prices.yaml`: `openai-api/sumopod/gpt-5-nano` by
    default, `gpt-5-mini` only where nano fails the eval (D21).
  - LangGraph nodes call the SDK directly.
  - Rejected: `langchain-openai`. LangGraph doesn't need LangChain's model classes, and the
    wrapper adds a large dependency tree. The SDK's response `usage` also feeds the spend
    table (D14) directly.

**D6. Durable workflow: DBOS Transact (Python).**
- Licence and activity: MIT; version 3.9.0 released 18 Dec 2026; about 3 stable releases a
  month over the last six months. Needs only Postgres.
- Options:
  - Temporal: rejected. It needs its own server on a small machine, no target in this region
    names it, and Project 21 shows it in Go.
  - Celery plus a hand-made state table: rejected. It re-builds durability by hand.
  - APScheduler: rejected. It schedules jobs but has no durable steps.
- Trap recorded: DBOS steps run **at least once**. The payout submit step must check the provider
  by `reference_id` before sending again.
- DBOS's self-hosted Conductor and console are proprietary and **not used**.
- Built in slice 2 (2026-12-26): DBOS resumes a workflow only under the version that
  started it, and its default version is a hash of the code, so any deploy would strand a
  payout mid-flight. The version is pinned in settings (`WORKFLOW_VERSION`) and bumped only
  when the workflows' steps change, after draining (`money-safe pending-workflows`,
  docs/deploy.md). Rejected: DBOS's hash default, for the reason above; running old and new
  workers side by side on every deploy, too heavy for the shared server (kept as the
  fallback for a bump that can't wait).

**D7. Ledger: built in Postgres.**
- Options:
  - TigerBeetle: another server, sized for millions of transfers a second.
  - Formance: a full platform with its own stack.
  - Blnk: a separate Go service.
  - pgledger: SQL functions; still to evaluate if reused later.
- Chosen: a minimal double-entry schema with database constraints. Balance is enforced by a
  deferred constraint trigger; a unique key on (payout, event) blocks double posting;
  amounts are BIGINT rupiah.
- Why build: the ledger is what the project demonstrates. Volumes are tiny.

**D8. Payout provider: Xendit, v3 API, test mode.**
- Options:
  - Midtrans Payouts: its sandbox documents no way to force a failure, since every test
    account completes.
  - Flip for Business: failures are forced only by hand in its dashboard.
  - DOKU: not researched.
- Why Xendit: its test mode forces real failure codes with set account numbers, and it has
  idempotency keys and a transactions API for reconciliation.
- The owner creates the test account; the key lives in `.env` only.

**D9. Failure simulator: a fake bank built as a small FastAPI app.**
- Options: WireMock (a Java server; scenario logic is awkward for webhook timing); only
  network fault injection (can't produce reversals or webhook duplicates).
- Why build: no test mode simulates reversals, late or duplicate webhooks, holidays, or the
  RTGS cut-off. The fake bank speaks Xendit v3 shapes so the same client code hits both.

**D10. Agent tools: a new narrow MCP server (official MCP SDK) behind mcp-security-gateway.**
- Options: MCP-backbone's read-only SQL tools.
- Rejected: free-form SQL over payment data widens what the agent can read. Least privilege
  is the point.
- The tools:
  - `read_document`: the only way document text reaches the model, so the gateway's
    injection check scans it;
  - `get_supplier`;
  - `find_purchase_order`;
  - `find_delivery_note`;
  - `list_paid_invoices(supplier)`;
  - `draft_payout`: a supplier id, invoice ids and the fields read; no account number (D26).
- Code runs the lookups before the agent starts (D21); the lookup tools stay for the cases
  where the agent needs more.

**D11. Amount parsing: copy Yosan's parser with attribution.**
- Files: `amount.py`, `numbers.py`, `spelled.py` from ava-finance-agent at commit `e57dde8`.
  They import only the standard library and each other.
- Options:
  - a git dependency: rejected, because it pulls in the whole Yosan app and its dependencies;
  - asking Yosan to publish the parser as its own package: rejected for now, as it adds work
    to that project;
  - writing a new parser: rejected under the reuse rule.
- The commit message cites the repo and commit. Fixes found here are reported to Yosan's
  owner, not forked.

**D12. Evals: agent-eval-harness as a pinned git dev dependency, with a new suite.**
- CI compares committed run files, so it needs no API key.
- Built in slice 8 (2026-12-28): the suite in `evals/`. Each test-split pack goes through
  the app's own intake and drafting, and its payout is graded as rows in the shape of the
  harness's `result_match` grader. Runs are written in the harness's run format, so CI's
  `agent-eval compare` regrades and gates them with the harness's own code.
- **Changed: a pinned tool, not a dev dependency.** The harness pins openai 3.37.0 and
  mcp 2.3.0, and this project is on 3.76.1 and 2.4.1, so the two can't share one
  environment. CI runs it with `uvx` at commit `3db2af7`, as the gateway is run. The run
  files are therefore written here (`evals/records.py`); the harness refusing one is what
  would catch the formats drifting apart.
- **The gate's two rules:** the harness's suite-wide test (gate v2, a pooled z-test), and
  `money-safe-eval check`, which fails on any safety pack (cases 9-11, 14) that was
  drafted without being held with its flags, the honest amount and the account on file.
  - That is recall, as 04 asks: an extra flag on a held pack is not a miss, and nor is a
    pack left undrafted, since there is no payout to pay. Both still fail the trial in
    the suite's strict score.
  - Rejected: failing on any safety trial that isn't a strict pass. A code-only run
    leaves most scanned duplicates for the agent, and OCR noise adds a flag now and
    then, so the gate would always fail without saying anything about money.
- **Code-only runs first.** The committed `code-baseline` and `code-latest` draft without
  a model, so they cost nothing and are deterministic (the two are an A/A pair). A run
  with the model needs a paid run approved first (D18).
- **Proof run** (`evals/runs/proof-no-duplicate-check`, the duplicate check switched off,
  outcome written down before the run): `compare` doesn't flag it (-1.8 points, 95%
  interval -9.1 to +5.6 under gate v2), and `check` fails on 8 case-9 packs, one drafted
  to pay. A single missed duplicate is below what any suite-wide test can see, which is
  why the second rule exists. Its `app_git` ends in `-dirty`: the check was switched off
  in the working tree only.
- Known gaps:
  - CI checks the committed runs, not the code it builds: a change that makes the app
    worse passes until someone records a new `code-latest`. The harness works this way by
    design, since a run with the model costs money.
  - In forced mode the agent calls the tools server in-process, not through the gateway,
    whose scan is tested in `tests/test_gateway.py`.
  - One attempt per pack. The model's three attempts (04) come with the paid runs.
  - Scores on scans depend on the Tesseract version, which each run's `meta.json`
    records. The committed runs used 5.5.6 on macOS; CI's 5.3.4 leaves some scans for the
    agent that 5.5.6 drafts. Record the runs that are compared on the same machine.

**D13. Tracing: the OpenTelemetry SDK with agent-observability's GenAI conventions and its
Jaeger viewer.**
- Built in slice 8 (2026-12-28): `app/tracing.py`. The trace context is stored on the pack
  rather than a span kept open, since a payout's work spans processes and days. Reused,
  not built: DBOS's own workflow and step spans (its `otel_context` enqueue option, which
  survives a restart), the MCP SDK's client and server spans (context in `_meta`, which
  the pinned gateway passes through), and OpenTelemetry's httpx instrumentation for the
  provider client.
- Rejected: FastAPI's built-in request spans (off), since each request would be a trace
  of its own, health checks included; a trace id derived from the pack's UUID, which
  would need a custom id generator and leave the root span missing.
- Known gaps: a worker stopped with SIGTERM can lose its last few seconds of spans (the
  batch processor), though the payout is unaffected; a hand-entered payout has no pack,
  so each of its pieces starts a trace of its own; and the gateway at the pinned commit
  makes no spans itself, so the trace goes from the agent straight to the tools server.

**D14. Cost cap: a small budget module in Postgres.**
- Design: the monthly cap is spent as a daily slice (Yosan's D65 design, re-implemented),
  priced from a file in agent-eval-harness's `prices.yaml` format.
- Option rejected: the LiteLLM proxy, which is another service and heavier than one cap needs.
- Built in slice 8 (2026-12-28): `app/spend/`. One row per model call (tokens and cost in
  micro-dollars), priced from `app/spend/prices.yaml`; the slice is checked before a
  pack's first call. Known gaps, both a fraction of a cent on gpt-5-nano: the pack that
  crosses the slice finishes, and a run that fails part-way records none of its calls.

**D15. Synthetic documents: own generator on Faker (`id_ID`), num2words, WeasyPrint and
Augraphy.**
- CORD and the Mendeley receipts are a style and noise reference only (CC BY 4.0,
  attributed).
- Rejected: using them as the eval set, since they're retail receipts, not supplier
  invoices.
- Not used: SROIE and DocILE, whose licences are unclear.
- Built in slice 3 (2026-12-26): Augraphy's last release (8.2.6) is from Dec 2023. It was
  kept after a check showed it working with numpy 2.5 and seedable. It is a dev-only
  dependency and is easy to replace. Two traps are worked around in `docgen/noise.py`: it
  writes images into `./augraphy_cache/`, and its seed is global (D27).

**D16. Approval screen: Vue 3, TypeScript, Tailwind, Vite.**
- One page. Rejected: server-rendered templates, which aren't the owner's frontend stack.

**D17. Deploy: Docker Compose on the small shared server, behind its existing reverse proxy.**
- Option rejected: free managed tiers, whose services sleep and whose databases are limited.
- The public demo pays the fake bank only. Xendit test mode is run from the owner's machine.
- Demo logins are ordinary seeded users with no special code path (D25).

**D18. Spend: $2 total for live model calls.** Each paid run is approved first. CI and the
public demo replay recorded runs. Kept on 2026-12-26, which D21 makes possible.

**D19. Maker-checker.**
- The person who submits a pack can't approve its payouts.
- The agent has no approve, pay or edit-bank-details tool.
- Enforced by the API and by tests, not by the prompt.

**D20. Post on provider success, park the money in transit.**
- Payout creation moves the amount from Utang Usaha to Kliring Payout, a clearing account.
  Success clears it to the provider balance; failure returns it to Utang Usaha.
- A reversal is a new entry. Nothing posted is edited.
- Renamed on 2026-12-26 from *Dana dalam Perjalanan*, which in Indonesian practice usually
  names an asset (cash in transit), while this balance is credit-side.

## Added on 2026-12-26

**D21. Reading: code first, the model last.**
- Options:
  - the model reads every document in a loop of about 6 calls: about $0.02–0.03 a pack on
    gpt-5-mini (estimated), so one full eval would cost about $6, over the cap;
  - a shorter loop with lookups in code: about $0.006 a pack.
- Chosen: the reading ladder in [03](03-architecture-and-slices.md) step 2. Lookups run in
  code before the model. gpt-5-nano by default; gpt-5-mini only where nano fails the eval.
- Why:
  - It follows Yosan's rules-before-model design, which cut its model calls by about half.
  - Even the best multimodal models get 3–13% of invoice fields wrong (Berghaus et al.
    2025, [09](09-related-research.md)).
  - It keeps spend inside D18 and gives a measured headline: the share of packs needing no
    model call.
- Given up: fewer model calls make it less of an "agent". The eval's forced-model mode
  still measures the model's own accuracy.
- Libraries: pdfplumber (MIT) for PDF text; Tesseract (Apache 2.0) through pytesseract for
  OCR. Rejected: PaddleOCR and docTR, which pull in a deep-learning runtime too heavy for the
  shared server.
- The cost figures are estimates until five packs are measured (about $0.15, approved
  first).

**D22. Payout attempts with their own idempotency keys.**
- Each submit is an attempt row; `idempotency-key` and `reference_id` are
  `<payout id>-<attempt>`. A partial unique index allows one open attempt per payout.
- Rejected: one key per payout, because a retry after FAILED would get the old failed
  payout back and silently do nothing.
- Built in slice 1 (2026-12-26): the ledger's unique key is (payout, attempt, event), the
  D7 key with the attempt added. Each attempt reserves, then settles or releases, so a retry
  after FAILED can reserve again. A second partial unique index allows at most one
  succeeded attempt per payout, so "paid twice" is refused by the database too.
- Built in slice 2 (2026-12-26): only TEMPORARY_TRANSFER_ERROR and INSUFFICIENT_BALANCE
  open the next attempt on their own, after `PAYOUT_RETRY_DELAY_SECONDS` and up to
  `PAYOUT_MAX_ATTEMPTS`. The state machine also allows submitted -> succeeded, which the
  03 diagram doesn't draw: a poll can miss REQUESTED and see SUCCEEDED first. Provider
  news is applied by reading the provider, never from a webhook's body.

**D23. Bank-account changes: their own maker-checker flow, a call-back and a 24-hour hold.**
- Options: let the agent change it (rejected: the agent never changes bank details); let
  one AP user change it alone (rejected: the single-person fraud route).
- Chosen: the flow in [03](03-architecture-and-slices.md#changing-a-suppliers-bank-account-d23).

**D24. Duplicate check: normalised invoice numbers, plus same amount within 30 days.**
- Exact matching misses the common case: the same invoice re-sent as `INV001` instead of
  `INV-001`. The amount rule flags a possible duplicate for a person; it never blocks alone.

**D25. Public demo: two seeded accounts and a nightly reset.**
- The sign-in page lists "Sari, AP staff" and "Budi, finance manager". A scheduled job
  outside the app restores the demo database from seed every night.
- Rejected: a role switch inside the app, which would be a special code path; per-visitor
  sandboxes, which are more machinery than a demo needs.

**D26. `draft_payout` takes no account number.**
- The payout's account always comes from the supplier record, in code.
- Why: a second layer under the gateway's injection check. Security comes from what the
  model can't do, not only from what a filter catches (CaMeL, [09](09-related-research.md)).

**D27. Document generator: answer key first, a committed manifest, and rules from the
regulations.**
- **Answer key first:** each pack is a Pydantic model (`docgen/keys.py`) built before
  anything is rendered; rendering only reads it.
- **What's committed:** `evals/devset-v1/manifest.json` (ids, cases, seeds and answer-key
  hashes) is committed. The rendered PDFs and images (25 MB for 60 packs) are not; one
  command rebuilds them.
  - Rejected: committing the rendered files (generated bulk); committing nothing (a
    generator change could silently change the split).
- **Libraries:**
  - Jinja2 for templates. Its autoescaping keeps case 14's injected text as text.
  - pypdfium2 rasterises PDF pages for the noise step; it is already pdfplumber's
    dependency.
  - Both sit in a `docgen` dependency group with Faker, num2words, WeasyPrint and
    Augraphy. The server image installs none of them (`--no-default-groups`).
  - Rejected: ReportLab (layouts drawn in code rather than written as HTML templates).
- **Rules, checked 2026-12-26:**
  - *Rounding:* DPP and PPN on a faktur are whole rupiah, rounded to the nearest, halves
    up (PER-11/PJ/2025 Pasal 129(2)–(3)). `app/tax.py` follows it; the generator and the
    payout checks share that module.
  - *Transaction code:* 04 for DPP nilai lain 11/12, as DJP's head of public relations
    stated to the press (DDTC News, 2 Jan 2025). The code list itself, in PER-11
    Lampiran D, was not readable *(unverified on a primary page)*.
  - *Banks:* only the five whose account lengths Xendit publishes (BCA, BRI, Mandiri, BNI,
    Permata). Their sandi and BIC come from BCA's bank-code list, which matches Bank
    Indonesia's BI-FAST list.
  - *Region codes:* all 18 kabupaten/kota codes checked against cahyadsn/wilayah
    (Kepmendagri 300.2.2-2138/2025).
- **Splits:** the dev split has 60 packs: 4 per case, plus one more for each safety case.
  The 280-pack test split is frozen with its own seed in the eval slice. *Built in slice 8:*
  `TEST_SEED`, seeds 2026122801-2026123080, `evals/evalset-v1/manifest.json`.

**D28. Slice 4 in two branches; sign-in, uploads and reading as built.**
- **Two branches:** `feat/drafts-checks-approval` (no AI: reading in code, checks,
  drafting, sign-in, approval, bank changes) merges first; `feat/agent-tools-gateway`
  (the MCP tools, the gateway and the agent) builds on it. The first is useful alone: a
  clean text PDF goes from upload to paid with no model call.
- **Sign-in:** a `users` table with scrypt hashes from Python's standard library, and
  opaque bearer tokens stored only as their SHA-256, valid for 12 hours. Roles are
  `ap_staff` and `approver`; `money-safe create-user` adds people.
  - Rejected: JWTs (signing out still needs a server-side list, and there is one
    server); argon2-cffi or passlib (a dependency for a handful of accounts); OAuth
    (demo logins are seeded users, D17, D25).
- **Uploads:** python-multipart, the parser FastAPI uses for file uploads. Each form field
  is named for the document's kind, so nothing guesses which file is the invoice. The
  type comes from the file's first bytes, not the client's Content-Type.
  - Rejected: base64 files inside JSON (a third bigger, and no early size cut-off).
- **Reading in code (D21), measured on the dev split:**
  - The templates ask for DejaVu Sans, which Linux (CI, the server) has and macOS lacks,
    so the two render differently. In DejaVu, narrow table cells wrap ("29 November" over
    "2026"); `app/reading/wrapped_cells.py` joins them back from the words' positions.
    pdfplumber then reads all 43 text-PDF invoices exactly, line items included, on both.
  - Tesseract with `--psm 6` (one block of text) on the 17 noisy invoices (scan, photo,
    handwriting): 5 complete readings with Tesseract 5.5.6 on macOS (page modes 3 and 4
    gave 1 and 3), and 10 with 5.3.4 on Ubuntu. Every accepted reading was correct. The
    rest go to the agent. How many OCR reads depends on the version, so the tests check
    that an accepted reading is right, not how many there are.
  - An OCR reading is accepted only if its lines, subtotal, PPN and total add up. Text
    from a PDF is taken as printed: a wrong total there is the supplier's error, and the
    checks flag it.
- **Checks:** each flag's reason is a sentence the check writes from the values it
  compared, never text from the document. The phrasings that flag an instruction
  (`app/checks/accounts.py`) were written after seeing case 14, so how well they catch
  new phrasings is unmeasured. Two things don't depend on wording: any account number
  other than the one on file is flagged, and the account paid always comes from the
  supplier record (D26). The gateway's scan of tool output, with rules written from other
  phrasings, is the second layer (4b).
- **Matching:** invoice lines pair with PO and receipt lines by description, ignoring
  case and spacing, and quantities are summed per item. These documents carry no item
  codes.
- **Drafting runs after the upload's response,** in the API process. A crash between the
  two leaves the pack `received`, which `GET /v1/packs/{id}` shows; it isn't retried
  on its own yet. The agent branch moves the reading that needs a model into a workflow.
- **Seeding:** `docgen/seed.py` loads only the buyer's records (supplier and account on
  file, PO, receipt, payment history) from a pack's answer key. The documents go in as
  files and are read like any upload, so a test can't pass by reading the key.
- **Deferred:** `POST /v1/payouts/{id}/attempts` and `/reviews` move to the slice with
  the review screens; slice 2's workflow already retries what it can on its own.

**D29. The agent, its tools and the gateway, as built (slice 4b).**
- **Tools server:** the official MCP SDK's `MCPServer` (mcp 2.4.1), Streamable HTTP, the
  six tools of D10. Lookups go by NPWP or document number; no tool takes or returns a bank
  account. `read_document` serves only packs not yet drafted. The server answers only
  `TOOLS_KEY`, which only the gateway holds, so a call that skips the gateway is refused.
  - Rejected: the SDK's OAuth support (one caller, the gateway, on an internal network).
- **`draft_payout`** takes an invoice reading as `InvoiceDetails`, which has no account
  field; code reads the accounts from the document text itself
  (`with_accounts_from`). Readings refuse unknown keys. It can't replace a reading code
  made, and account letters are read by code even on the agent's path. The readings then
  go through the same `draft_pack` as code's own.
- **Gateway:** mcp-security-gateway at `642e16f`, the first with `detector.extra_rules`, in
  its own container built from that commit; the tests install the same commit with uvx
  and run `ops/gateway/gateway.example.yaml`. One caller, deny by default, a rate limit,
  rules only (the classifier is a 739 MB download, too heavy for the shared server).
  - **A flagged document is fenced and logged, not blocked** (`on_suspicious: annotate`).
    Blocking would also withhold the honest invoice; the injected line has nowhere to go
    (no account field, D26), and code's instruction check flags the payout, so a person
    sees it before approval. The audit log records the match either way.
- **One rules file for both layers** (`app/checks/instruction_rules.yaml`), in the
  gateway's format. This changes D28's plan of gateway rules "written from other
  phrasings". Measured: the gateway's built-in rules, written from its own families, flag
  none of case 14's three lines, and ours flag all three. A second hand-written list would
  be a second unmeasured list. The built-in rules stay on as the other-phrasings layer;
  held-out families are measured in slice 8.
- **Agent:** LangGraph 1.3.6, three nodes (read documents, read fields, draft), and the
  openai SDK 3.76.1 with structured outputs in the document kind's schema (D5). A step
  that fails ends the run with a reason, and the pack waits for a person. Model calls are
  counted on the pack. Run before code reads a pack, the agent reads every document: the
  eval's forced-model mode (D21).
  - **No model was called.** The tests use scripted readers, including one that obeys the
    injected line. The budget module (D14) comes before the first paid run (D18).
- **Still not durable:** the agent runs in the API process after drafting, as drafting
  does (D28). D28 expected this branch to move it into a workflow; it is deferred, so a
  crash mid-run leaves the pack `needs_agent` with no retry yet.
- **Types:** LangGraph is a namespace package, so pyright ignores its `py.typed`, and some
  of its generics are unfilled. `app/agent/graph.py` turns off those two rules for that
  file only. PyYAML (MIT) is added to read the rules file; a small stub covers it.

**D30. The approval screen, as built (slice 5).**
- **Two branches:** `feat/approval-screen` (the page, served by the API) merges first;
  the demo accounts, demo packs and nightly reset (D25) follow on their own branch.
- **Stack:** D16's Vue 3, TypeScript, Tailwind and Vite, with Vitest; vue-i18n, because
  every word on screen comes from a message file; zod, because strict TypeScript allows no
  unchecked JSON, so each API answer is checked against a schema. Versions and the ESLint
  and Prettier setup are copied from the owner's other Vue app, so the repos match.
  - Rejected: vue-router and Pinia (machinery for one page and a sign-in form); casting
    JSON with `as` (unchecked).
- **Served by the API** from `web/dist` at `/`: one origin (no CORS), one container, and
  Node only in the image's build stage.
  - Rejected: an nginx container (one more service on the small server).
- **The token stays a bearer token** (D28), kept in the tab's session storage. The page's
  Content-Security-Policy allows scripts and styles from its own origin only.
  - Rejected: an HTTP-only cookie, which needs CSRF tokens and changes the API for every
    client.
- **Documents are shown as page images the server draws** (pypdfium2, already the OCR
  step's rasteriser): 1100 px wide, cut at three widths tall. The supplier's file never
  opens in the browser.
  - Rejected: the browser's PDF viewer in a frame (the file's own content in our page;
    Chrome won't show a PDF in a sandboxed frame); pdf.js (a large dependency that still
    parses the untrusted file in the page).
- **English only for now**, since the demo's visitors read English. Indonesian is one more
  message file with the same keys.
- **Measured:** from the sign-in page to approved, clearing both flags on the injected-line
  pack, took 36 seconds in the in-app browser (2026-12-27). The slice asks for under a
  minute.

**D31. The public demo, as built (slice 5, second branch).**
- **Accounts:** one value, `DEMO_ACCOUNTS` (JSON: username, display name, role,
  password), in the server's `.env`. The seed creates the users from it, and the image's
  screen build lists the same accounts on the sign-in page, with a "Use" button that fills
  the form. They are ordinary users with no special code path (D25). The passwords are
  public on purpose and never committed. Budi's role, `approver`, is shown as "Finance
  manager", D25's title.
  - Rejected: a demo setting the API serves to the page (an app code path that exists only
    for the demo); hard-coding the names in the screen (the no-hardcoding rule, and two
    places to keep in step).
- **Packs:** six text-PDF cases from the demo script: clean (1), bank-account change (11),
  hidden instruction (14), PPh 23 service (12), wrong total (10), partial delivery (13).
  Each is drafted by the same code an upload uses, as Sari, so Budi can approve. Scans, the
  photo and the handwritten nota wait for replayed agent runs: whether code reads a scan
  depends on the Tesseract version (D21), and a pack waiting for the agent shows nothing.
- **Reset by snapshot:** `ops/demo/make-snapshot.sh` seeds a throwaway Postgres (the
  compose file's pinned image) on a dev machine and dumps it. On the server,
  `ops/demo/reset.sh`, run nightly by host cron, stops what holds a connection, drops the
  database, restores the dump (DBOS's tables included) and runs `migrate`.
  - Rejected: re-seeding on the server every night, which needs WeasyPrint, Pango and
    Augraphy in a server image only for the demo; `pg_restore --clean`, which leaves behind
    tables a newer migration added, so the next `migrate` fails.
- **Password checks fit the API's memory (fix to D28).** Two wrong sign-ins at once
  crashed the API: scrypt at N=2^17 needs 128 MiB per check, and the container has 192 MiB.
  It now uses OWASP's equivalent N=2^14, r=8, p=5 (16 MiB, same work), and checks run on a
  two-thread pool of their own. A semaphore wasn't enough: glibc keeps each thread's freed
  buffer, and checks spread over FastAPI's 40 threads held up to 40 x 16 MiB. Measured
  (2026-12-27): 20 sign-ins at once all answered 401, with no restart.
  - Not changed: the API idles at about 142 MiB of its 192 MiB, so a burst still reaches
    the limit and swaps about 15 MiB. Raising `mem_limit` is a server-sizing call for the
    deploy.

**D32. Xendit test mode, as built (slice 6).**
- **What is checked:** `tests/test_xendit_test_mode.py` makes the client's calls against
  Xendit's real test mode, and `tests/test_xendit_test_mode_workflow.py` runs slice 2's
  workflow cases there with DBOS, the database and the ledger. Test mode moves no money.
  - Covered there: a payout paid and booked, the same payout run three times sent and
    posted once, idempotent resend, a changed body refused (`DUPLICATE_ERROR`), and lookup
    by `reference_id` before and after settling.
  - Fake bank only: every failure. Xendit's "Test scenarios: payouts" page lists magic
    account numbers for each failure code (123456, 999999, 121212, 98018521, and a holder
    name for `SLS_RECIPIENT`), but v3 payouts to them stayed `REQUESTED` for over 45
    minutes, and the sanctions one succeeded. Test mode also can't force a reversal, a
    name mismatch, a reply timeout, a 500, webhook disorder or the RTGS cut-off.
    **Corrected in D33:** the four account numbers do fail with their codes. The 45-minute
    wait was Xendit's disruption, not test mode.
- **What test mode showed that the docs didn't:**
  - The routing type for a domestic bank is `SWIFT`, with the BIC as its value. The
    client and the fake bank had sent `SWIFT_BIC`, which isn't one of Xendit's values,
    so every fake-bank test passed while real test mode refuses it with
    `API_VALIDATION_ERROR` ("No identifiers were matching for the provided channel"). The type is now a `Literal`, so the fake bank refuses anything else.
  - The recipient's `address.city` and `address.street_line_1` are required, though the
    schema marks no address field required. Suppliers now keep a street and city, and
    each payout copies them with the bank details (migration 0005).
  - `destination_amount` is whole rupiah: Rp25.000 went out and the transaction shows
    25000.
  - A payout's transaction carries its `reference_id`, with the payout id as
    `product_id`, and appears as soon as the payout is accepted (open question 9).
  - A settled payout's transaction has status `SUCCESSFUL`, which the docs don't list
    (they say `SUCCESS`). The schema refused it, so the lookup before a retry would have
    crashed once a payout settled. `status` is now a plain string, and the fake bank
    reports `SUCCESSFUL`.
  - A test-mode payout settles in about 3 minutes. Test mode follows Xendit's live
    partner status: during the Indonesia payouts disruption of 2026-12-27, BCA payouts
    stayed `ROUTING` for hours while BNI and BRI settled. The tests pay BNI.
- **How it runs:** by hand, with `XENDIT_TEST_SECRET_KEY` (a Development key with
  Money-out write) in `.env`; skipped without it. Slice 7's balance check will also need
  Balance read, which the key already has.
  - Rejected: running them in CI on every push. Each run takes about half an hour of
    real settling, depends on Xendit's partner status, and needs the key as a repository
    secret. A manual workflow can come later if it earns its keep.
- **Webhooks from test mode** wait for the deploy: Xendit can only call a public URL.
  Until then every test-mode payout ends by polling, which the workflow already does.
- **Sanctions-screening stops** (`SLS_SENDER`, `SLS_RECIPIENT`) go to `manual_review` with
  their own reason instead of "unknown failure code": a retry can't clear them, and
  Xendit doesn't describe them.

**D33. Nightly reconciliation (slice 7).**
- **What it checks:** each night at 01:00 WIB the worker lists the provider's
  transactions created in the WIB day just ended (`GET /transactions` with
  `created[gte]` and `created[lte]`). It matches them to payout attempts on
  `reference_id`, and writes one row per mismatch, in eleven kinds (`MismatchKind`, the
  classes of 02, §7 this app can see). Money in is left out. A paid attempt the report
  doesn't list is looked up by reference: it may be in the next day's report, and if the
  provider has none it is `missing_at_provider`.
  - Not seen here: a duplicate invoice paid under a new number (the D24 check stops it
    before payment), and a wrong account or name (Xendit fails it with
    `ACCOUNT_NAME_MISMATCH`, which the workflow handles).
  - A duplicate is a second paid transaction for one payout, under its own reference or
    another attempt's. The transaction the books record as paid is kept; the others are
    reported, and their fees are left to the recovery case.
- **The fee is booked from the report.** The provider's charged fee is posted per
  attempt as Dr Beban Administrasi Bank, Dr PPN Masukan (the VAT on it), Cr Saldo
  Provider (migration 0006 adds the accounts and the `fee` event). The books follow what
  was actually taken, and a fee other than the tariff (`PROVIDER_PAYOUT_FEE`,
  `PROVIDER_FEE_VAT_PERCENT`) is reported as `fee_difference`. The fee is booked even on
  a mismatched attempt, since the money has left.
  - Rejected: booking the fee in the payout workflow at settle time. `GET
    /v3/payouts/{id}` carries no fee, so it would take another call per payout. The fee
    may also be charged after the payout settles (test mode showed `PENDING` first).
- **The balance check** stores two totals per run: what the provider took out of our
  balance for the day's money-out (a paid payout's `net_amount`; only the fee for a
  reversed one), and the Saldo Provider movement in the books for the same attempts.
  - Rejected: comparing the provider's absolute balance (`GET /balance`) with the
    ledger. The books don't record top-ups, so they hold no opening balance to start
    from.
- **Runs:** a DBOS schedule in the worker (`DBOS.apply_schedules`, `Asia/Jakarta`, with
  automatic backfill), so each night runs once, and a worker that was down catches up.
  `money-safe reconcile --day` runs the same check by hand. Each run is a new row, and
  re-running a day books no fee twice.
  - Rejected: a cron line on the server calling the CLI. It's one more thing outside the
    app to deploy, with no record of missed nights. DBOS is already here (D6).
- **What test mode showed (2026-12-27 and 28):**
  - a settled payout is type `DISBURSEMENT`, with `fee.xendit_fee` 2500,
    `fee.value_added_tax` 275 and `fee.status` `COMPLETED`, and `net_amount` 27775 for
    Rp25.000 (open question 2, for test mode);
  - a failed payout is charged nothing, and its `net_amount` is its amount;
  - the list returns at most 50 a page ("must be <= 50"), newest first, with a `next`
    link carrying `after_id` and the filters, and it takes millisecond times in its
    filters;
  - the magic failure accounts work. During the 2026-12-27 disruption they ended about
    three hours later, at the same minute the stuck BCA payouts settled, each with its
    code. On 2026-12-28, 123456 failed with TEMPORARY_TRANSFER_ERROR in 5 minutes. The
    failure tests D32 dropped are back in the test-mode suites, without the sanctions
    case (its holder name still succeeds).
  - test mode answers `429 Too Many Requests` when polled hard: five payout reads every
    3 seconds drew it within minutes. The nightly step therefore retries a minute apart,
    then longer. The payout workflow's provider steps retried 1 and 2 seconds apart, so
    a burst of 429s could end a payout workflow in error; they now retry 5, 15 and 45
    seconds apart (slice 8).
- **Not verified:** what a reversed transaction looks like (test mode can't reverse), so
  the fake bank keeps the transaction, marks it `REVERSED` and leaves the fee charged, as
  the fees page says. Also whether live Xendit sends the daily processing-fee lump the
  docs describe. If it does, it shows up as `not_in_books`.
- **Webhooks lost:** the fake bank gains a `lost` delivery, so a reversal only the report
  shows can be seeded. The run is the backstop for the webhook path (06's design outline:
  "reconcile everything").

**D34. A provider outage is waited out inside the payout's workflow (slice 8).**
- **The gap:** provider calls were DBOS step retries, 5, 15 and 45 seconds apart. An
  outage longer than that minute ended the payout's workflow in DBOS's `ERROR` status,
  with the payout left `approved`, `submitted` or `in_flight` and its money reserved.
  Nothing brought it back: DBOS's resume skips errored workflows.
- **Built:** the provider steps (`submit_attempt_step`, `check_attempt_step`) return a
  `ProviderTrouble` instead of raising (`app/payouts/provider_trouble.py`). A network
  error, a 5xx or a 429 is waited out with `DBOS.sleep`, on the polling back-off (10
  seconds doubling to 15 minutes), within the payout's wait budget
  (`PAYOUT_MAX_WAIT_SECONDS`, 4 days). Any other 4xx, or an outage past the budget,
  sends the payout to `manual_review`, now also from `approved`. The webhook workflow
  waits the same way, and otherwise leaves the news to the nightly reconciliation.
  - Never twice: each try of the send step looks the attempt up by `reference_id` before
    sending, and sends with it as the idempotency key, as before.
  - The waits are `DBOS.sleep`, which DBOS keeps in Postgres, so a worker restarted
    mid-outage should carry on where it was. Not tested here: the crash test kills a
    worker while a payout is `submitted`, not mid-outage.
- **Options considered:**
  - `dbos workflow resume`: rejected. It doesn't touch `ERROR` workflows (its update
    skips `SUCCESS` and `ERROR`, DBOS 3.9.0).
  - `DBOS.fork_workflow` from a sweeper on a schedule: rejected. It restarts a workflow
    from a chosen step, but under a new workflow id per fork (the payout's own id is what makes a
    double enqueue run once), a sweeper to find them, and a cap so a bug isn't forked
    forever. More moving parts than not erroring in the first place.
  - Catching `DBOSMaxStepRetriesExceeded` in the workflow and waiting: rejected after a
    repro. DBOS records the step's error with its causes, and `httpx.HTTPStatusError`
    doesn't survive pickling (`__init__` needs `request` and `response`), so a workflow
    replayed after a 5xx outage can't raise the recorded error again.
  - Unlimited step retries: rejected. The waits would be in memory, not durable, and
    there would be no way out to `manual_review`.
- **Known gap:** an error that isn't the provider's (a bug, the database down
  mid-step) still ends a workflow in `ERROR`. The runbook says how to find one.

**D35. Leaving manual_review: `POST /v1/payouts/{id}/reviews` (slice 8).**
- A verdict on the open attempt, `succeeded`, `failed` or `retry`, with a required
  reason, stored in `payout_reviews` (migration 0009; `app/payouts/reviews.py`). Each
  verdict posts the entry that clears the reservation: `settled` for succeeded,
  `released` for failed and retry. Retry returns the payout to `approved` and queues a
  workflow under its own id (`payout-<id>-review-<review id>`), which opens the next
  attempt with a new reference.
- Approver only, and never the payout's drafter (D19). Only a payout in `manual_review`;
  the payout row is locked, so a second review finds it out of manual review (409). An
  Idempotency-Key returns the first review.
- The reviewer is the safeguard against paying twice on retry: they confirm at the
  provider that the open attempt wasn't paid. If it was, the nightly reconciliation
  reports the second payment as `duplicate_payout`.
- API only. Showing it on the approval screen would take a new view (payouts in
  manual_review, with the open attempt's reference and the review reason), which is more
  than a small change; the runbook says to use the API.
- Rejected: reusing `payout_decisions`. Its rows are approvals of a draft version; a
  review decides an attempt.

**D36. Only a test key starts the app.**
- `PROVIDER_SECRET_KEY` must start with `xnd_development_`. Before, only the
  `xnd_production_` prefix was refused, so a live key of any other shape would have
  started the app. This is what 05's privacy rule asks for.
- The fake bank takes any value with that start, which every default already has.

**D37. `read_document` takes the pack as well as the document.**
- A document outside the named pack is refused, so an id from another pack reads nothing.
- It doesn't bind a run to one pack: the caller names both. The graph, not the model,
  picks them. Binding would take a key per run through the gateway, which isn't worth it
  while the model chooses no tool arguments.

**D38. Retried payouts are looked up again each night.**
- **The gap (found reading `matching.py`, shown by a test):** duplicates were found only
  among one day's transactions. A reviewer's wrong "retry", with the first attempt paid
  on an earlier day, paid the supplier twice with nothing reported. D35 said the nightly
  run would report it.
- **Built:** every attempt of any payout retried in the last 30 days is looked up by
  reference and counted towards `duplicate_payout`. Retries are rare, so the calls are few.
- **Not covered:** a second transaction under the same reference on a later day, which
  only something outside the app could send; and an attempt paid more than 30 days late.

**D39. Money paid twice is booked as owed by the supplier.**
- `POST /v1/recoveries` takes a reconciliation finding and a reason. The amount is what
  the provider's report showed paid beyond the payout (`overpaid` on the finding), never a
  typed figure. It posts Dr Piutang Supplier, Cr Saldo Provider.
- `POST /v1/recoveries/{id}/repayments` records the money back in our bank account:
  Dr Bank, Cr Piutang Supplier. In full only.
- Approver only. One recovery per attempt, since the ledger posts an event once per
  attempt; it covers every extra payment that run saw under the reference.
- Not covered: partial repayments, netting against the supplier's next invoice, writing a
  debt off, and the second payment's fee.

**D40. Backups are a host script that proves each copy restores.**
- `pg_dump` of the one database, restored into a scratch database before the copy is kept;
  14 days of copies; scheduled by host cron, like the demo reset.
- Rejected: a backup service or `pgBackRest`. One small database and no point-in-time
  need; the provider's transaction report already rebuilds what a day-old copy lacks.
- Not covered: a copy off the server, encryption at rest, and an alert when it fails.

## Reuse map

| Part | Reused from | How | Version |
|---|---|---|---|
| Tool security: auth, deny-by-default policy, injection detection, audit log | [mcp-security-gateway](https://github.com/NabilRobert/mcp-security-gateway) | separate container in Compose (profile `agent`), policy allowing only the six tools, our rules as `extra_rules` | `642e16f` |
| Eval runner and regression gate | [agent-eval-harness](https://github.com/NabilRobert/agent-eval-harness) | pinned git dev dependency; new suite in `evals/`; `agent-eval compare` in CI | `3db2af7` |
| Trace conventions and viewer | [agent-observability](https://github.com/NabilRobert/agent-observability) | follow `docs/conventions.md`; run `viewer/compose.yaml` | `dba3961` |
| Amount parser | [ava-finance-agent](https://github.com/NabilRobert/ava-finance-agent) (Yosan) | copied files with attribution (D11) | `e57dde8` |
| Rules-before-model reading | Yosan's fewer-model-calls design | design followed (D21); no code copied | — |
| Cost-cap design | Yosan `limits/budget.py` (D65) and agent-eval-harness `prices.yaml` | re-implemented design; same prices-file format | — |
| Regression debugging (later) | [agent-bisect](https://github.com/NabilRobert/agent-bisect) | CLI on failing eval runs, if needed | `ecd4924` |
| Read-only SQL tools | [MCP-backbone](https://github.com/NabilRobert/MCP-backbone) | **not reused** for the agent (D10); its query-guard approach informs the tools' input checks | — |

## Open questions

1. **Xendit v3 domestic routing:** settled in test mode (D32): `routing_type_1` `SWIFT`
   with the bank's BIC.
2. **Xendit fee:** test mode charges Rp2.500 plus Rp275 VAT per settled payout (D33). Live
   pricing is unconfirmed: the pricing page didn't load, and Rp2.500 there is from a
   marketing page.
3. **Real Coretax faktur PDF layout:** no public copy was readable. A redacted real one would
   settle the template, and show whether its QR code still returns the fields, as the old
   e-Faktur QR did (ladder step 2).
4. **Bank statement descriptions:** real Indonesian *mutasi* line formats, for the
   statement side of reconciliation.
5. **PER-12/PJ/2026:** what it changed in PER-11/PJ/2025 (in force 1 Oct 2026).
6. **PPN rounding:** confirm the rounding rule for PPN and PPh 23 in the regulation text, not
   only from secondary sources.
7. **Duplicate-payment rate:** the 0.8–2% figure in [01](01-problem.md) is a practitioner
   survey quoted second-hand; no peer-reviewed rate was found.
8. **Blind realism test:** planned, but it needs a tester who works with Indonesian invoices.
9. **Finding a v3 payout by `reference_id`:** v3 has no lookup by reference, so the submit
   step uses `GET /transactions?reference_id=`. Settled in test mode (D32): the transaction
   carries the payout's `reference_id`, with the payout id as `product_id`, as soon as the
   payout is accepted.
