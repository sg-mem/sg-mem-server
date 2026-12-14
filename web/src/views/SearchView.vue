<script setup lang="ts">
import { ref } from 'vue'
import { Search } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'

import { readMemory, searchMemory } from '@/api'
import type { MemoryEntry, MemoryHit, SearchResult } from '@/api/types'

const TYPES = [
  { label: '全部类型', value: '' },
  { label: 'preference · 偏好', value: 'preference' },
  { label: 'entity · 实体', value: 'entity' },
  { label: 'event · 事件', value: 'event' },
  { label: 'experience · 经验', value: 'experience' },
  { label: 'note · 笔记', value: 'note' },
  { label: 'resource · 资料', value: 'resource' },
  { label: 'wiki · 知识', value: 'wiki' },
  { label: 'decision · 决策', value: 'decision' },
]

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
    ElMessage.warning('请输入检索关键词')
    return
  }
  loading.value = true
  error.value = ''
  searched.value = true
  try {
    result.value = await searchMemory({
      query: text,
      type: type.value || undefined,
      limit: 20,
    })
  } catch (err) {
    result.value = null
    error.value = err instanceof Error ? err.message : '检索失败'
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
    entryError.value = err instanceof Error ? err.message : '读取失败'
  } finally {
    entryLoading.value = false
  }
}
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h1>记忆检索</h1>
        <p class="sub">检索服务自身记忆库（关键词打分，启用向量后自动融合）。</p>
      </div>
    </div>

    <div class="toolbar">
      <el-input
        v-model="query"
        placeholder="输入关键词，例如：发布流程 / 偏好 / 决策"
        style="max-width: 420px"
        clearable
        @keyup.enter="runSearch"
      >
        <template #append>
          <el-button :icon="Search" :loading="loading" @click="runSearch">检索</el-button>
        </template>
      </el-input>
      <el-select v-model="type" style="width: 190px" @change="searched && runSearch()">
        <el-option v-for="item in TYPES" :key="item.value" :label="item.label" :value="item.value" />
      </el-select>
    </div>

    <el-alert v-if="error" type="error" :closable="false" :title="error" />

    <div v-if="loading" class="muted">检索中…</div>

    <template v-else-if="result">
      <div class="muted">
        模式 {{ result.mode }} · 命中 {{ result.total }} 条<template v-if="result.note">
          · {{ result.note }}
        </template>
      </div>
      <div v-if="result.results.length === 0 && searched" class="muted">没有匹配的记忆。</div>
      <div class="list">
        <div v-for="hit in result.results" :key="hit.uri" class="item-card">
          <h3>{{ hit.title }}</h3>
          <div class="meta">
            {{ hit.type }} · {{ hit.uri }} · score {{ scoreOf(hit) }}
            <template v-if="hit.tags?.length"> · 标签 {{ hit.tags.join(' / ') }}</template>
          </div>
          <pre class="block">{{ hit.snippet }}</pre>
          <div>
            <el-button link type="primary" @click="openEntry(hit)">查看全文</el-button>
          </div>
        </div>
      </div>
    </template>

    <div v-else class="muted">输入关键词后回车开始检索。</div>

    <el-drawer v-model="drawerVisible" title="记忆全文" size="560px">
      <el-skeleton v-if="entryLoading" :rows="8" animated />
      <el-alert v-else-if="entryError" type="error" :closable="false" :title="entryError" />
      <template v-else-if="entry">
        <div class="meta muted" style="margin-bottom: 10px; word-break: break-all">
          {{ entry.type }} · {{ entry.uri }}<br>
          创建 {{ entry.created }} · 更新 {{ entry.updated }}
          <template v-if="entry.source"> · 来源 {{ entry.source }}</template>
        </div>
        <pre class="block">{{ entry.content }}</pre>
      </template>
    </el-drawer>
  </div>
</template>
