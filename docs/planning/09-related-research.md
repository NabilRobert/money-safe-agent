# 09. Related research

The papers that support the design, and the places where no research exists yet. For each
paper, the title, authors, year and venue were checked against arXiv, Crossref, Semantic
Scholar or the publisher's page on 2026-12-26. Preprints aren't peer reviewed, and they are
marked as preprints.

## What the research supports

| Design choice | What the research shows | Papers |
|---|---|---|
| Code re-checks every number the model gives | Models write plausible journal entries that don't add up when replayed through a real ledger; even the best models misread invoice fields | FinBalance; Berghaus et al.; APEX-Accounting |
| The agent holds no approve, pay or bank-change tool | Text inside documents can take over a model and its tools | Greshake et al.; AgentDojo; ToolEmu |
| Security outside the model (D26) | Keeping untrusted data out of control flow, with a policy checked on every tool call, gives provable guarantees that filters can't | CaMeL; Beurer-Kellner et al. |
| The checker is a person, not a second model | An AI checker fails along with an AI maker on the same model about half the time | Elmasry (preprint) |
| The approval screen shows the checks and asks for a decision | People supervising reliable automation stop checking it | Parasuraman & Manzey |
| DBOS plus provider idempotency keys | Durable execution runs each step once, but an external payment still needs idempotency at the provider | Stonebraker et al.; Helland 2012; Garcia-Molina & Salem |
| Grade the end state and repeat runs | Agents follow written policy unreliably across repeated runs | τ-bench; APEX-Accounting |
| Answer key first, then render | Generating the record first and rendering the image from it gives exact labels | InvoiceOCR-Synth; Augraphy |

## The eight to cite in the design doc

1. **FinBalance** (Tumpati et al., 2026, arXiv preprint,
   [2606.15949](https://arxiv.org/abs/2606.15949)). Replaying a model's own entries through
   a real ledger gave a different balance sheet from the one it reported, a 26–41 point gap.
   *So every amount and tax figure is re-checked in code.*
2. **Multi-Modal Vision vs. Text-Based Parsing** (Berghaus et al., 2025, arXiv preprint,
   [2509.04469](https://arxiv.org/abs/2509.04469)). The best model read 96.5% of fields on
   clean invoices and 87.5% on scanned receipts. *So extraction is never trusted directly,
   and code reads first (D21).*
3. **Not What You've Signed Up For** (Greshake et al., AISec 2023,
   [2302.12173](https://arxiv.org/abs/2302.12173)). Hidden text in data a model reads can
   hijack it and its tools. *So supplier documents are untrusted, and the agent gets no
   money-moving tool.*
4. **Defeating Prompt Injections by Design (CaMeL)** (Debenedetti et al., IEEE SaTML 2026,
   [2503.18813](https://arxiv.org/abs/2503.18813)). Security comes from a layer outside the
   model. *So `draft_payout` takes no account number (D26).*
5. **Segregation of Duties in Agentic Enterprise Authorization** (Elmasry, 2026, Research
   Square preprint, [doi:10.21203/rs.3.rs-10985030/v1](https://doi.org/10.21203/rs.3.rs-10985030/v1)).
   On a procure-to-pay benchmark, an AI checker failed together with an AI maker 52% of the
   time on the same model. *So the checker is a person.*
6. **Complacency and Bias in Human Use of Automation** (Parasuraman & Manzey, Human Factors
   2010, [doi:10.1177/0018720810376055](https://doi.org/10.1177/0018720810376055)). *So the
   approval screen shows passed and failed checks and needs an explicit decision.*
7. **Consistency and Correctness in Data-Oriented Workflow Systems** (Stonebraker, Zhou,
   Kraft & Li, CIDR 2026, [paper](https://www.cidrdb.org/cidr2026/papers/p9-stonebraker.pdf)).
   When a payment call is in doubt, the external service must guarantee idempotency. *So
   DBOS is paired with Xendit idempotency keys (D6, D22).* The classic statement is Helland,
   [Idempotence Is Not a Medical Condition](https://doi.org/10.1145/2181796.2187821)
   (ACM Queue 2012).
8. **τ-bench** (Yao et al., 2024, arXiv preprint,
   [2406.12045](https://arxiv.org/abs/2406.12045)). Pass-all-8-runs fell below 25%. *So the
   eval grades the final payout and ledger state and runs the model path 3 times.*

## Also used

- **AgentDojo** (Debenedetti et al., NeurIPS 2024, [2406.13352](https://arxiv.org/abs/2406.13352)):
  injection test cases, including e-banking. The model for eval case 14.
- **APEX-Accounting** (Benchek et al., 2026, arXiv preprint,
  [2607.27189](https://arxiv.org/abs/2607.27189)): frontier models on real bookkeeping tasks
  rarely pass the same task on every try.
- **Sagas** (Garcia-Molina & Salem, SIGMOD 1987, [doi:10.1145/38713.38742](https://doi.org/10.1145/38713.38742)):
  long transactions as steps with compensations, the shape of the payout workflow.
- **DBOS: A DBMS-Oriented Operating System** (Skiadopoulos et al., PVLDB 2021,
  [doi:10.14778/3485450.3485454](https://doi.org/10.14778/3485450.3485454)): the research
  origin of DBOS.
- **Augraphy** (Groleau et al., ICDAR 2023, [2208.14558](https://arxiv.org/abs/2208.14558)):
  the scan and photo noise used by the generator.
- **CORD** (Park et al., NeurIPS 2019 Document Intelligence workshop,
  [repo](https://github.com/clovaai/cord)): Indonesian receipts, the style and noise
  reference.

## Gaps: where the project covers new ground

- **No research on Indonesian supplier documents.** Nothing covers extracting data from a
  faktur pajak or surat jalan; CORD covers retail receipts only.
- **No research on payout webhooks or reconciliation.** Late, duplicate or out-of-order
  webhooks and nightly provider reconciliation have no academic treatment.
- **No end-to-end evaluation of an agent drafting payouts under maker-checker.** The closest
  work stops at bookkeeping (FinBalance, APEX-Accounting) or tests AI-on-AI checking
  (Elmasry).
- **No peer-reviewed duplicate-payment rate.** The 0.8–2% figure in [01](01-problem.md)
  comes from practitioner surveys and is marked unverified.
- **Bank-detail-change fraud** is studied as email detection (Cidon et al., USENIX Security
  2019), not as a control in the payables process.
- **No agreed realism metric for synthetic business documents.** General metrics exist
  (Alaa et al., ICML 2022), but none is specific to invoices.
- **Recency:** most work on models in finance and accounting is from 2025–2026 and still in
  preprint.
