# 02. How a real supplier payment works in Indonesia

The system imitates this process. Each rule below cites its source. Regulations, Bank
Indonesia and the providers' own docs count as primary sources. Anything that rests only
on a blog is marked *(unverified)*. Read on 2026-12-25.

## 1. The office process (accounts payable)

| Step | What happens | Documents |
|---|---|---|
| Order | Buyer issues a purchase order with price, quantity and payment terms (*termin pembayaran*) | Purchase Order (PO) |
| Receive | Goods arrive with a delivery note; for services, both sides sign a handover record | Surat Jalan; BAST (*Berita Acara Serah Terima*) |
| Invoice exchange (*tukar faktur*) | Supplier hands in the invoice pack; AP matches invoice, PO and receipt (three-way match) | Invoice, Faktur Pajak, Kuitansi, Tanda Terima Faktur |
| Tax check | Faktur pajak checked; withholding worked out | Faktur Pajak; withholding slip (BPPU) |
| Approve | A manager approves; the maker and the checker are different people | Approval record |
| Pay | On the due date, often in batches | Payment instruction |
| Proof and books | Transfer receipt to the supplier; journal entries; withheld tax deposited | Bukti transfer, journal, BPPU |

The three-way match compares quantities as well as prices. An invoice for 100 units
against a surat jalan for 60 is held, or paid for 60 only *(standard practice, unverified)*.

