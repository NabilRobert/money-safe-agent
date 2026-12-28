// The /v1 calls the reconciliation page makes (docs/api.md, "Ledger and reconciliation"),
// and what it works out from a run.
import { z } from 'zod'
import { getJson } from './api'
import {
  MISMATCH_KINDS,
  mismatchSchema,
  reconciliationRunSchema,
  type Mismatch,
  type MismatchKind,
  type ReconciliationRun,
} from './schemas'

export function listRuns(): Promise<ReconciliationRun[]> {
  return getJson('/v1/reconciliation/runs', z.array(reconciliationRunSchema))
}

export function listMismatches(runId: number): Promise<Mismatch[]> {
  return getJson(`/v1/reconciliation/runs/${runId}/mismatches`, z.array(mismatchSchema))
}

// The balance check: what the provider took beyond what the books show. Zero when they agree.
export function balanceDifference(run: ReconciliationRun): number {
  return run.provider_money_out - run.books_money_out
}

export function isKnownKind(kind: string): kind is MismatchKind {
  return (MISMATCH_KINDS as readonly string[]).includes(kind)
}
