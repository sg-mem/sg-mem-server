<script setup lang="ts">
import { t } from '@/i18n'

import { computed, ref } from 'vue'
import { Search } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'

import { readMemory, searchMemory } from '@/api'
import type { MemoryEntry, MemoryHit, SearchResult } from '@/api/types'

const TYPES = computed(() => [
  { label: t("m.c079e7d551"), value: '' },
  { label: t("m.c18092c8ac"), value: 'preference' },
  { label: t("m.ce5014b9e5"), value: 'entity' },
  { label: t("m.97e6555bb7"), value: 'event' },
  { label: t("m.0059ea8365"), value: 'experience' },
  { label: t("m.8a1aadc86a"), value: 'note' },
  { label: t("m.ec5422bafa"), value: 'resource' },
  { label: t("m.e8cd2b49f6"), value: 'wiki' },
  { label: t("m.beec5c7e44"), value: 'decision' },
])

const query = ref('')
const type = ref('')
const loading = ref(false)
const searched = ref(false)
const error = ref('')
const result = ref<SearchResult | null>(null)

const drawerVisible = ref(false)
const entryLoading = ref(false)
const entryError = ref('')
const entry = ref<MemoryEntry | null>(null)

async function runSearch(): Promise<void> {
  const text = query.value.trim()
  if (!text) {
    ElMessage.warning(t("m.0afc952a64"))
    return
  }
  loading.value = true
  error.value = ''
  searched.value = true
  try {
    result.value = await searchMemory({
      query: text,
      type: type.value || undefined,
    })
  } catch (err) {
    result.value = null
    error.value = err instanceof Error ? err.message : t("m.21a2625613")
  } finally {
    loading.value = false
  }
}

function scoreOf(hit: MemoryHit): string {
  return Number(hit.score ?? 0).toFixed(2)
}

async function openEntry(hit: MemoryHit): Promise<void> {
  drawerVisible.value = true
  entryLoading.value = true
  entryError.value = ''
  entry.value = null
  try {
    entry.value = await readMemory(hit.uri)
  } catch (err) {
    entryError.value = err instanceof Error ? err.message : t("m.de62343bbc")
  } finally {
    entryLoading.value = false
  }
}
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h1>{{ t("m.d5b35e0235") }}</h1>
        <p class="sub">{{ t("m.494df3728f") }}</p>
      </div>
    </div>

    <div class="toolbar">
      <el-input
        v-model="query"
        :placeholder="t('m.80901771b4')"
        style="max-width: 420px"
        clearable
        @keyup.enter="runSearch"
      >
        <template #append>
          <el-button :icon="Search" :loading="loading" @click="runSearch">{{ t("m.8bedce4e54") }}</el-button>
        </template>
      </el-input>
      <el-select v-model="type" style="width: 190px" @change="searched && runSearch()">
        <el-option v-for="item in TYPES" :key="item.value" :label="item.label" :value="item.value" />
      </el-select>
    </div>

    <el-alert v-if="error" type="error" :closable="false" :title="error" />

    <div v-if="loading" class="muted">{{ t("m.facb7454d6") }}</div>

    <template v-else-if="result">
      <div class="muted">
        {{ t("m.951d832256", { p0: result.mode, p1: result.total }) }}<template v-if="result.note">
          · {{ result.note }}
        </template>
      </div>
      <div v-if="result.results.length === 0 && searched" class="muted">{{ t("m.73bdb3882b") }}</div>
      <div class="list">
        <div v-for="hit in result.results" :key="hit.uri" class="item-card">
          <h3>{{ hit.title }}</h3>
          <div class="meta">
            {{ hit.type }} · {{ hit.uri }} · score {{ scoreOf(hit) }}
            <template v-if="hit.tags?.length"> {{ t("m.e6e8552913", { p0: hit.tags.join(' / ') }) }}</template>
          </div>
          <pre class="block">{{ hit.snippet }}</pre>
          <div>
            <el-button link type="primary" @click="openEntry(hit)">{{ t("m.a6eebb9012") }}</el-button>
          </div>
        </div>
      </div>
    </template>

    <div v-else class="muted">{{ t("m.4e5c11f8cc") }}</div>

    <el-drawer v-model="drawerVisible" :title="t('m.bfcdae3cab')" size="560px">
      <el-skeleton v-if="entryLoading" :rows="8" animated />
      <el-alert v-else-if="entryError" type="error" :closable="false" :title="entryError" />
      <template v-else-if="entry">
        <div class="meta muted" style="margin-bottom: 10px; word-break: break-all">
          {{ entry.type }} · {{ entry.uri }}<br> {{ t("m.c0cd714ac5", { p0: entry.created, p1: entry.updated }) }} <template v-if="entry.source"> {{ t("m.6138a70122", { p0: entry.source }) }}</template>
        </div>
        <pre class="block">{{ entry.content }}</pre>
      </template>
    </el-drawer>
  </div>
</template>
