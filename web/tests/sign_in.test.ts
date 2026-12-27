import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import SignInForm from '@/components/SignInForm.vue'
import { type DemoAccount, parseDemoAccounts } from '@/lib/demoAccounts'

const sari: DemoAccount = { username: 'sari', display_name: 'Sari', role: 'ap_staff', password: 'demo-pass-1' }
const budi: DemoAccount = { username: 'budi', display_name: 'Budi', role: 'approver', password: 'demo-pass-2' }

describe('the demo account list from the build', () => {
  it('is empty when the build names no demo accounts', () => {
    expect(parseDemoAccounts(undefined)).toEqual([])
    expect(parseDemoAccounts('')).toEqual([])
  })

  it('reads the same JSON the demo seed creates the users from', () => {
    expect(parseDemoAccounts(JSON.stringify([sari, budi]))).toEqual([sari, budi])
  })

  it('is dropped with a console error when malformed, so signing in still works', () => {
    const logged = vi.spyOn(console, 'error').mockImplementation(() => undefined)
    expect(parseDemoAccounts('[{"username": "sari"}]')).toEqual([])
    expect(parseDemoAccounts('not json')).toEqual([])
    expect(logged).toHaveBeenCalledTimes(2)
    logged.mockRestore()
  })
})

describe('the sign-in form', () => {
  it('shows no demo accounts outside the demo', () => {
    const form = mount(SignInForm, { props: { busy: false, error: null, demoAccounts: [] } })
    expect(form.find('[data-test="demo-accounts"]').exists()).toBe(false)
  })

  it('lists each demo account by name and role', () => {
    const form = mount(SignInForm, { props: { busy: false, error: null, demoAccounts: [sari, budi] } })
    const listed = form.get('[data-test="demo-accounts"]').text()
    expect(listed).toContain('Sari, AP staff')
    expect(listed).toContain('Budi, Finance manager')
  })

  it('fills the form with the chosen account, and signs in only on submit', async () => {
    const form = mount(SignInForm, { props: { busy: false, error: null, demoAccounts: [sari, budi] } })
    await form.findAll('[data-test="demo-accounts"] button')[1]?.trigger('click')
    expect(form.emitted('submit')).toBeUndefined()

    await form.get('form').trigger('submit')
    expect(form.emitted('submit')).toEqual([['budi', 'demo-pass-2']])
  })
})
