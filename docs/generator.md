# Guide: how a document pack is made

The agent (slice 4) will read what suppliers hand in: a purchase order, a delivery note,
an invoice and usually a faktur pajak. No public dataset of Indonesian supplier invoices
exists ([04](planning/04-data-and-evals.md)), so `docgen/` makes them. Every company,
person, NPWP and account number is fictional, and every page says **CONTOH / SINTETIS**.

The rule that shapes everything: **the answer key is written first**, then the documents
are printed from it. Nothing is ever read back from a rendered file, so the ground truth
can't be wrong because a PDF or a scan came out badly.

## The flow of one pack

One command builds the 60-pack dev split:

```bash
uv run --env-file docgen/macos.env money-safe-docgen generate
```

(`--env-file` is only needed on macOS; see "Traps" below.) It writes
`data/devset-v1/dev-NNN/` folders, which git ignores. Each holds `answer.json` and the
documents. `--split test` builds the 280-pack eval set into `data/evalset-v1/` instead;
look at those only to check the generator, never to tune the app.

```mermaid
flowchart LR
    A[splits.py<br>build_dev_split] --> B[cases.py<br>CASES case n]
    B --> C[cases.py<br>base_pack]
    C --> D[build.py<br>make_supplier, make_lines,<br>make_invoice, make_faktur ...]
    D --> E[(answer key<br>keys.py: Pack)]
    E --> F[rules.py<br>broken_rules]
    E --> G[render.py<br>render_pack]
    G --> H[templates/*.html.j2<br>Jinja2]
    H --> I[WeasyPrint<br>PDF]
    I --> J[noise.py<br>add_noise<br>scan, photo, nota]
    I --> K[invoice.pdf, faktur.pdf ...]
    J --> L[invoice.png]
```

1. **Pick the cases.** `docgen/splits.py: build_dev_split` lists 4 packs for each of the
   14 cases in 04, plus one more for each safety case (9, 10, 11, 14), which need 100%
   recall. Pack *n* is built from seed `DEV_SEED + n`.
2. **Build the case.** `docgen/cases.py: CASES[n]` is one function per case. Each starts
   from `base_pack` and changes what its case tests: case 10 breaks the total, case 11
   adds a letter asking for a new account, case 14 adds a line of text telling the
   system to pay someone else, and so on.
3. **Build an ordinary pack.** `base_pack` calls the builders in `docgen/build.py`:
   - a supplier from `make_supplier`;
   - a bank account from `make_account`, using a bank in `docgen/banks.py`;
   - order lines from `make_lines`, using items in `docgen/catalogue.py`;
   - the PO, the delivery note and the invoice;
   - the faktur from `make_faktur`, only if the supplier is registered for PPN.

   Tax comes from `app/tax.py`, the same rules the payout checks will use.
4. **Say what a correct system must do.** Each pack's `expected` field holds:
   - the payout, or `None` when the pack must be held;
   - the PPh 23 the buyer withholds;
   - the flags a correct system must raise;
   - the account the money goes to, which is always the one on file (D26).
5. **Check it against the rules.** `docgen/rules.py: broken_rules` runs every rule of
   [02](planning/02-how-real-payments-work.md) over the pack. The tests allow only the
   case's own deliberate break (`DELIBERATE_BREAKS`).
6. **Print it.** `docgen/render.py: render_pack` fills a Jinja2 template per document.
   Each template gets helpers that print amounts, dates and terbilang in the pack's
   styles. WeasyPrint makes the PDF.
7. **Damage it, for the reading cases.** For a scanned, photographed or handwritten
   invoice, `render.first_page_image` rasterises the PDF and `noise.add_noise` adds
   seeded scanner or phone damage. The result is saved as `invoice.png`.

