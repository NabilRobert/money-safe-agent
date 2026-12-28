<script setup lang="ts">
// One run's report: the balance check, then each mismatch with its kind and the sentence
// the server wrote about it. A kind the screen has no label for shows as the server sent it.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { formatBooksDay } from '@/lib/dates'
import { formatMoney } from '@/lib/money'
import { balanceDifference, isKnownKind } from '@/lib/reconciliation'
import type { Mismatch, ReconciliationRun } from '@/lib/schemas'

const props = defineProps<{ run: ReconciliationRun; mismatches: Mismatch[] }>()
const { t } = useI18n()

const difference = computed(() => balanceDifference(props.run))
const isBalanced = computed(() => difference.value === 0)

function kindLabel(kind: string): string {
  return isKnownKind(kind) ? t(`reconciliation.kinds.${kind}`) : kind
}
</script>

<template>
  <section class="flex flex-col gap-4">
    <h2 class="text-lg font-semibold">
      {{ $t('reconciliation.reportHeading', { day: formatBooksDay(run.period_starts_at) }) }}
    </h2>
    <dl class="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1 rounded border bg-white p-4 text-sm">
      <dt>{{ $t('reconciliation.providerTook') }}</dt>
      <dd class="text-right tabular-nums">{{ formatMoney(run.provider_money_out) }}</dd>
      <dt>{{ $t('reconciliation.booksShow') }}</dt>
      <dd class="text-right tabular-nums">{{ formatMoney(run.books_money_out) }}</dd>
      <dt class="font-semibold">{{ $t('reconciliation.difference') }}</dt>
      <dd
        class="text-right font-semibold tabular-nums"
        :class="isBalanced ? 'text-emerald-800' : 'text-amber-800'"
        data-test="difference"
      >
        {{ formatMoney(difference) }}
      </dd>
      <dt class="text-slate-500">{{ $t('reconciliation.transactions') }}</dt>
      <dd class="text-right text-slate-500">{{ run.provider_transactions }}</dd>
      <dt class="text-slate-500">{{ $t('reconciliation.feesBooked') }}</dt>
      <dd class="text-right text-slate-500">{{ run.fees_booked }}</dd>
    </dl>
    <p v-if="mismatches.length === 0" class="text-sm text-emerald-800">{{ $t('reconciliation.noMismatches') }}</p>
    <ul class="flex flex-col gap-2">
      <li v-for="mismatch in mismatches" :key="mismatch.id" class="rounded border border-amber-300 bg-amber-50 p-3">
        <p class="text-sm font-semibold">{{ kindLabel(mismatch.kind) }}</p>
        <p class="text-sm">{{ mismatch.detail }}</p>
        <p class="mt-1 font-mono text-xs text-slate-600">{{ mismatch.reference_id }}</p>
      </li>
    </ul>
  </section>
</template>
