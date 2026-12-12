<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import { fetchConfigStatus, fetchCurrentSpace, fetchHealth, fetchSpace } from '@/api'
import type { ConfigStatus, CurrentSpaceInfo, HealthInfo, SpaceDetail } from '@/api/types'
import { useSessionStore } from '@/stores/session'
import { useSpaceStore } from '@/stores/space'

const router = useRouter()
const session = useSessionStore()
const spaceStore = useSpaceStore()

const loading = ref(true)
const error = ref('')
const current = ref<CurrentSpaceInfo | null>(null)
const detail = ref<SpaceDetail | null>(null)
const health = ref<HealthInfo | null>(null)
const config = ref<ConfigStatus | null>(null)

const isAdmin = computed(() => session.user?.role === 'admin')
const stats = computed(() => detail.value?.stats)

const checklist = computed(() => {
  const c = config.value
  if (!c) return []
  const emb = c.embedding ?? { enabled: false, reason: '' }
  const llm = c.llm ?? {}
  const agent = c.agent ?? { enabled: false, reason: '' }
  const cap = c.capture ?? {}
  return [
    { ok: Boolean(c.dataDir), optional: false, title: '数据目录', desc: c.dataDir || '未设置' },
    {
      ok: !emb.enabled || Boolean(emb.model),
      optional: true,
      title: '向量检索',
      desc: emb.enabled ? `${emb.model}（${emb.reason || '已就绪'}）` : '使用内置关键词检索',
    },
    {
      ok: Boolean(llm.baseURL && llm.model),
      optional: true,
      title: 'LLM',
      desc: llm.baseURL && llm.model ? llm.model : '未配置；Agent Bot 与自动蒸馏不可用',
    },
    {
      ok: !agent.enabled || Boolean(llm.baseURL && llm.model),
      optional: true,
      title: '服务器 Agent',
      desc: agent.enabled ? '已启用' : '未启用',
    },
    {
      ok: cap.enabled !== false,
      optional: true,
      title: '对话捕获',
      desc: cap.enabled !== false ? '已开启' : '已关闭',
    },
  ]
})

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    if (!spaceStore.loaded) await spaceStore.refresh(isAdmin.value ? 'all' : 'mine')
    current.value = await fetchCurrentSpace()
    if (current.value?.spaceId) {
      detail.value = (await fetchSpace(current.value.spaceId)).space
    }
    if (isAdmin.value) {
      try {
        const [h, c] = await Promise.all([fetchHealth(), fetchConfigStatus()])
        health.value = h
        config.value = c
      } catch {
        // 系统状态加载失败不影响空间概览。
      }
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载失败'
  } finally {
    loading.value = false
  }
}

function goto(path: string): void {
  if (path.startsWith('/')) void router.push(path)
}

onMounted(load)
</script>

<template>
  <div v-loading="loading" class="page">
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />

    <el-card v-if="current" shadow="never" class="block">
      <template #header>
        <div class="card-head">
          <b>当前空间 · {{ current.space.spaceName || current.space.spaceId }}</b>
          <el-tag size="small">{{ current.space.role }} · {{ current.space.memoryAccess }}</el-tag>
        </div>
      </template>
      <el-descriptions :column="4" border>
        <el-descriptions-item label="条目">{{ stats?.entries ?? 0 }}</el-descriptions-item>
        <el-descriptions-item label="成员">{{ stats?.members ?? 0 }}</el-descriptions-item>
        <el-descriptions-item label="文件">{{ stats?.files ?? 0 }}</el-descriptions-item>
        <el-descriptions-item label="捕获行数">{{ stats?.captures?.lines ?? 0 }}</el-descriptions-item>
      </el-descriptions>
      <div class="quick">
        <el-button @click="goto('/search')">检索记忆</el-button>
        <el-button @click="goto('/spaces')">空间成员与规则</el-button>
        <el-button @click="goto('/keys')">管理 key</el-button>
      </div>
      <p class="muted mono">{{ current.spaceDir }}</p>
    </el-card>

    <el-card v-if="isAdmin && checklist.length" shadow="never" class="block">
      <template #header><b>系统状态</b></template>
      <el-table :data="checklist" size="small">
        <el-table-column label="检查项" width="160">
          <template #default="{ row }">{{ row.title }}</template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="row.ok ? 'success' : row.optional ? 'info' : 'danger'">
              {{ row.ok ? '正常' : row.optional ? '未启用' : '需设置' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="desc" label="说明" min-width="260" />
      </el-table>
      <p v-if="health" class="muted">
        用户 {{ health.counts.users ?? 0 }} · 空间 {{ health.counts.spaces ?? 0 }} ·
        key {{ health.counts.keys ?? 0 }}
      </p>
    </el-card>

    <el-card v-if="isAdmin" shadow="never" class="block">
      <template #header><b>系统配置入口</b></template>
      <el-button type="primary" @click="goto('/settings')">打开系统设置</el-button>
      <el-button @click="goto('/users')">用户管理</el-button>
      <el-button @click="goto('/trash')">回收站</el-button>
    </el-card>
  </div>
</template>

<style scoped>
.block {
  margin-bottom: 18px;
}
.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.quick {
  margin-top: 14px;
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}
.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  margin: 12px 0 0;
}
</style>
