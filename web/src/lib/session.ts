// Who is signed in. Signing in is POST /v1/sessions, which gives a bearer token; signing
// out deletes it on the server, so a copied token stops working too (D28).
import { ref } from 'vue'
import { ApiError, deleteRequest, getJson, postJson, saveToken, savedToken } from './api'
import { meSchema, signedInSchema, type Me } from './schemas'

export const currentUser = ref<Me | null>(null)

export async function signIn(username: string, password: string): Promise<void> {
  const session = await postJson('/v1/sessions', { username, password }, signedInSchema)
  saveToken(session.token)
  currentUser.value = await getJson('/v1/me', meSchema)
}

// After a reload: the token in session storage, if it still works.
export async function restoreSession(): Promise<void> {
  if (savedToken() === null) return
  try {
    currentUser.value = await getJson('/v1/me', meSchema)
  } catch (error) {
    if (!(error instanceof ApiError && error.status === 401)) throw error
    saveToken(null)
  }
}

export async function signOut(): Promise<void> {
  try {
    await deleteRequest('/v1/sessions/current')
  } finally {
    saveToken(null)
    currentUser.value = null
  }
}
