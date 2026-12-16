<script setup lang="ts">
import { t } from '@/i18n'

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
    error.value = err instanceof Error ? err.message : t("m.866b795eae")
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
        <h2>{{ t("m.a722bf4356") }}</h2>
        <p class="muted">{{ t("m.ec6fc5110d") }}</p>
      </div>
      <div class="toolbar">
        <el-input v-model="spaceId" :placeholder="t('m.204b66a470')" clearable style="width: 220px" />
        <el-button :loading="loading" @click="load">{{ t("m.694fc5efa9") }}</el-button>
      </div>
    </div>
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />
    <el-table v-loading="loading" :data="events" class="table">
      <el-table-column prop="id" label="#" width="70" />
      <el-table-column prop="ts" :label="t('m.19fcb9eb25')" width="190" />
      <el-table-column prop="actorKind" :label="t('m.26ca20b161')" width="110" />
      <el-table-column prop="actorUserId" :label="t('m.6b0bc6432d')" min-width="150" />
      <el-table-column prop="spaceId" :label="t('m.1a1d03f3dc')" min-width="150" />
      <el-table-column prop="action" :label="t('m.c500cfabde')" width="200" />
      <el-table-column prop="target" :label="t('m.73e82552c8')" min-width="180" />
      <el-table-column :label="t('m.f26225bde6')" min-width="220">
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
