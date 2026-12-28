// The reconciliation page reads the newest run and shows its balance check and mismatches,
// with the API answered by a stand-in.
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { formatMoney } from '@/lib/money'
import ReconciliationPage from '@/pages/ReconciliationPage.vue'
import type { Mismatch, ReconciliationRun } from '@/lib/schemas'

function run(overrides: Partial<ReconciliationRun> = {}): ReconciliationRun {
  return {
    id: 7,
    period_starts_at: '2026-12-26T17:00:00Z', // midnight 27 Dec WIB
    period_ends_before: '2026-12-27T17:00:00Z',
    provider_transactions: 3,
    provider_money_out: 83_325,
    books_money_out: 55_550,
    fees_booked: 2,
    mismatches: 2,
    finished_at: '2026-12-27T18:00:05Z',
    ...overrides,
  }
}

function mismatch(kind: string, id: number): Mismatch {
  return {
    id,
    kind,
    reference_id: `ref-${id}`,
    payout_id: null,
    provider_transaction_id: `txn_${id}`,
    detail: `Seeded ${kind}.`,
  }
}

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } })
}

function stubApi(runs: ReconciliationRun[], mismatchesByRun: Record<number, Mismatch[]>): string[] {
  const calls: string[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn((path: string) => {
      calls.push(path)
      if (path === '/v1/reconciliation/runs') return Promise.resolve(json(runs))
      const runId = Number(path.split('/')[4])
      return Promise.resolve(json(mismatchesByRun[runId] ?? []))
    }),
  )
  return calls
}

afterEach(() => vi.unstubAllGlobals())

describe('the reconciliation page', () => {
  it('opens the newest run on its WIB day with the balance difference', async () => {
    stubApi([run(), run({ id: 6, mismatches: 0 })], { 7: [mismatch('duplicate_payout', 1)] })
    const page = mount(ReconciliationPage)
    await flushPromises()
    expect(page.get('h2.text-lg').text()).toContain('27 Dec 2026')
    expect(page.get('[data-test="difference"]').text()).toBe(formatMoney(83_325 - 55_550))
  })

  it('labels each mismatch kind and shows an unknown kind as sent', async () => {
    stubApi([run()], { 7: [mismatch('reversal_not_booked', 1), mismatch('brand_new_kind', 2)] })
    const page = mount(ReconciliationPage)
    await flushPromises()
    const labels = page.findAll('li p:first-child').map((label) => label.text())
    expect(labels).toEqual(['Reversal not booked', 'brand_new_kind'])
  })

  it('loads another run when it is picked', async () => {
    const calls = stubApi([run(), run({ id: 6, mismatches: 0 })], { 6: [] })
    const page = mount(ReconciliationPage)
    await flushPromises()
    await page.findAll('nav button')[1]?.trigger('click')
    await flushPromises()
    expect(calls).toContain('/v1/reconciliation/runs/6/mismatches')
    expect(page.text()).toContain('agree on every payout')
  })

  it('says so when no check has run', async () => {
    stubApi([], {})
    const page = mount(ReconciliationPage)
    await flushPromises()
    expect(page.text()).toContain('No check has run yet')
  })
})
