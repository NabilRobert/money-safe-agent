<script setup lang="ts">
// The sign-in form. It only collects the two fields; the parent signs in and passes back
// any refusal as `error`.
import { ref } from 'vue'

defineProps<{ busy: boolean; error: string | null }>()
const emit = defineEmits<{ submit: [username: string, password: string] }>()

const username = ref('')
const password = ref('')
</script>

<template>
  <form
    class="mx-auto mt-24 flex max-w-sm flex-col gap-4 rounded-lg bg-white p-6 shadow"
    @submit.prevent="emit('submit', username, password)"
  >
    <h1 class="text-xl font-semibold">{{ $t('signIn.heading') }}</h1>
    <label class="flex flex-col gap-1 text-sm">
      {{ $t('signIn.username') }}
      <input v-model="username" class="rounded border px-3 py-2" autocomplete="username" required />
    </label>
    <label class="flex flex-col gap-1 text-sm">
      {{ $t('signIn.password') }}
      <input
        v-model="password"
        class="rounded border px-3 py-2"
        type="password"
        autocomplete="current-password"
        required
      />
    </label>
    <p v-if="error" class="text-sm text-red-700" role="alert">{{ error }}</p>
    <button class="rounded bg-slate-900 px-4 py-2 font-medium text-white disabled:opacity-50" :disabled="busy">
      {{ busy ? $t('signIn.busy') : $t('signIn.submit') }}
    </button>
  </form>
</template>
