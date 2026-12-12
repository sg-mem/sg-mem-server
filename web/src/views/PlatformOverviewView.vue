<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import { fetchAudit, fetchHealth } from '@/api'
import type { AuditEvent, HealthInfo } from '@/api/types'

const router = useRouter()
const loading = ref(true)
const error = ref('')
const health = ref<HealthInfo | null>(null)
const events = ref<AuditEvent[]>([])

const cards = [
  { key: 'users', label: '用户', path: '/platform/users' },
  { key: 'spaces', label: '空间', path: '/platform/spaces' },
  { key: 'keys', label: '有效 key', path: '/platform/spaces' },
  { key: 'trashedSpaces', label: '回收站空间', path: '/platform/trash' },
]

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const [h, a] = await Promise.all([fetchHealth(), fetchAudit(10)])
    health.value = h
    events.value = a.events
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载失败'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div v-loading="loading" class="page">
    <h2>平台概览</h2>
    <p class="muted">全平台运行数据与审计；这里不操作具体空间的记忆内容。</p>
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />

    <div class="cards">
      <el-card v-for="card in cards" :key="card.key" shadow="never" class="card" @click="router.push(card.path)">
        <div class="card-label">{{ card.label }}</div>
        <div class="card-value">{{ health?.counts?.[card.key] ?? 0 }}</div>
      </el-card>
    </div>

    <el-card shadow="never" class="block">
      <template #header><b>运行信息</b></template>
      <el-descriptions :column="2" border>
        <el-descriptions-item label="版本">{{ health?.version }}</el-descriptions-item>
        <el-descriptions-item label="数据目录">{{ health?.dataDir }}</el-descriptions-item>
        <el-descriptions-item label="配置文件">{{ health?.configPath || '-' }}</el-descriptions-item>
        <el-descriptions-item label="健康状态">
          <el-tag :type="health?.ok ? 'success' : 'danger'">{{ health?.ok ? '正常' : '异常' }}</el-tag>
        </el-descriptions-item>
      </el-descriptions>
      <div class="quick">
        <el-button type="primary" @click="router.push('/platform/settings')">系统设置</el-button>
        <el-button @click="router.push('/platform/audit')">审计日志</el-button>
      </div>
    </el-card>

    <el-card shadow="never" class="block">
      <template #header><b>最近审计</b></template>
      <el-table :data="events" size="small">
        <el-table-column prop="ts" label="时间" width="190" />
        <el-table-column prop="action" label="动作" width="180" />
        <el-table-column prop="actorUserId" label="操作者" min-width="140" />
        <el-table-column prop="spaceId" label="空间" min-width="150" />
        <el-table-column prop="target" label="目标" min-width="180" />
      </el-table>
    </el-card>
  </div>
</template>

<style scoped>
.cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
  gap: 14px;
  margin: 18px 0;
}
.card {
  cursor: pointer;
}
.card-label {
  color: var(--sgm-muted);
  font-size: 13px;
}
.card-value {
  font-size: 30px;
  font-weight: 700;
  margin-top: 6px;
}
.block {
  margin-top: 18px;
}
.quick {
  margin-top: 14px;
  display: flex;
  gap: 10px;
}
</style>
