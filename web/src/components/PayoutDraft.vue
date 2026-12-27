<script setup lang="ts">
// The drafted payout's money: what the invoice asks, what is withheld, what is paid, and
// to which account. The account is always the supplier record's (D26).
import { computed } from 'vue'
import { formatMoney } from '@/lib/money'
import type { Pack, Payout } from '@/lib/schemas'

const props = defineProps<{ payout: Payout; pack: Pack | null }>()

const invoiceTotal = computed(() => props.payout.amount + props.payout.withholding)
</script>

<template>
  <section class="flex flex-col gap-3 rounded-lg bg-white p-4 shadow-sm">
    <header>
      <h2 class="text-lg font-semibold">{{ payout.supplier_name }}</h2>
      <p v-if="payout.invoice_number" class="text-sm text-slate-600">
        {{ $t('draft.invoice', { number: payout.invoice_number }) }}
      </p>
    </header>
    <dl class="grid grid-cols-2 gap-x-4 gap-y-1 text-sm">
      <dt class="text-slate-600">{{ $t('draft.invoiceTotal') }}</dt>
      <dd class="text-right tabular-nums">{{ formatMoney(invoiceTotal) }}</dd>
      <dt class="text-slate-600">{{ $t('draft.withholding') }}</dt>
      <dd class="text-right tabular-nums">− {{ formatMoney(payout.withholding) }}</dd>
      <dt class="font-semibold">{{ $t('draft.payout') }}</dt>
      <dd class="text-right font-semibold tabular-nums">{{ formatMoney(payout.amount) }}</dd>
    </dl>
    <p class="text-sm">
      {{ $t('draft.accountOnFile', { account: payout.account_number }) }}
      <span class="block text-xs text-slate-500">{{ $t('draft.accountNote') }}</span>
    </p>
    <p class="text-xs text-slate-500">
      {{ $t('draft.draftedBy', { name: payout.drafted_by, version: payout.draft_version }) }}
      <template v-if="pack"> · {{ $t('draft.modelCalls', { count: pack.model_calls }) }}</template>
    </p>
  </section>
</template>
