<script setup lang="ts">
import { t } from '@/i18n'

import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'

import { listMemory, readMemory, solveDecision } from '@/api'
import type { DecisionResult, MemoryEntry, MemoryListItem } from '@/api/types'

const question = ref('')
const optionsText = ref('')
const loading = ref(false)
const error = ref('')
const result = ref<DecisionResult | null>(null)

const history = ref<MemoryListItem[]>([])
const historyLoading = ref(false)
const historyError = ref('')
const entryVisible = ref(false)
const entryLoading = ref(false)
const entryError = ref('')
const entry = ref<MemoryEntry | null>(null)

async function loadHistory(): Promise<void> {
  historyLoading.value = true
  historyError.value = ''
  try {
    const data = await listMemory({ type: 'decision', limit: 20 })
    history.value = data.entries
  } catch (err) {
    historyError.value = err instanceof Error ? err.message : t("m.5f02deb0fa")
  } finally {
    historyLoading.value = false
  }
}

async function openEntry(item: MemoryListItem): Promise<void> {
  entryVisible.value = true
  entryLoading.value = true
  entryError.value = ''
  entry.value = null
  try {
    entry.value = await readMemory(item.uri)
  } catch (err) {
    entryError.value = err instanceof Error ? err.message : t("m.de62343bbc")
  } finally {
    entryLoading.value = false
  }
}

onMounted(loadHistory)

const options = computed(() =>
  optionsText.value
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean),
)

async function solve(): Promise<void> {
  if (!question.value.trim() || options.value.length === 0) {
    ElMessage.warning(t("m.9aedc60cf8"))
    return
  }
  loading.value = true
  error.value = ''
  result.value = null
  try {
    result.value = await solveDecision({
      question: question.value.trim(),
      options: options.value,
    })
  } catch (err) {
    error.value = err instanceof Error ? err.message : t("m.f14ab92f27")
  } finally {
    loading.value = false
  }
  await loadHistory()
}
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h1>{{ t("m.5fd3a15c36") }}</h1>
        <p class="sub"> {{ t("m.a6c02a711d") }} </p>
      </div>
    </div>

    <el-form label-position="top">
      <el-form-item :label="t('m.5dc99f6efe')">
        <el-input v-model="question" type="textarea" :rows="3" :placeholder="t('m.caacd72874')" />
      </el-form-item>
      <el-form-item :label="t('m.d69907870c')">
        <el-input
          v-model="optionsText"
          type="textarea"
          :rows="4"
          :placeholder="t('m.363eed355b')"
        />
      </el-form-item>
      <div class="toolbar">
        <el-button type="primary" :loading="loading" @click="solve">{{ t("m.bbf4665503") }}</el-button>
        <span class="muted">{{ t("m.2711015bc0", { p0: options.length }) }}</span>
      </div>
    </el-form>

    <el-alert v-if="error" type="error" :closable="false" :title="error" />
    <div v-if="loading" class="muted">{{ t("m.dacb521aa0") }}</div>

    <el-card v-if="result" shadow="never">
      <template #header>
        <div class="toolbar" style="justify-content: space-between">
          <b>{{ t("m.5e6a9f86b6") }}</b>
          <span class="muted mono">
            <template v-if="result.model">{{ result.model }}</template>
            <template v-if="result.confidence != null"> {{ t("m.b8d9a8d8f6", { p0: result.confidence }) }}</template>
          </span>
        </div>
      </template>
      <div v-if="result.selected" style="margin-bottom: 8px">
        {{ t("m.3bb78c6ab9") }}<el-tag type="success">{{ result.selected }}</el-tag>
      </div>
      <pre class="block">{{ result.answer || t("m.51e77df1a7") }}</pre>
      <p v-if="result.rationale" style="margin: 12px 0 0"><b>{{ t("m.88e1c926b7") }}</b>{{ result.rationale }}</p>
      <p v-if="result.uri" class="muted mono" style="margin: 8px 0 0">{{ t("m.43fe3d0d0e", { p0: result.uri }) }}</p>

      <template v-if="result.evidence?.length">
        <el-divider content-position="left">{{ t("m.a1619f59fe") }}</el-divider>
        <div class="list">
          <div v-for="item in result.evidence" :key="item.uri" class="item-card">
            <h3>{{ item.title }}</h3>
            <div class="meta">{{ item.type }} · {{ item.uri }}</div>
            <pre class="block">{{ item.snippet }}</pre>
          </div>
        </div>
      </template>
    </el-card>

    <el-card shadow="never">
      <template #header>
        <div class="toolbar" style="justify-content: space-between">
          <b>{{ t("m.2f2caabbca") }}</b>
          <el-button link :loading="historyLoading" @click="loadHistory">{{ t("m.694fc5efa9") }}</el-button>
        </div>
      </template>
      <div v-if="historyLoading" class="muted">{{ t("m.fb4ca1cf1b") }}</div>
      <el-alert v-else-if="historyError" type="error" :closable="false" :title="historyError" />
      <div v-else-if="history.length === 0" class="muted"> {{ t("m.75cb5088c9") }} </div>
      <div v-else class="list">
        <div v-for="item in history" :key="item.uri" class="item-card">
          <h3>{{ item.title }}</h3>
          <div class="meta">{{ item.updated }} · {{ item.uri }}</div>
          <div>
            <el-button link type="primary" @click="openEntry(item)">{{ t("m.a6eebb9012") }}</el-button>
          </div>
        </div>
      </div>
    </el-card>

    <el-drawer v-model="entryVisible" :title="t('m.e2d3011f87')" size="min(560px, 94vw)">
      <div v-if="entryLoading" class="muted">{{ t("m.fb4ca1cf1b") }}</div>
      <el-alert v-else-if="entryError" type="error" :closable="false" :title="entryError" />
      <template v-else-if="entry">
        <h3>{{ entry.title }}</h3>
        <div class="meta muted mono">{{ entry.uri }}</div>
        <pre class="block" style="margin-top: 10px">{{ entry.content }}</pre>
      </template>
    </el-drawer>
  </div>
</template>
