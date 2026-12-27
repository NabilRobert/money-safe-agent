import { afterEach, describe, expect, it, vi } from 'vitest'
import { z } from 'zod'
import { ApiError, getJson, saveToken } from '@/lib/api'

function answer(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

afterEach(() => {
  vi.unstubAllGlobals()
  saveToken(null)
})

describe('talking to the API', () => {
  it('sends the session token and checks the answer against its schema', async () => {
    const fetchMock = vi.fn().mockResolvedValue(answer(200, { name: 'Budi' }))
    vi.stubGlobal('fetch', fetchMock)
    saveToken('token-1')

    const body = await getJson('/v1/me', z.object({ name: z.string() }))

    expect(body).toEqual({ name: 'Budi' })
    expect(fetchMock.mock.calls[0]?.[1]?.headers).toMatchObject({ Authorization: 'Bearer token-1' })
  })

  it("turns a refusal into an error that says the server's reason", async () => {
    const refusal = { title: 'Drafter can’t approve', status: 403, detail: 'A different approver must approve it.' }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(answer(403, refusal)))

    const failure = await getJson('/v1/x', z.object({})).catch((error: unknown) => error)

    expect(failure).toBeInstanceOf(ApiError)
    expect((failure as ApiError).message).toBe('A different approver must approve it.')
  })

  it('refuses an answer whose shape changed instead of showing blanks', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(answer(200, { name: 7 })))
    await expect(getJson('/v1/me', z.object({ name: z.string() }))).rejects.toThrow()
  })
})
