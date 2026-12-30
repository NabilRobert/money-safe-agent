# Privacy

What data this project holds, where it goes, and what would have to change before it
touched real data. The spec is [05](planning/05-run-it-proof.md#privacy-note-docsprivacymd).

## The data is synthetic

- Every supplier, buyer, invoice, tax ID and bank account comes from the generator
  (`docgen/`, D27). None is a real company's or person's.
- Every generated page carries the footer "CONTOH / SINTETIS — dokumen buatan, bukan
  tagihan asli" (example / synthetic: a made-up document, not a real bill), from
  `docgen/templates/base.html.j2`.
- People's names come from Faker's Indonesian locale, so a generated name can match a
  real person's by chance. It is never paired with that person's tax ID or account.
- Money moves only in the fake bank (`fakebank/`) or Xendit test mode, which moves none.

## What the app keeps

- **Documents:** each uploaded file's bytes, in Postgres (`documents.content`), and the
  text code read from it (`document_reads`). Nothing deletes them yet.
- **Payouts and the ledger:** the supplier's name, account and amounts. Ledger entries are
  append-only and are never deleted.
- **Model calls:** tokens and cost per call (`model_calls`), never the prompt or the
  answer.
- **Traces:** ids, statuses and counts. A check's span records its flag codes, not its
  reasons, because a reason can quote a document (`app/checks/run.py`).

## What the model sees

- **Only text, never the image.** The model gets the text code extracted from a document
  (the PDF's own text, else OCR) and asks for that document kind's fields
  (`app/agent/reader.py`). An invoice's schema has no account field (D26), so the model
  can't supply one.
- **Only through the tools.** The agent reaches documents through `read_document` and the
  other five tools, behind the gateway (D10). The gateway allows only those six tools,
  scans every result for injected instructions, and limits the agent to 60 calls a minute.
- **One pack at a time.** The agent is given its pack's document ids, and
  `read_document` takes the pack's id too: a document outside that pack, or in a pack no
  longer waiting to be drafted, is refused (`app/tools/lookups.py: text_of_document`,
  D37). The caller names both ids, so this stops a mix-up or a stray id, not a caller who
  holds another pack's ids. The graph, not the model, chooses them.
- **Where it goes:** the model runs at an OpenAI-compatible endpoint (D5), by default
  through a third-party proxy (`MODEL_PRICE_ID`). Anything the model reads leaves this
  server. CI and the tests use a scripted reader and send nothing.

## What the audit log keeps

The gateway's log (`/var/log/mcp-gateway/audit.jsonl`, hash-chained) records each call's
tool, caller and arguments, with secrets redacted, and each result's scan outcome and the
ids of the rules that matched. It never records a tool's output, so no document text.
`draft_payout`'s arguments are the fields read from the invoice (number, amounts, NPWPs),
so those do appear.

## Secrets

- The Xendit key, the webhook token, the gateway and tools keys and the model key live
  in environment variables (`.env`, which git ignores). `.env.example` has placeholders
  only.
- Only a test key starts the app: a `PROVIDER_SECRET_KEY` that doesn't start with
  `xnd_development_` is refused at start-up (`app/settings.py: require_test_key`, D36), so
  a live key, or a key of an unknown shape, can't be used by mistake.
- The tools server's key is held by the gateway alone; the agent only has its own key to
  the gateway.
- A settings error names the settings that are wrong, not their values, so a bad key
  isn't printed.

## Before real data

If this ever ran on real suppliers' data, Indonesia's personal data protection law (UU
No. 27 Tahun 2022) would apply. A sole trader is a person, so their name, tax ID (often
their NIK), phone and bank account are personal data. This is a list of work, not legal
advice:

- **A legal basis** for each use: paying a supplier is a contract, but sending their
  documents to a model provider needs its own basis, and the supplier told.
- **Transfers abroad:** a model endpoint outside Indonesia is a cross-border transfer,
  which the law allows only under its conditions. A model hosted in Indonesia, or no
  model on documents with personal data, avoids it.
- **Retention:** a time limit on stored documents and readings, and a job that deletes
  them. Tax law keeps the books for ten years, so ledger entries stay; the documents
  needn't.
- **Requests from the people in the data:** a way to show, correct and delete what is
  held about a person, short of the ledger entries the law requires to keep.
- **Breach notice:** a written notice to the people affected and to the authority within
  3 × 24 hours of finding a breach, and a runbook section for it.
- **Access:** sign-in per person with roles already exists (D19); it would need logging
  of who viewed which document.
