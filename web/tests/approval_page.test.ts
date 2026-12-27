// The slice's "done when", at the screen's level: a person clears a flagged item and approves
// it, with the API answered by a stand-in that keeps the payout's state.
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ApprovalPage from '@/pages/ApprovalPage.vue'
import type { Payout } from '@/lib/schemas'
import { budi, flag, payout } from './fixtures'

const PACK = {
  id: 'pack-1',
  status: 'drafted',
  status_reason: null,
  submitted_by: 'sari',
  model_calls: 0,
  documents: [],
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

// The few routes the page calls, over one flagged payout.
function stubApi(start: Payout) {
  let current = start
  const calls: string[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn((path: string, init: RequestInit) => {
      calls.push(`${init.method} ${path}`)
      if (path === '/v1/payouts') return Promise.resolve(json(current.status === 'approved' ? [] : [current]))
      if (path.endsWith('/resolutions')) {
        current = {
          ...current,
          status: 'drafted',
          draft_version: 2,
          flags: [flag({ resolved_by: 'budi', resolution_note: 'ok', resolved_at: 'now' })],
        }
        return Promise.resolve(json(current, 201))
      }
      if (path.endsWith('/approvals')) {
        current = { ...current, status: 'approved' }
        return Promise.resolve(json({ decision: 'approved' }, 201))
      }
      if (path.startsWith('/v1/packs/')) return Promise.resolve(json(PACK))
      return Promise.resolve(json(current))
    }),
  )
  return calls
}

afterEach(() => vi.unstubAllGlobals())

describe('the approval page', () => {
  it('lets an approver clear a flagged item and approve it', async () => {
    const calls = stubApi(payout({ status: 'flagged', flags: [flag()] }))
    const page = mount(ApprovalPage, { props: { me: budi } })
    await flushPromises()

    await page.get('nav button').trigger('click')
    await flushPromises()
    expect(page.text()).toContain('Clear every flag before approving.')

    await page.get('li input').setValue('The extra payment line is not ours to pay.')
    await page.get('li form').trigger('submit')
    await flushPromises()
    await page.get('button.bg-emerald-700').trigger('click')
    await flushPromises()

    expect(page.text()).toContain('Approved. The payout is on its way to the bank.')
    expect(calls).toContain('POST /v1/payouts/payout-1/flags/1/resolutions')
    expect(calls).toContain('POST /v1/payouts/payout-1/approvals')
  })
})
