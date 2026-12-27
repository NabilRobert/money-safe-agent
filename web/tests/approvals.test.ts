import { describe, expect, it } from 'vitest'
import { approvalBlocker, canReject, decisionKey, documentForFlag, waitingPayouts } from '@/lib/approvals'
import { formatMoney } from '@/lib/money'
import { budi, document, flag, payout, sari } from './fixtures'

describe('who may approve, as the API decides it', () => {
  it('lets a second person who is an approver approve a drafted payout', () => {
    expect(approvalBlocker(payout(), budi)).toBeNull()
  })

  it('says why AP staff, the drafter, and a flagged payout are refused', () => {
    expect(approvalBlocker(payout(), sari)).toBe('notApprover')
    expect(approvalBlocker(payout({ drafted_by: 'budi' }), budi)).toBe('drafter')
    expect(approvalBlocker(payout({ status: 'flagged' }), budi)).toBe('flagged')
    expect(approvalBlocker(payout({ status: 'approved' }), budi)).toBe('notDrafted')
  })

  it('lets anyone reject a flagged payout but only an approver a drafted one', () => {
    expect(canReject(payout({ status: 'flagged' }), sari)).toBe(true)
    expect(canReject(payout(), sari)).toBe(false)
    expect(canReject(payout(), budi)).toBe(true)
  })
})

describe('the queue and the documents', () => {
  it('keeps only the payouts waiting for a person', () => {
    const statuses = waitingPayouts([payout({ status: 'flagged' }), payout({ status: 'succeeded' }), payout()]).map(
      (waiting) => waiting.status,
    )
    expect(statuses).toEqual(['flagged', 'drafted'])
  })

  it('opens the bank letter for a bank change and the invoice for an unknown check', () => {
    const letter = document({ id: 'doc-letter', kind: 'account_letter' })
    const documents = [document(), letter]
    expect(documentForFlag(flag({ code: 'bank_account_changed' }), documents)).toBe(letter)
    expect(documentForFlag(flag({ code: 'a_check_added_later' }), documents)?.kind).toBe('invoice')
  })

  it('gives each decision on each draft version its own retry key', () => {
    expect(decisionKey(payout(), 'approve')).not.toBe(decisionKey(payout({ draft_version: 2 }), 'approve'))
    expect(decisionKey(payout(), 'approve')).not.toBe(decisionKey(payout(), 'reject'))
  })

  it('writes money as whole rupiah', () => {
    expect(formatMoney(10_900_000).replace(/\s/g, ' ')).toBe('Rp 10.900.000')
  })
})
