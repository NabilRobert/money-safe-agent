// The approval page's state and the steps on it: the queue, the payout being reviewed with
// its pack, and each decision. After a decision the queue reloads and the next waiting
// payout opens, so a person works down the list without hunting for it.
import { documentForFlag, isOpen, waitingPayouts } from './approvals'
import { approvePayout, listPayouts, readPack, readPayout, rejectPayout, resolveFlag } from './payouts'
import type { Flag, Pack, Payout, PayoutSummary } from './schemas'

export type Notice = 'decision.approved' | 'decision.rejected'

export interface ApprovalState {
  queue: PayoutSummary[]
  payout: Payout | null // null until one is picked, and after it is decided
  pack: Pack | null // null for a payout entered by hand, with no pack
  shownDocumentId: string | null // null when there is no document to show
  busy: boolean
  notice: Notice | null // what the last decision did; null once another payout is opened
  error: string | null // the last refusal or failure, as the server said it
}

export function newApprovalState(): ApprovalState {
  return { queue: [], payout: null, pack: null, shownDocumentId: null, busy: false, notice: null, error: null }
}

// Runs one step with the page marked busy, and shows its failure instead of throwing.
export async function act(state: ApprovalState, step: () => Promise<void>): Promise<void> {
  state.busy = true
  state.error = null
  try {
    await step()
  } catch (error) {
    // An ApiError is an Error too, and its message is the server's own words.
    state.error = error instanceof Error ? error.message : String(error)
  } finally {
    state.busy = false
  }
}

export async function refreshQueue(state: ApprovalState): Promise<void> {
  state.queue = waitingPayouts(await listPayouts())
}

export async function openPayout(state: ApprovalState, id: string): Promise<void> {
  const payout = await readPayout(id)
  const pack = payout.pack_id === null ? null : await readPack(payout.pack_id)
  state.payout = payout
  state.pack = pack
  // The first open flag's document, since that is what a person checks first.
  const firstOpen = payout.flags.find(isOpen)
  const documents = pack?.documents ?? []
  const flagDocument = firstOpen === undefined ? undefined : documentForFlag(firstOpen, documents)
  const shown = flagDocument ?? documents[0]
  state.shownDocumentId = shown === undefined ? null : shown.id
}

export function showFlagDocument(state: ApprovalState, flag: Flag): void {
  const document = documentForFlag(flag, state.pack?.documents ?? [])
  if (document !== undefined) state.shownDocumentId = document.id
}

export async function clearFlag(state: ApprovalState, payout: Payout, flagId: number, note: string): Promise<void> {
  state.payout = await resolveFlag(payout, flagId, note)
  await refreshQueue(state)
}

// A null reason approves the payout; a reason rejects it.
export async function decide(state: ApprovalState, payout: Payout, reason: string | null): Promise<void> {
  if (reason === null) await approvePayout(payout)
  else await rejectPayout(payout, reason)
  state.payout = null
  state.pack = null
  state.shownDocumentId = null
  await refreshQueue(state)
  const next = state.queue[0]
  if (next !== undefined) await openPayout(state, next.id)
  state.notice = reason === null ? 'decision.approved' : 'decision.rejected'
}
