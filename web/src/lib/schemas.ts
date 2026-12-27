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
