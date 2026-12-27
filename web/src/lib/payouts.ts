// The /v1 calls the approval page makes (docs/api.md, "Payouts" and "Packs").
import { z } from 'zod'
import { getBlob, getJson, postJson } from './api'
import { decisionKey } from './approvals'
import { packSchema, payoutSchema, payoutSummarySchema, type Pack, type Payout, type PayoutSummary } from './schemas'

const decisionSchema = z.object({ decision: z.string() })

export function listPayouts(): Promise<PayoutSummary[]> {
  return getJson('/v1/payouts', z.array(payoutSummarySchema))
}

export function readPayout(id: string): Promise<Payout> {
  return getJson(`/v1/payouts/${id}`, payoutSchema)
}

export function readPack(id: string): Promise<Pack> {
  return getJson(`/v1/packs/${id}`, packSchema)
}

export function resolveFlag(payout: Payout, flagId: number, note: string): Promise<Payout> {
  return postJson(`/v1/payouts/${payout.id}/flags/${flagId}/resolutions`, { note }, payoutSchema)
}

export async function approvePayout(payout: Payout): Promise<void> {
  const headers = { 'Idempotency-Key': decisionKey(payout, 'approve') }
  await postJson(`/v1/payouts/${payout.id}/approvals`, { draft_version: payout.draft_version }, decisionSchema, headers)
}

export async function rejectPayout(payout: Payout, reason: string): Promise<void> {
  const headers = { 'Idempotency-Key': decisionKey(payout, 'reject') }
  await postJson(`/v1/payouts/${payout.id}/rejections`, { reason }, decisionSchema, headers)
}

export function loadPage(packId: string, documentId: string, page: number): Promise<Blob> {
  return getBlob(`/v1/packs/${packId}/documents/${documentId}/pages/${page}`)
}