Sources: the document flow is from [HashMicro on tukar faktur](https://www.hashmicro.com/id/blog/tukar-faktur/)
*(unverified, a vendor blog)*. Maker-checker roles are built into
[Midtrans Payouts](https://docs.midtrans.com/docs/disbursement-account-dashboard-usage).
Net 30 is the most common payment term *(unverified)*; no regulation fixes business-to-business terms.

## 2. Tax changes the amount paid

| Rule | Value | Source |
|---|---|---|
| PPN (VAT) on ordinary goods and all services | 12% × DPP "nilai lain" of 11/12 of the price, so 11% in effect | [PMK 131/2024](https://jdih.kemenkeu.go.id/api/download/ad276b82-94bd-4197-b409-af33e2842cd6/2024pmkeuangan131.pdf) |
| PPN on luxury goods | 12% of the full price | same |
| PPh 23 withholding on services | 2% of the amount before PPN | [UU 36/2008 Pasal 23](https://jdih.kemenkeu.go.id/fullText/2008/36TAHUN2008UU.htm), [PMK 141/2015](https://jdih.kemenkeu.go.id/FullText/2015/141~PMK.03~2015Per.pdf) |
| PPh 23 when the supplier has no NPWP | 100% higher, so 4% | UU 36/2008 Pasal 23(1a) |
| PPh 4(2) on land or building rent | 10% of gross rent, final | [PP 34/2017](https://jdih.kemenkeu.go.id/download/c9be149c-4489-4d9e-b1f6-912808e416c4/34TAHUN2017PP.pdf) |
| Deposit and report withheld tax | by the 15th and the 20th of the next month | [DJP Coretaxpedia](https://pajak.go.id/id/coretaxpedia/batas-waktu-pelaporan-pembayaran) *(unverified, snippet only)* |

**Worked example, a service invoice:**

| Line | Amount |
|---|---|
| DPP (price before tax) | Rp10.000.000 |
| PPN = 12% × 11/12 × 10.000.000 | Rp1.100.000 |
| **Invoice total** | **Rp11.100.000** |
| PPh 23 withheld = 2% × 10.000.000 | Rp200.000 |
| **Paid to the supplier** | **Rp10.900.000** |

**Worked example, a goods invoice:** the same DPP of Rp10.000.000 gives the same PPN and the
same total, Rp11.100.000, but **nothing is withheld**, so Rp11.100.000 is paid. PPh 23 covers
services and rent, not goods. PPh 22 is collected only by the parties that Pasal 22 of
UU 36/2008 names, such as government treasurers and specified bodies, not by an ordinary
private buyer. Withholding on a goods invoice is therefore an error the checks must catch.

## 3. The faktur pajak (Coretax era)

From [PER-11/PJ/2025](https://jdih.kemenkeu.go.id/api/download/a94edee5-e585-4eeb-b9e7-a76f616c92fb/PER-11_PJ_2025.pdf),
in force 22 May 2025 and amended by
[PER-12/PJ/2026](https://www.pajak.go.id/en/regulations/yNdK4DJlB8-per-12-pj-2026) from 1 Oct 2026:

- **Number (Pasal 37):** 17 digits: a 2-digit transaction code, a 2-digit status code and a
  13-digit serial issued by DJP.
- **Minimum contents (Pasal 33):**
  - seller name, address and NPWP;
  - buyer name, address and NPWP, or NIK for a resident individual;
  - goods or service, price and discount;
  - PPN and PPnBM;
  - code, serial number and date;
  - the signer.
- **Signature (Pasal 38):** electronic.
- **Rounding (Pasal 129(2)–(3)):** DPP, PPN and PPnBM on a faktur are whole rupiah,
  rounded to the nearest; halves round up.
- **Transaction code for DPP nilai lain 11/12:** 04, as DJP stated to the press
  ([DDTC News, 2 Jan 2025](https://news.ddtc.co.id/berita/nasional/1807950/ppn-dihitung-dengan-dpp-1112-dari-harga-jual-djp-kode-fakturnya-04)).
  The code list in Lampiran D wasn't readable *(unverified on a primary page)*.
- **Taxpayer IDs:** a company's NPWP is 16 digits, the old 15-digit number with a leading 0.
  Individuals use their NIK. The 15-digit format ended on 30 Jun 2024
  ([PMK 136/2023](https://jdih.kemenkeu.go.id/download/50006df6-b9c4-4079-b7d9-33590e3fb6ee/2023pmkeuangan136.pdf)).
  NITKU identifies each place of business; its 22-digit length is *(unverified)*.
- **Stamp duty:** Rp10.000 on documents that acknowledge receiving money above Rp5.000.000,
  such as a kuitansi ([UU 10/2020](https://peraturan.bpk.go.id/Details/149748/uu-no-10-tahun-2020)).
  Whether an unpaid invoice needs one is *(unverified)*.

## 4. Bank rails

| | BI-FAST | SKNBI | BI-RTGS |
|---|---|---|---|
| Per transfer | up to Rp250.000.000 | up to Rp1.000.000.000 | from Rp100 juta, no upper limit |
| Max customer fee | Rp2.500 | Rp2.900 | Rp30.000 |
| Settlement | real time | 9 batch windows a day | real time, credited within 2 hours |
| Hours | 24/7 | business hours | 06:30–16:30 for customer transfers |

Sources: [BI-FAST FAQ](https://www.bi.go.id/id/fungsi-utama/sistem-pembayaran/ritel/infrastruktur/Documents/FAQ_BI-FAST.pdf),
[SKNBI FAQ](https://www.bi.go.id/id/publikasi/peraturan/Documents/FAQ_PADG_211119.pdf),
[PADG 5/2024](https://www.bi.go.id/id/publikasi/peraturan/Pages/PADG_052024.aspx),
[BI-RTGS](https://www.bi.go.id/id/fungsi-utama/sistem-pembayaran/nilai-besar/rtgs/default.aspx).
Bank Indonesia lists 127 BI-FAST participants with their codes in its
[participant list](https://www.bi.go.id/id/fungsi-utama/sistem-pembayaran/ritel/infrastruktur/Documents/List-Peserta-BI-FAST.pdf).

At a provider, Xendit sends amounts up to Rp250 juta by BI-FAST, which takes about 15 minutes,
and larger ones by RTGS. RTGS takes about 2 hours and has a 14:00 WIB cut-off
([Xendit Indonesia coverage](https://docs.xendit.co/docs/payout-coverage-indonesia)).
The same page lists account-number lengths per bank and statement-description limits:
BCA 15 characters, BRI 29.

On 25 Dec 2026, a public holiday, Xendit's
[status feed](https://status.xendit.co/history.rss) reported BNI payouts above Rp250 juta delayed.
Large payouts queue on holidays.

## 5. The payout provider: Xendit v3

The v2 reference is gone; the live API is `POST /v3/payouts` with `api-version: 2025-09-01`
([create payout](https://docs.xendit.co/apidocs/create-payout-v3),
[integration guide](https://docs.xendit.co/docs/integration-payouts)).

- **Asynchronous:** creating a payout always returns `ACCEPTED`. The result arrives later by
  webhook.
- **Statuses:**
  - ACCEPTED, PENDING_COMPLIANCE_ASSESSMENT, REJECTED, ROUTING, REQUESTED, READY, LOCKED,
    EXPIRED, FAILED, SUCCEEDED, CANCELLED, REVERSED.
  - **SUCCEEDED can later become REVERSED**
    ([status lifecycle](https://docs.xendit.co/docs/payout-status-lifecycle)).
- **Idempotency:** an `idempotency-key` header (up to 100 characters) scoped per business.
  The same key with a different body returns 409. **How long Xendit remembers a key is
  not published**, so a late retry must first look the payout up by `reference_id`
  ([list transactions](https://docs.xendit.co/apidocs/list-transactions)).
- **Failure codes and what to do:**
  - TEMPORARY_TRANSFER_ERROR: retry in 1–3 h.
  - INSUFFICIENT_BALANCE: retry after a top-up.
  - INVALID_DESTINATION, ACCOUNT_NAME_MISMATCH, DESTINATION_MAXIMUM_LIMIT and TRANSFER_ERROR:
    never retry automatically.
- **Webhooks:**
  - Verified by a static `x-callback-token` header.
  - Xendit retries 6 times over 24 hours.
  - Duplicates and out-of-order delivery are expected; reply 2xx at once and queue the work.
  - Sources: [handling webhooks](https://docs.xendit.co/docs/handling-webhooks),
    [webhook behaviour](https://docs.xendit.co/apidocs/webhook-behavior).
- **Fees:** charged on completion and **kept when a payout reverses**. A processing fee
  is deducted as one lump sum per day
  ([transaction fees](https://docs.xendit.co/docs/transaction-fees)). The per-payout price
  in Indonesia (Rp2.500 on a marketing page) is *(unverified)*.
- **Reconciliation data:**
  - A transactions or balance CSV covering up to 92 days, or the `/transactions` API, matched
    on `reference_id`. Timestamps are in UTC.
  - Sources: [reconciliation guide](https://docs.xendit.co/docs/reconciliations),
    [transactions report](https://docs.xendit.co/docs/transactions-report),
    [generate report](https://docs.xendit.co/apidocs/generate-report).
- **Test mode:** set account numbers force failures: 98018521 TRANSFER_ERROR, 123456
  TEMPORARY_TRANSFER_ERROR, 999999 REJECTED_BY_CHANNEL, 121212 INVALID_DESTINATION
  ([test scenarios](https://docs.xendit.co/docs/test-scenarios-payouts)).
  Test mode doesn't document REVERSED, delays, duplicate webhooks or name mismatches;
  the fake bank produces those.

The other providers checked, Midtrans and Flip, are compared in
[08-decisions.md](08-decisions.md), D8.

## 6. Bookkeeping

Indonesia's private-entity standard SAK EP replaced SAK ETAP on 1 Jan 2025
([DDTC](https://news.ddtc.co.id/literasi/kamus/1803456/apa-itu-standar-akuntansi-keuangan-entitas-privat-sak-ep),
*(secondary)*). The standard sets principles, not a chart of accounts. These entries are
standard practice for the worked example above.

| Event | Debit | Credit |
|---|---|---|
| Invoice received | Beban Jasa 10.000.000; PPN Masukan 1.100.000 | Utang Usaha 10.900.000; Utang PPh 23 200.000 |
| Payout created | Utang Usaha 10.900.000 | Kliring Payout (payout clearing) 10.900.000 |
| Provider reports SUCCEEDED | Kliring Payout 10.900.000 | Saldo Provider 10.900.000 |
| Provider reports FAILED | Kliring Payout 10.900.000 | Utang Usaha 10.900.000 |
| Provider reports REVERSED after success | Saldo Provider 10.900.000 | Utang Usaha 10.900.000 |
| Provider fee | Beban Administrasi Bank | Saldo Provider |
| Withheld tax deposited | Utang PPh 23 200.000 | Kas di Bank 200.000 |

Kliring Payout is a clearing account: credited when a payout is sent, and cleared when the
provider reports the result. It isn't called *Dana dalam Perjalanan*, because that name
usually means an asset (cash in transit), and here the balance is credit-side.

Corrections are new entries. Nothing posted is ever edited.

## 7. What goes wrong in reconciliation

| Mismatch | Usual cause |
|---|---|
| Duplicate payout | a retry without the same idempotency key, or after the key expired |
| Duplicate invoice paid | the same invoice re-sent under a slightly different number (`INV-001`, `INV001`) |
| Booked as paid, actually failed | posted on "created" instead of on success |
| Success, then reversal | a dormant or invalid account found after crediting |
| Wrong account or name | bad supplier data, or no name check before paying |
| Fee differences | per-payout fees, the daily lump sum, VAT on fees, fees kept on reversal |
| Timing | RTGS after the cut-off or on a holiday; UTC report vs WIB books |
| Late status | a webhook delayed by up to a day ([delayed webhooks](https://docs.xendit.co/docs/delayed-webhooks)) |
