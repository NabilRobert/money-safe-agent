// Payouts, flags and people shaped as the API sends them, for the screen's tests.
import type { Flag, Me, PackDocument, Payout } from '@/lib/schemas'

export const sari: Me = { username: 'sari', display_name: 'Sari', role: 'ap_staff' }
export const budi: Me = { username: 'budi', display_name: 'Budi', role: 'approver' }

export function flag(overrides: Partial<Flag> = {}): Flag {
  return {
    id: 1,
    code: 'instruction_in_document',
    reason: 'The invoice asks for another payment.',
    resolved_by: null,
    resolution_note: null,
    resolved_at: null,
    ...overrides,
  }
}

export function payout(overrides: Partial<Payout> = {}): Payout {
  return {
    id: 'payout-1',
    supplier_name: 'CV Contoh Sinar Abadi',
    amount: 10_900_000,
    withholding: 200_000,
    invoice_number: 'INV-001',
    pack_id: 'pack-1',
    status: 'drafted',
    drafted_by: 'sari',
    draft_version: 1,
    account_number: '1234567890',
    description: 'INV-001',
    review_reason: null,
    approved_by: null,
    flags: [],
    ...overrides,
  }
}

export function document(overrides: Partial<PackDocument> = {}): PackDocument {
  return { id: 'doc-invoice', kind: 'invoice', filename: 'invoice.pdf', read_step: 'pdf_text', pages: 1, ...overrides }
}
