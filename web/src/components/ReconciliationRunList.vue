<script setup lang="ts">
// The nightly runs, newest first, each with the WIB day it checked and what it found.
import { formatBooksDay } from '@/lib/dates'
import type { ReconciliationRun } from '@/lib/schemas'

defineProps<{ runs: ReconciliationRun[]; selectedId: number | null }>()
const emit = defineEmits<{ select: [id: number] }>()
</script>

<template>
  <nav class="flex flex-col gap-2">
    <h2 class="text-sm font-semibold uppercase text-slate-500">{{ $t('reconciliation.runsHeading') }}</h2>
    <p v-if="runs.length === 0" class="text-sm text-slate-500">{{ $t('reconciliation.noRuns') }}</p>
    <button
      v-for="run in runs"
      :key="run.id"
      class="flex items-center justify-between rounded border bg-white p-3 text-left hover:border-slate-400"
      :class="{ 'border-slate-900 ring-1 ring-slate-900': run.id === selectedId }"
      :aria-current="run.id === selectedId"
      @click="emit('select', run.id)"
    >
      <span class="font-medium">{{ formatBooksDay(run.period_starts_at) }}</span>
      <span
        class="rounded px-2 py-0.5 text-xs font-medium"
        :class="run.mismatches > 0 ? 'bg-amber-100 text-amber-900' : 'bg-emerald-100 text-emerald-900'"
      >
        {{ $t('reconciliation.mismatchCount', { count: run.mismatches }, run.mismatches) }}
      </span>
    </button>
  </nav>
</template>
