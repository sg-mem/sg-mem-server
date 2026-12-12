<script setup lang="ts">
import { ref } from 'vue'
import { ChatDotRound, MagicStick } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'

import { reflectMemory } from '@/api'
import type { QueryResult } from '@/api/types'

const SUMMARY_QUESTION = '请总结这个记忆库当前的核心内容（偏好、实体、事件、经验、决策）。'

const question = ref('')
const loading = ref(false)
const error = ref('')
const result = ref<QueryResult | null>(null)

async function ask(summary: boolean): Promise<void> {
  const text = summary ? SUMMARY_QUESTION : question.value.trim()
  if (!text) {
    ElMessage.warning('请输入问题')
    return
  }
  loading.value = true
  error.value = ''
  result.value = null
  try {
    result.value = await reflectMemory(text, 8)
  } catch (err) {
    error.value = err instanceof Error ? err.message : '请求失败'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h1>Agent Bot</h1>
        <p class="sub">
          服务端记忆召回：先检索证据，配置了 LLM 时再由服务器 agent 综合回答；未配置则只返回检索结果。
        </p>
      </div>
    </div>

    <el-input
      v-model="question"
      type="textarea"
      :rows="4"
      placeholder="问记忆库一个问题，例如：我上次决定用什么方案？"
    />
    <div class="toolbar">
      <el-button type="primary" :icon="ChatDotRound" :loading="loading" @click="ask(false)">
        提问
      </el-button>
      <el-button :icon="MagicStick" :loading="loading" @click="ask(true)">总结当前记忆库</el-button>
    </div>

    <el-alert v-if="error" type="error" :closable="false" :title="error" />
    <div v-if="loading" class="muted">agent 处理中…</div>

    <template v-if="result">
      <el-card shadow="never">
        <template #header>
          <div class="toolbar" style="justify-content: space-between">
            <b>回答</b>
            <span class="muted mono">
              模式 {{ result.mode }}
              <template v-if="result.model"> · {{ result.model }}</template>
              <template v-if="result.searchMode"> · 检索 {{ result.searchMode }}</template>
            </span>
          </div>
        </template>
        <pre class="block answer">{{ result.answer || '（agent 未给出回答）' }}</pre>
        <el-alert
          v-if="result.note"
          type="info"
          :closable="false"
          :title="result.note"
          style="margin-top: 12px"
        />
      </el-card>

      <el-card shadow="never">
        <template #header>
          <b>证据（{{ result.evidence?.length || 0 }}）</b>
        </template>
        <div v-if="!result.evidence?.length" class="muted">没有检索到证据。</div>
        <div v-else class="list">
          <div v-for="item in result.evidence" :key="item.uri" class="item-card">
            <h3>{{ item.title }}</h3>
            <div class="meta">{{ item.type }} · {{ item.uri }}</div>
            <pre class="block">{{ item.snippet }}</pre>
          </div>
        </div>
      </el-card>
    </template>
  </div>
</template>

<style scoped>
.answer {
  border-left: 4px solid var(--sgm-accent);
  background: #f8fbff;
}
</style>
