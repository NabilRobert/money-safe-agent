<script setup lang="ts">
// The source documents beside the draft, one tab per document. Pages arrive as PNGs the
// server drew (app/packs/pages.py), never the supplier's own file, so nothing in a PDF can
// run here. They are fetched with the session's token through `loadPage`, which keeps this
// component free of any one page's API, and shown as blob URLs that are released when
// another document is picked.
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { PackDocument } from '@/lib/schemas'

const props = defineProps<{
  documents: PackDocument[]
  loadPage: (documentId: string, page: number) => Promise<Blob>
}>()
const shownId = defineModel<string | null>('shown', { required: true })

const pageUrls = ref<string[]>([])
const loading = ref(false)
const failure = ref<string | null>(null)
const shown = computed(() => props.documents.find((document) => document.id === shownId.value))
let generation = 0 // A newer pick makes an older, slower load drop its pages.

function releasePages(): void {
  pageUrls.value.forEach((url) => URL.revokeObjectURL(url))
  pageUrls.value = []
}

async function showPages(document: PackDocument | undefined): Promise<void> {
  const mine = ++generation
  releasePages()
  failure.value = null
  if (document === undefined) return
  loading.value = true
  try {
    const numbers = Array.from({ length: document.pages }, (_, index) => index + 1)
    const blobs = await Promise.all(numbers.map((page) => props.loadPage(document.id, page)))
    const urls = blobs.map((blob) => URL.createObjectURL(blob))
    if (mine === generation) pageUrls.value = urls
    else urls.forEach((url) => URL.revokeObjectURL(url))
  } catch (error) {
    if (mine === generation) failure.value = error instanceof Error ? error.message : String(error)
  } finally {
    if (mine === generation) loading.value = false
  }
}

watch(shown, showPages, { immediate: true })
onBeforeUnmount(() => {
  generation++
  releasePages()
})
</script>

<template>
  <section class="flex min-h-0 min-w-0 flex-col gap-2">
    <h2 class="text-sm font-semibold uppercase text-slate-500">{{ $t('documents.heading') }}</h2>
    <p v-if="documents.length === 0" class="text-sm text-slate-500">{{ $t('documents.none') }}</p>
    <div class="flex flex-wrap gap-1" role="tablist">
      <button
        v-for="document in documents"
        :key="document.id"
        class="rounded-t border-b-2 px-3 py-1 text-sm"
        :class="document.id === shownId ? 'border-slate-900 font-medium' : 'border-transparent text-slate-600'"
        role="tab"
        :aria-selected="document.id === shownId"
        @click="shownId = document.id"
      >
        {{ $t(`documents.kinds.${document.kind}`) }}
      </button>
    </div>
    <p v-if="loading" class="text-sm text-slate-500">{{ $t('documents.loading') }}</p>
    <p v-else-if="failure" class="text-sm text-red-700" role="alert">
      {{ $t('errors.unexpected', { message: failure }) }}
    </p>
    <p v-else-if="shown && shown.pages === 0" class="text-sm text-slate-500">{{ $t('documents.noPages') }}</p>
    <div class="flex flex-col gap-3 overflow-y-auto">
      <img
        v-for="(url, index) in pageUrls"
        :key="url"
        :src="url"
        class="w-full border bg-white shadow-sm"
        :alt="$t('documents.page', { page: index + 1, pages: pageUrls.length })"
      />
    </div>
  </section>
</template>
