<script setup lang="ts">
// Signed out: the sign-in form. Signed in: the approval page, under a bar saying who is
// signed in and in which role.
import { onMounted, ref } from 'vue'
import SignInForm from '@/components/SignInForm.vue'
import ApprovalPage from '@/pages/ApprovalPage.vue'
import { DEMO_ACCOUNTS } from '@/lib/demoAccounts'
import { currentUser, restoreSession, signIn, signOut } from '@/lib/session'

const busy = ref(false)
const error = ref<string | null>(null)

async function submit(username: string, password: string): Promise<void> {
  busy.value = true
  error.value = null
  try {
    await signIn(username, password)
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : String(failure)
  } finally {
    busy.value = false
  }
}

onMounted(restoreSession)
</script>

<template>
  <div class="flex min-h-screen flex-col">
    <header v-if="currentUser" class="flex items-center justify-between bg-slate-900 px-4 py-2 text-white">
      <h1 class="font-semibold">{{ $t('app.title') }}</h1>
      <span class="flex items-center gap-4 text-sm">
        {{ $t('app.signedInAs', { name: currentUser.display_name, role: $t(`roles.${currentUser.role}`) }) }}
        <button class="underline" @click="signOut">{{ $t('app.signOut') }}</button>
      </span>
    </header>
    <ApprovalPage v-if="currentUser" :key="currentUser.username" :me="currentUser" />
    <SignInForm v-else :busy="busy" :error="error" :demo-accounts="DEMO_ACCOUNTS" @submit="submit" />
  </div>
</template>
