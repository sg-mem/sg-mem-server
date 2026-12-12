<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { fetchAudit } from '@/api'
import type { AuditEvent } from '@/api/types'

const events = ref<AuditEvent[]>([])
const loading = ref(false)
const error = ref('')
const spaceId = ref('')

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const result = await fetchAudit(200, spaceId.value.trim() || undefined)
    events.value = result.events
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载失败'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>审计日志</h2>
        <p class="muted">登录、空间/成员/密钥变更、配置与蒸馏审批都会记录；不存正文与密钥。</p>
      </div>
      <div class="toolbar">
        <el-input v-model="spaceId" placeholder="按空间 ID 过滤" clearable style="width: 220px" />
        <el-button :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />
    <el-table v-loading="loading" :data="events" class="table">
      <el-table-column prop="id" label="#" width="70" />
      <el-table-column prop="ts" label="时间" width="190" />
      <el-table-column prop="actorKind" label="来源" width="110" />
      <el-table-column prop="actorUserId" label="操作者" min-width="150" />
      <el-table-column prop="spaceId" label="空间" min-width="150" />
      <el-table-column prop="action" label="动作" width="200" />
      <el-table-column prop="target" label="目标" min-width="180" />
      <el-table-column label="详情" min-width="220">
        <template #default="{ row }">
          <code v-if="row.detail" class="detail">{{ JSON.stringify(row.detail) }}</code>
          <span v-else class="muted">-</span>
        </template>
      </el-table-column>
    </el-table>
  </div>
</template>

<style scoped>
.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}
.toolbar {
  display: flex;
  gap: 8px;
}
.table {
  margin-top: 16px;
}
.detail {
  font-size: 12px;
  word-break: break-all;
}
</style>
