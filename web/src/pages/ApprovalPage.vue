<script setup lang="ts">
// The approval screen (slice 5): the queue on the left, the draft with its flags and the
// decision in the middle, the source documents on the right.
import { computed, onMounted, reactive } from 'vue'
import DecisionBar from '@/components/DecisionBar.vue'
import DocumentViewer from '@/components/DocumentViewer.vue'
import FlagCard from '@/components/FlagCard.vue'
import PayoutDraft from '@/components/PayoutDraft.vue'
import PayoutQueue from '@/components/PayoutQueue.vue'
import { approvalBlocker, canReject } from '@/lib/approvals'
import {
  act,
  clearFlag,
  decide,
  newApprovalState,
  openPayout,
  refreshQueue,
  showFlagDocument,
} from '@/lib/approvalPage'
import { loadPage } from '@/lib/payouts'
import type { Flag, Me, Payout } from '@/lib/schemas'

const props = defineProps<{ me: Me }>()
const state = reactive(newApprovalState())

const blocker = computed(() => (state.payout ? approvalBlocker(state.payout, props.me) : null))
const rejectable = computed(() => (state.payout ? canReject(state.payout, props.me) : false))

function select(id: string): Promise<void> {
  state.notice = null
  return act(state, () => openPayout(state, id))
}

// Each step acts on the payout on screen; none is offered while there isn't one.
function onPayout(step: (payout: Payout) => Promise<void>): Promise<void> {
  const payout = state.payout
  return payout === null ? Promise.resolve() : act(state, () => step(payout))
}

function resolve(flag: Flag, note: string): Promise<void> {
  return onPayout((payout) => clearFlag(state, payout, flag.id, note))
}

function approve(): Promise<void> {
  return onPayout((payout) => decide(state, payout, null))
}

function reject(reason: string): Promise<void> {
  return onPayout((payout) => decide(state, payout, reason))
}

function pageOf(documentId: string, page: number): Promise<Blob> {
  return loadPage(state.pack?.id ?? '', documentId, page)
}

onMounted(() => act(state, () => refreshQueue(state)))
</script>

<template>
  <!-- Three columns from 1024px (a laptop), stacked below; the minimums fit 1024px. -->
  <div class="grid flex-1 gap-4 p-4 lg:grid-cols-[15rem_minmax(20rem,1fr)_minmax(22rem,1.3fr)]">
    <PayoutQueue :payouts="state.queue" :selected-id="state.payout?.id ?? null" @select="select" />
    <main class="flex min-w-0 flex-col gap-4">
      <p v-if="state.notice" class="rounded bg-emerald-50 p-3 text-sm text-emerald-900" role="status">
        {{ $t(state.notice) }}
      </p>
      <p v-if="state.error" class="rounded bg-red-50 p-3 text-sm text-red-800" role="alert">{{ state.error }}</p>
      <p v-if="!state.payout" class="text-sm text-slate-500">{{ $t('draft.pickOne') }}</p>
      <template v-else>
        <PayoutDraft :payout="state.payout" :pack="state.pack" />
        <section class="flex flex-col gap-2">
          <h2 class="text-sm font-semibold uppercase text-slate-500">{{ $t('flags.heading') }}</h2>
          <p v-if="state.payout.flags.length === 0" class="text-sm text-slate-500">{{ $t('flags.none') }}</p>
          <ul class="flex flex-col gap-2">
            <FlagCard
              v-for="flag in state.payout.flags"
              :key="flag.id"
              :flag="flag"
              :busy="state.busy"
              @show="showFlagDocument(state, flag)"
              @resolve="(note) => resolve(flag, note)"
            />
          </ul>
        </section>
        <DecisionBar
          :blocker="blocker"
          :can-reject="rejectable"
          :busy="state.busy"
          @approve="approve"
          @reject="reject"
        />
      </template>
    </main>
    <DocumentViewer
      v-if="state.pack"
      v-model:shown="state.shownDocumentId"
      :documents="state.pack.documents"
      :load-page="pageOf"
    />
  </div>
</template>