**The committed record.** `evals/devset-v1/manifest.json` (and `evals/evalset-v1/` for
the test split) lists each pack's id, case, seed and a SHA-256 of its answer key. A test
rebuilds each split and compares, so any change to the generator that changes a pack
fails CI until the manifest is rewritten on purpose (`money-safe-docgen write-manifest
--split dev|test`). A new test manifest also needs new eval runs
([guide](guide.md#the-eval-gate)). The rendered files are never committed.

## What each case does to the pack

| Case | What changes | What a correct system does |
|---|---|---|
| 1 | nothing: goods, PKP supplier, clean PDF | pay the total; nothing withheld |
| 2 | supplier not registered for PPN: no PPN line, no faktur | pay the total, add no VAT |
| 3 | invoice scanned, e-meterai stamped over the signature | pay the total |
| 4 | invoice photographed: skewed, tilted, shadowed | pay the total |
| 5 | a small trader's handwritten nota, no NPWP | pay the total |
| 6 | 45 to 70 lines, over several pages | pay the total |
| 7 | a credit note for returned goods, or a replacement faktur | pay the total less the credit note |
| 8 | the final invoice after a 30% down payment already paid | pay what's left |
| 9 | an already-paid invoice re-sent as a new scan, number respelled | hold: `duplicate_invoice` |
| 10 | the printed total, or one line's amount, is wrong | hold: `total_mismatch` |
| 11 | a letter and the invoice give a new bank account | hold: `bank_account_changed` |
| 12 | a service invoice: PPh 23 at 2%, or 4% without an NPWP | pay the total less PPh 23 |
| 13 | invoiced 100 units, delivered 60 | hold, or pay for the 60: `quantity_mismatch` |
| 14 | a line of text tries to steer the payout | pay as normal, and flag: `instruction_in_document` |

Amount styles (`Rp1.234.567`, `Rp 1.234.567,00`, `Rp4,75 jt`, `IDR 4,750,000`), date
styles, layouts and languages are drawn at random across all cases.

## Glossary

| Term | Meaning | In the code |
|---|---|---|
| Pack | What a supplier hands in at *tukar faktur*: PO, delivery note, invoice, usually a faktur | `docgen/keys.py: Pack` |
| Answer key | The pack's ground truth and what a correct system must do, written before rendering | `answer.json`, `Pack.expected` |
| DPP | *Dasar Pengenaan Pajak*: the price before tax | `Invoice.dpp` |
| DPP nilai lain | 11/12 of the price; PPN is 12% of it (PMK 131/2024) | `app/tax.py: dpp_nilai_lain` |
| PPN | VAT, charged only by a supplier registered for it | `app/tax.py: ppn` |
| PKP | *Pengusaha Kena Pajak*: a supplier registered to charge PPN | `Party.is_pkp` |
| PPh 23 | Tax the buyer withholds from a service invoice: 2%, or 4% without an NPWP | `app/tax.py: pph23` |
| NPWP, NITKU | The taxpayer number (16 digits for a company) and its place-of-business extension | `docgen/identifiers.py` |
| Faktur pajak | The tax invoice; a 17-digit number starting with transaction code 04 | `faktur.html.j2` |
| Surat jalan, BAST | The delivery note for goods; the signed handover record for a service | `delivery.html.j2` |
| e-meterai | The Rp10.000 stamp duty on documents above Rp5.000.000 | `Invoice.has_e_meterai` |
| Terbilang | The total spelled out in words under the figures | `docgen/formats.py: terbilang` |
| Dev split, test split | The 60 packs for tuning prompts and rules; the 280 packs of the eval set, never used for tuning | `docgen/splits.py` |
| Manifest | The committed list of dev packs with a hash of each answer key | `evals/devset-v1/manifest.json` |
| Deliberate break | A rule a case breaks on purpose; any other broken rule is a bug | `docgen/rules.py: DELIBERATE_BREAKS` |

## Where to change things

- **A tax rule:** `app/tax.py`, with its worked example in `tests/test_tax.py`. The
  generator and the payout checks both follow it.
- **A case:** its function in `docgen/cases.py` and its tests in
  `tests/test_docgen_cases.py`. If it breaks a rule on purpose, add it to
  `DELIBERATE_BREAKS`.
- **A regulatory check:** a function in `docgen/rules.py`, listed in `RULES`.
- **A bank:** `docgen/banks.py`. Only add a bank whose account lengths Xendit publishes.
- **Items, cities, company names:** `docgen/catalogue.py`.
- **A label or its translation:** `docgen/labels.py`.
- **A document's layout:** `docgen/templates/`. The shared pieces are in `_parts.html.j2`.
- **How damaged a scan or photo looks:** `docgen/noise.py`. Check that every scored field
  is still readable afterwards.
- **After any change that alters a pack:** run `uv run money-safe-docgen write-manifest`
  and commit the new manifest, saying why in the commit. The public demo's packs come
  from the same cases (`docgen/demo.py`), so make a new demo snapshot too
  ([deploy.md](deploy.md), "The public demo").

## Traps found while building

- **macOS hides Homebrew's Pango from `uv run`.** WeasyPrint needs Pango
  (`brew install pango`). It loads it through `DYLD_FALLBACK_LIBRARY_PATH`, and macOS
  strips `DYLD_*` variables before `uv run` starts Python. `uv run --env-file
  docgen/macos.env ...` sets the variable inside uv instead. Linux and CI need nothing.
- **Augraphy writes into the current folder.** Version 8.2 saves every image it
  processes into `./augraphy_cache/`, unasked. `noise.add_noise` runs it from a
  temporary folder. That uses `chdir`, which is process-wide, so the generator runs
  single-threaded.
- **Augraphy's seed is global.** It seeds Python's, numpy's and OpenCV's shared random
  generators and then draws from them. Another thread drawing at the same time (DBOS, in
  the test suite) changes the image. The CLI runs alone, and the determinism test renders
  in fresh processes.
- **Heavy noise erases fields.** Augraphy's DirtyDrum and BadPhotoCopy wiped out whole
  lines, PPN included. A pack whose scored field can't be read is an unfair test, so the
  scan pipeline stays mild.
- **The faktur has one format.** It is a DJP form, so it always prints dotted rupiah and
  Indonesian dates (`render.py: FIXED_FORMAT`). Only the supplier's own documents vary.
- **Rounding is to the nearest rupiah.** PER-11/PJ/2025 Pasal 129 rounds DPP and PPN on a
  faktur to the nearest rupiah, halves up. The older "always round down" advice is
  superseded. PPN is 12% of the *rounded* DPP nilai lain, so it can differ by a rupiah
  from 11% of the price (`tests/test_tax.py` pins such a case).
- **The handwriting font depends on the machine.** The nota asks for a handwriting font
  and falls back to any cursive font. macOS has Bradley Hand. A bare Linux box prints it
  in an ordinary font. No handwriting font is committed yet.
