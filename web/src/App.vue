<script setup lang="ts">
// Signed out: the sign-in form. Signed in: the page picked in the header (the approvals
// or the nightly reconciliation), under a bar saying who is signed in and in which role.
import { onMounted, ref } from 'vue'
import SignInForm from '@/components/SignInForm.vue'
import ApprovalPage from '@/pages/ApprovalPage.vue'
import ReconciliationPage from '@/pages/ReconciliationPage.vue'
import { messageOf } from '@/lib/api'
import { DEMO_ACCOUNTS } from '@/lib/demoAccounts'
import { PAGES, type PageName } from '@/lib/pages'
import { currentUser, restoreSession, signIn, signOut } from '@/lib/session'

const page = ref<PageName>('approvals')
const busy = ref(false)
const error = ref<string | null>(null)

async function submit(username: string, password: string): Promise<void> {
  busy.value = true
  error.value = null
  try {
    await signIn(username, password)
  } catch (failure) {
    error.value = messageOf(failure)
  } finally {
    busy.value = false
  }
}

onMounted(restoreSession)
</script>

<template>
  <div class="flex min-h-screen flex-col">
    <header v-if="currentUser" class="flex items-center justify-between bg-slate-900 px-4 py-2 text-white">
      <span class="flex items-center gap-4">
        <h1 class="font-semibold">{{ $t('app.title') }}</h1>
        <nav class="flex gap-1 text-sm">
          <button
            v-for="name in PAGES"
            :key="name"
            class="rounded px-2 py-1"
            :class="name === page ? 'bg-white text-slate-900' : 'hover:bg-slate-700'"
            :aria-current="name === page ? 'page' : undefined"
            @click="page = name"
          >
            {{ $t(`pages.${name}`) }}
          </button>
        </nav>
      </span>
      <span class="flex items-center gap-4 text-sm">
        {{ $t('app.signedInAs', { name: currentUser.display_name, role: $t(`roles.${currentUser.role}`) }) }}
        <button class="underline" @click="signOut">{{ $t('app.signOut') }}</button>
      </span>
    </header>
    <template v-if="currentUser">
      <ApprovalPage v-if="page === 'approvals'" :key="currentUser.username" :me="currentUser" />
      <ReconciliationPage v-else :key="`reconciliation-${currentUser.username}`" />
    </template>
    <SignInForm v-else :busy="busy" :error="error" :demo-accounts="DEMO_ACCOUNTS" @submit="submit" />
  </div>
</template>
