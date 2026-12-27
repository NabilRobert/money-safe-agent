<script setup lang="ts">
// One failed check: its reason, a button to open the document it is about, and, while it
// is open, a note to clear it with. Clearing is recorded with the note (docs/api.md).
import { computed, ref } from 'vue'
import { isOpen } from '@/lib/approvals'
import type { Flag } from '@/lib/schemas'

const props = defineProps<{ flag: Flag; busy: boolean }>()
const emit = defineEmits<{ resolve: [note: string]; show: [] }>()

const note = ref('')
const open = computed(() => isOpen(props.flag))
const canClear = computed(() => note.value.trim() !== '' && !props.busy)
</script>

<template>
  <li class="rounded border p-3" :class="open ? 'border-amber-300 bg-amber-50' : 'border-slate-200 bg-slate-50'">
    <p class="text-sm">{{ flag.reason }}</p>
    <button class="mt-1 text-xs text-slate-700 underline" type="button" @click="emit('show')">
      {{ $t('flags.show') }}
    </button>
    <form v-if="open" class="mt-2 flex gap-2" @submit.prevent="emit('resolve', note.trim())">
      <input
        v-model="note"
        class="flex-1 rounded border px-2 py-1 text-sm"
        :placeholder="$t('flags.notePlaceholder')"
        :aria-label="$t('flags.notePlaceholder')"
        maxlength="2000"
      />
      <button class="rounded bg-amber-700 px-3 py-1 text-sm text-white disabled:opacity-50" :disabled="!canClear">
        {{ $t('flags.clear') }}
      </button>
    </form>
    <p v-else class="mt-1 text-xs text-slate-600">
      {{ $t('flags.clearedBy', { name: flag.resolved_by, note: flag.resolution_note }) }}
    </p>
  </li>
</template>
