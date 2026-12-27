<script setup lang="ts">
// Approve or reject. When approving isn't possible the reason shows instead of a button
// that would only be refused; a rejection needs a reason (docs/api.md).
import { computed, ref } from 'vue'
import type { ApprovalBlocker } from '@/lib/approvals'

const props = defineProps<{ blocker: ApprovalBlocker | null; canReject: boolean; busy: boolean }>()
const emit = defineEmits<{ approve: []; reject: [reason: string] }>()

const rejecting = ref(false)
const reason = ref('')
const canConfirmReject = computed(() => reason.value.trim() !== '' && !props.busy)

function confirmReject(): void {
  emit('reject', reason.value.trim())
  rejecting.value = false
  reason.value = ''
}
</script>

<template>
  <section class="flex flex-col gap-2 rounded-lg bg-white p-4 shadow-sm">
    <p v-if="blocker" class="text-sm text-slate-600">{{ $t(`decision.blockers.${blocker}`) }}</p>
    <div class="flex gap-2">
      <button
        class="flex-1 rounded bg-emerald-700 px-4 py-2 font-medium text-white disabled:opacity-40"
        :disabled="blocker !== null || busy"
        @click="emit('approve')"
      >
        {{ $t('decision.approve') }}
      </button>
      <button
        v-if="canReject && !rejecting"
        class="rounded border border-red-700 px-4 py-2 text-red-700"
        :disabled="busy"
        @click="rejecting = true"
      >
        {{ $t('decision.reject') }}
      </button>
    </div>
    <form v-if="rejecting" class="flex flex-col gap-2" @submit.prevent="confirmReject">
      <textarea
        v-model="reason"
        class="rounded border px-2 py-1 text-sm"
        :placeholder="$t('decision.rejectReason')"
        :aria-label="$t('decision.rejectReason')"
        maxlength="2000"
      />
      <div class="flex gap-2">
        <button
          class="rounded bg-red-700 px-3 py-1 text-sm text-white disabled:opacity-50"
          :disabled="!canConfirmReject"
        >
          {{ $t('decision.confirmReject') }}
        </button>
        <button class="text-sm underline" type="button" @click="rejecting = false">{{ $t('decision.cancel') }}</button>
      </div>
    </form>
  </section>
</template>
