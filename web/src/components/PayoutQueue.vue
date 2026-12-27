<script setup lang="ts">
// The payouts waiting for a person, oldest first, as the API sends them.
import { formatMoney } from '@/lib/money'
import type { PayoutSummary } from '@/lib/schemas'

defineProps<{ payouts: PayoutSummary[]; selectedId: string | null }>()
const emit = defineEmits<{ select: [id: string] }>()
</script>

<template>
  <nav class="flex flex-col gap-2">
    <h2 class="text-sm font-semibold uppercase text-slate-500">{{ $t('queue.heading') }}</h2>
    <p v-if="payouts.length === 0" class="text-sm text-slate-500">{{ $t('queue.empty') }}</p>
    <button
      v-for="payout in payouts"
      :key="payout.id"
      class="rounded border bg-white p-3 text-left hover:border-slate-400"
      :class="{ 'border-slate-900 ring-1 ring-slate-900': payout.id === selectedId }"
      :aria-current="payout.id === selectedId"
      @click="emit('select', payout.id)"
    >
      <span class="block font-medium">{{ payout.supplier_name }}</span>
      <span class="block text-sm text-slate-600">{{ payout.invoice_number ?? $t('queue.noInvoice') }}</span>
      <span class="mt-1 flex items-center justify-between text-sm">
        <span>{{ formatMoney(payout.amount) }}</span>
        <span
          class="rounded px-2 py-0.5 text-xs font-medium"
          :class="payout.status === 'flagged' ? 'bg-amber-100 text-amber-900' : 'bg-emerald-100 text-emerald-900'"
        >
          {{ $t(`statuses.${payout.status}`) }}
        </span>
      </span>
    </button>
  </nav>
</template>
