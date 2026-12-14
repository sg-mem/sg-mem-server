<script setup lang="ts">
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
    historyError.value = err instanceof Error ? err.message : '加载历史决策失败'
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
    entryError.value = err instanceof Error ? err.message : '读取失败'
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
    ElMessage.warning('需要问题 + 至少一个选项')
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
    error.value = err instanceof Error ? err.message : '决策失败'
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
        <h1>决策</h1>
        <p class="sub">
          服务端 agent 检索记忆后选择结论并落盘（需要配置 LLM 与启用服务器 agent）。
        </p>
      </div>
    </div>

    <el-form label-position="top">
      <el-form-item label="问题">
        <el-input v-model="question" type="textarea" :rows="3" placeholder="要决策的问题" />
      </el-form-item>
      <el-form-item label="选项（每行一个）">
        <el-input
          v-model="optionsText"
          type="textarea"
          :rows="4"
          placeholder="方案 A：…&#10;方案 B：…"
        />
      </el-form-item>
      <div class="toolbar">
        <el-button type="primary" :loading="loading" @click="solve">开始决策</el-button>
        <span class="muted">已识别 {{ options.length }} 个选项</span>
      </div>
    </el-form>

    <el-alert v-if="error" type="error" :closable="false" :title="error" />
    <div v-if="loading" class="muted">决策中…</div>

    <el-card v-if="result" shadow="never">
      <template #header>
        <div class="toolbar" style="justify-content: space-between">
          <b>决策结果</b>
          <span class="muted mono">
            <template v-if="result.model">{{ result.model }}</template>
            <template v-if="result.confidence != null"> · 置信度 {{ result.confidence }}</template>
          </span>
        </div>
      </template>
      <div v-if="result.selected" style="margin-bottom: 8px">
        选择：<el-tag type="success">{{ result.selected }}</el-tag>
      </div>
      <pre class="block">{{ result.answer || '（无回答）' }}</pre>
      <p v-if="result.rationale" style="margin: 12px 0 0"><b>理由：</b>{{ result.rationale }}</p>
      <p v-if="result.uri" class="muted mono" style="margin: 8px 0 0">记录：{{ result.uri }}</p>

      <template v-if="result.evidence?.length">
        <el-divider content-position="left">证据</el-divider>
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
          <b>历史决策</b>
          <el-button link :loading="historyLoading" @click="loadHistory">刷新</el-button>
        </div>
      </template>
      <div v-if="historyLoading" class="muted">加载中…</div>
      <el-alert v-else-if="historyError" type="error" :closable="false" :title="historyError" />
      <div v-else-if="history.length === 0" class="muted">
        还没有决策记录。每次「开始决策」都会在当前空间落一条。
      </div>
      <div v-else class="list">
        <div v-for="item in history" :key="item.uri" class="item-card">
          <h3>{{ item.title }}</h3>
          <div class="meta">{{ item.updated }} · {{ item.uri }}</div>
          <div>
            <el-button link type="primary" @click="openEntry(item)">查看全文</el-button>
          </div>
        </div>
      </div>
    </el-card>

    <el-drawer v-model="entryVisible" title="决策全文" size="min(560px, 94vw)">
      <div v-if="entryLoading" class="muted">加载中…</div>
      <el-alert v-else-if="entryError" type="error" :closable="false" :title="entryError" />
      <template v-else-if="entry">
        <h3>{{ entry.title }}</h3>
        <div class="meta muted mono">{{ entry.uri }}</div>
        <pre class="block" style="margin-top: 10px">{{ entry.content }}</pre>
      </template>
    </el-drawer>
  </div>
</template>
