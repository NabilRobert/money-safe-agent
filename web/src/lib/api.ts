// The screen's only way to the server: same-origin requests to /v1 carrying the session's
// bearer token (D28). The token is kept in session storage, so it lasts until the tab is
// closed and is never sent to any other site; the page's Content-Security-Policy
// (app/api/screen.py) keeps other scripts from reading it. Every JSON answer is checked
// against its schema before use.
import type { ZodType } from 'zod'
import { problemSchema } from './schemas'

const TOKEN_KEY = 'money-safe-token'

export function savedToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY)
}

export function saveToken(token: string | null): void {
  if (token === null) sessionStorage.removeItem(TOKEN_KEY)
  else sessionStorage.setItem(TOKEN_KEY, token)
}

export class ApiError extends Error {
  readonly status: number
  readonly title: string

  constructor(status: number, title: string, detail: string) {
    super(detail || title)
    this.status = status
    this.title = title
  }
}

// What to show a person when a request or step fails: an ApiError's detail, or the error's
// own message.
export function messageOf(failure: unknown): string {
  return failure instanceof Error ? failure.message : String(failure)
}

async function errorOf(response: Response): Promise<ApiError> {
  const body: unknown = await response.json().catch(() => null)
  const problem = problemSchema.safeParse(body)
  if (!problem.success) return new ApiError(response.status, response.statusText, '')
  const detail = typeof problem.data.detail === 'string' ? problem.data.detail : ''
  return new ApiError(response.status, problem.data.title, detail)
}

// One request with the session's token; a refusal is thrown as an ApiError.
async function send(
  method: string,
  path: string,
  body?: object,
  extraHeaders?: Record<string, string>,
): Promise<Response> {
  const headers: Record<string, string> = { ...extraHeaders }
  const token = savedToken()
  if (token !== null) headers.Authorization = `Bearer ${token}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const response = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) })
  if (!response.ok) throw await errorOf(response)
  return response
}

export async function getJson<T>(path: string, schema: ZodType<T>): Promise<T> {
  const response = await send('GET', path)
  return schema.parse(await response.json())
}

export async function postJson<T>(
  path: string,
  body: object,
  schema: ZodType<T>,
  headers?: Record<string, string>,
): Promise<T> {
  const response = await send('POST', path, body, headers)
  return schema.parse(await response.json())
}

export async function deleteRequest(path: string): Promise<void> {
  await send('DELETE', path)
}

export async function getBlob(path: string): Promise<Blob> {
  const response = await send('GET', path)
  return response.blob()
}
