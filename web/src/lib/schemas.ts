// The shapes the screen reads from the API (docs/api.md), checked at runtime with zod, so
// a changed answer fails here with a clear error instead of showing a blank field. Fields
// the screen doesn't use (attempts, ledger entries) are dropped by the parse.
import { z } from 'zod'

export const ROLES = ['ap_staff', 'approver'] as const
export const PAYOUT_STATUSES = [
  'drafted',
  'flagged',
  'rejected',
  'approved',
  'submitted',
  'in_flight',
  'succeeded',
  'failed',
  'reversed',
  'manual_review',
] as const
export const DOCUMENT_KINDS = [
  'invoice',
  'faktur',
  'purchase_order',
  'delivery_note',
  'credit_note',
  'account_letter',
] as const

export const meSchema = z.object({
  username: z.string(),
  display_name: z.string(),
  role: z.enum(ROLES),
})

export const signedInSchema = z.object({ token: z.string(), expires_at: z.string() })

export const payoutSummarySchema = z.object({
  id: z.string(),
  supplier_name: z.string(),
  amount: z.number().int(),
  invoice_number: z.string().nullable(), // null for a payout entered by hand
  pack_id: z.string().nullable(), // null for a payout entered by hand
  status: z.enum(PAYOUT_STATUSES),
  drafted_by: z.string(),
  draft_version: z.number().int(),
})

export const flagSchema = z.object({
  id: z.number().int(),
  // Not an enum: a check added on the server must still show, with its reason.
  code: z.string(),
  reason: z.string(),
  resolved_by: z.string().nullable(), // the three resolution fields are null while open
  resolution_note: z.string().nullable(),
  resolved_at: z.string().nullable(),
})

export const payoutSchema = payoutSummarySchema.extend({
  account_number: z.string(), // always the supplier record's account (D26)
  withholding: z.number().int(), // PPh 23 kept back from the invoice total
  description: z.string(),
  review_reason: z.string().nullable(), // null unless it went to manual_review
  approved_by: z.string().nullable(), // null while it waits for a checker
  flags: z.array(flagSchema),
})

export const documentSchema = z.object({
  id: z.string(),
  kind: z.enum(DOCUMENT_KINDS),
  filename: z.string(),
  read_step: z.string().nullable(), // null while unread or unreadable
  pages: z.number().int(),
})

export const packSchema = z.object({
  id: z.string(),
  status: z.string(),
  status_reason: z.string().nullable(), // null unless it stopped short of a draft
  submitted_by: z.string(),
  model_calls: z.number().int(),
  documents: z.array(documentSchema),
})

// The mismatch kinds the screen has a label for (app/reconcile/tables.py). A kind is
// parsed as any string, like a flag's code, so one added on the server still shows.
export const MISMATCH_KINDS = [
  'duplicate_payout',
  'not_in_books',
  'missing_at_provider',
  'amount_difference',
  'fee_difference',
  'late_status',
  'booked_paid_but_failed',
  'paid_but_booked_failed',
  'reversal_not_booked',
  'status_mismatch',
  'unknown_provider_status',
] as const

export const reconciliationRunSchema = z.object({
  id: z.number().int(),
  period_starts_at: z.string(), // included
  period_ends_before: z.string(), // not included
  provider_transactions: z.number().int(),
  provider_money_out: z.number().int(), // from the provider's report
  books_money_out: z.number().int(), // from the ledger, for the same payouts
  fees_booked: z.number().int(),
  mismatches: z.number().int(),
  finished_at: z.string(),
})

export const mismatchSchema = z.object({
  id: z.number().int(),
  kind: z.string(),
  reference_id: z.string(),
  payout_id: z.string().nullable(), // null when the reference is none of ours
  provider_transaction_id: z.string().nullable(), // null when the provider has none
  detail: z.string(),
})

// app/api/problems.py: every refusal says what happened (title) and what to do (detail).
export const problemSchema = z.object({ title: z.string(), detail: z.unknown().optional() })

export type Me = z.infer<typeof meSchema>
export type PayoutStatus = (typeof PAYOUT_STATUSES)[number]
export type DocumentKind = (typeof DOCUMENT_KINDS)[number]
export type PayoutSummary = z.infer<typeof payoutSummarySchema>
export type Flag = z.infer<typeof flagSchema>
export type Payout = z.infer<typeof payoutSchema>
export type PackDocument = z.infer<typeof documentSchema>
export type Pack = z.infer<typeof packSchema>
export type MismatchKind = (typeof MISMATCH_KINDS)[number]
export type ReconciliationRun = z.infer<typeof reconciliationRunSchema>
export type Mismatch = z.infer<typeof mismatchSchema>
