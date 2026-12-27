import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import DecisionBar from '@/components/DecisionBar.vue'
import DocumentViewer from '@/components/DocumentViewer.vue'
import FlagCard from '@/components/FlagCard.vue'
import { document, flag } from './fixtures'

describe('a flag', () => {
  it('is cleared only with a note, which it sends trimmed', async () => {
    const card = mount(FlagCard, { props: { flag: flag(), busy: false } })
    const clear = card.get('form button')
    expect(clear.attributes('disabled')).toBeDefined()

    await card.get('input').setValue('  Phoned the supplier on the number on file.  ')
    await card.get('form').trigger('submit')

    expect(card.emitted('resolve')).toEqual([['Phoned the supplier on the number on file.']])
  })

  it('shows who cleared it once resolved, with no form', () => {
    const resolved = flag({ resolved_by: 'budi', resolution_note: 'Checked.', resolved_at: '2026-12-27T10:00:00Z' })
    const card = mount(FlagCard, { props: { flag: resolved, busy: false } })
    expect(card.find('form').exists()).toBe(false)
    expect(card.text()).toContain('Cleared by budi: Checked.')
  })
})

describe('the decision bar', () => {
  it('says why approving is blocked and disables the button', () => {
    const bar = mount(DecisionBar, { props: { blocker: 'drafter', canReject: false, busy: false } })
    expect(bar.text()).toContain('another approver must approve it')
    expect(bar.get('button').attributes('disabled')).toBeDefined()
  })

  it('asks for a reason before rejecting', async () => {
    const bar = mount(DecisionBar, { props: { blocker: null, canReject: true, busy: false } })
    await bar.findAll('button')[1]?.trigger('click')
    await bar.get('textarea').setValue('Not our order.')
    await bar.get('form').trigger('submit')
    expect(bar.emitted('reject')).toEqual([['Not our order.']])
  })
})

describe('the document viewer', () => {
  it('shows every page of the picked document as an image from the server', async () => {
    URL.createObjectURL = vi.fn((blob: Blob) => `blob:${blob.size}`)
    URL.revokeObjectURL = vi.fn()
    const loadPage = vi.fn((_id: string, page: number) => Promise.resolve(new Blob(['x'.repeat(page)])))
    const viewer = mount(DocumentViewer, {
      props: { documents: [document({ pages: 2 })], loadPage, shown: 'doc-invoice' },
    })
    await flushPromises()

    expect(loadPage.mock.calls).toEqual([
      ['doc-invoice', 1],
      ['doc-invoice', 2],
    ])
    expect(viewer.findAll('img').map((image) => image.attributes('src'))).toEqual(['blob:1', 'blob:2'])
  })
})
