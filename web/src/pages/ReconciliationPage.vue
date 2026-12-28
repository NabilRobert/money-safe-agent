<script setup lang="ts">
// The nightly reconciliation (slice 7): the runs on the left, the chosen run's balance check
// and mismatches in the middle. Read only: a person acts on a mismatch through the runbook.
import { onMounted, ref } from 'vue'
import ReconciliationReport from '@/components/ReconciliationReport.vue'
import ReconciliationRunList from '@/components/ReconciliationRunList.vue'
import { messageOf } from '@/lib/api'
import { listMismatches, listRuns } from '@/lib/reconciliation'
import type { Mismatch, ReconciliationRun } from '@/lib/schemas'

const runs = ref<ReconciliationRun[]>([])
const shown = ref<ReconciliationRun | null>(null)
const mismatches = ref<Mismatch[]>([])
const error = ref<string | null>(null)

async function show(runId: number): Promise<void> {
  const run = runs.value.find((candidate) => candidate.id === runId) ?? null
  if (run === null) return
  error.value = null
  try {
    mismatches.value = await listMismatches(run.id)
    shown.value = run
  } catch (failure) {
    error.value = messageOf(failure)
  }
}

async function load(): Promise<void> {
  try {
    runs.value = await listRuns()
  } catch (failure) {
    error.value = messageOf(failure)
    return
  }
  const newest = runs.value[0]
  if (newest !== undefined) await show(newest.id)
}

onMounted(load)
</script>

<template>
  <div class="grid flex-1 gap-4 p-4 lg:grid-cols-[15rem_minmax(20rem,1fr)]">
    <ReconciliationRunList :runs="runs" :selected-id="shown?.id ?? null" @select="show" />
    <main class="flex min-w-0 flex-col gap-4">
      <p v-if="error" class="rounded bg-red-50 p-3 text-sm text-red-800" role="alert">{{ error }}</p>
      <ReconciliationReport v-if="shown" :run="shown" :mismatches="mismatches" />
    </main>
  </div>
</template>
