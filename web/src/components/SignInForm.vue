<script setup lang="ts">
// The sign-in form. It only collects the two fields; the parent signs in and passes back
// any refusal as `error`. On the public demo it also lists the demo accounts (D25), and
// "Use" fills the form with one; signing in is still the person's own click.
import { ref } from 'vue'
import type { DemoAccount } from '@/lib/demoAccounts'

defineProps<{ busy: boolean; error: string | null; demoAccounts: DemoAccount[] }>()
const emit = defineEmits<{ submit: [username: string, password: string] }>()

const username = ref('')
const password = ref('')

function useAccount(account: DemoAccount): void {
  username.value = account.username
  password.value = account.password
}
</script>

<template>
  <div class="mx-auto mt-24 flex w-full max-w-sm flex-col gap-4 rounded-lg bg-white p-6 shadow">
    <form class="flex flex-col gap-4" @submit.prevent="emit('submit', username, password)">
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
    <section v-if="demoAccounts.length" class="flex flex-col gap-2 border-t pt-4 text-sm" data-test="demo-accounts">
      <h2 class="font-semibold">{{ $t('signIn.demo.heading') }}</h2>
      <p class="text-slate-600">{{ $t('signIn.demo.note') }}</p>
      <ul class="flex flex-col gap-2">
        <li v-for="account in demoAccounts" :key="account.username" class="flex items-center justify-between gap-2">
          <span>
            {{ $t('signIn.demo.account', { name: account.display_name, role: $t(`roles.${account.role}`) }) }}
            <span class="block font-mono text-xs text-slate-600">{{ account.username }} / {{ account.password }}</span>
          </span>
          <button type="button" class="rounded border px-3 py-1" @click="useAccount(account)">
            {{ $t('signIn.demo.use') }}
          </button>
        </li>
      </ul>
    </section>
  </div>
</template>
