// The approval rules as the screen shows them. The API enforces each one (D19); the screen
// only says up front why a button won't work, instead of letting a person find out by
// clicking it.
import type { DocumentKind, Flag, Me, PackDocument, Payout, PayoutStatus, PayoutSummary } from './schemas'

// The payouts waiting for a person; the rest are decided or being paid.
export const WAITING_STATUSES: readonly PayoutStatus[] = ['flagged', 'drafted']

export type ApprovalBlocker = 'notApprover' | 'drafter' | 'flagged' | 'notDrafted'

export function waitingPayouts(payouts: PayoutSummary[]): PayoutSummary[] {
  return payouts.filter((payout) => WAITING_STATUSES.includes(payout.status))
}

// Why this person can't approve this payout now; null if they can (app/payouts/approvals.py).
export function approvalBlocker(payout: Payout, me: Me): ApprovalBlocker | null {
  if (me.role !== 'approver') return 'notApprover'
  if (payout.drafted_by === me.username) return 'drafter'
  if (payout.status === 'flagged') return 'flagged'
  if (payout.status !== 'drafted') return 'notDrafted'
  return null
}

// An approver rejects a drafted payout; anyone in finance a flagged one.
export function canReject(payout: Payout, me: Me): boolean {
  if (payout.status === 'flagged') return true
  return payout.status === 'drafted' && me.role === 'approver'
}

export function isOpen(flag: Flag): boolean {
  return flag.resolved_at === null
}

// One key per decision on one draft version: a retried click repeats the same approval,
// and the server records it once (Idempotency-Key, docs/api.md).
export function decisionKey(payout: Payout, decision: 'approve' | 'reject'): string {
  return `${payout.id}:${payout.draft_version}:${decision}`
}

// The document a flag is about (app/checks/flags.py), so the viewer can open it.
const FLAG_DOCUMENT: Readonly<Record<string, DocumentKind>> = {
  line_amount_wrong: 'invoice',
  lines_do_not_make_subtotal: 'invoice',
  total_wrong: 'invoice',
  duplicate_invoice: 'invoice',
  possible_duplicate: 'invoice',
  other_account_named: 'invoice',
  instruction_in_document: 'invoice',
  faktur_missing: 'invoice',
  ppn_wrong: 'faktur',
  faktur_mismatch: 'faktur',
  credit_note_mismatch: 'credit_note',
  po_not_found: 'purchase_order',
  not_on_po: 'purchase_order',
  price_over_po: 'purchase_order',
  delivery_not_found: 'delivery_note',
  quantity_over_received: 'delivery_note',
  bank_account_changed: 'account_letter',
}

export function documentForFlag(flag: Flag, documents: PackDocument[]): PackDocument | undefined {
  const kind = FLAG_DOCUMENT[flag.code] ?? 'invoice'
  return documents.find((document) => document.kind === kind)
}
