<script setup lang="ts">
import { t } from '@/i18n'

import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import { fetchTrash, purgeTrash, restoreTrash } from '@/api'
import type { SpaceSummary } from '@/api/types'

const spaces = ref<SpaceSummary[]>([])
const retentionDays = ref(30)
const loading = ref(false)
const error = ref('')

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const result = await fetchTrash()
    spaces.value = result.spaces
    retentionDays.value = result.trash.retentionDays
  } catch (err) {
    error.value = err instanceof Error ? err.message : t("m.866b795eae")
  } finally {
    loading.value = false
  }
}

async function restore(space: SpaceSummary): Promise<void> {
  try {
    await ElMessageBox.confirm(t("m.f8d4d0971b", { p0: space.name }), t("m.453635c581"), { type: 'warning' })
    await restoreTrash(space.id)
    ElMessage.success(t("m.453a601770"))
    await load()
  } catch (err) {
    if (err instanceof Error) ElMessage.error(err.message)
  }
}

async function purge(space: SpaceSummary): Promise<void> {
  try {
    await ElMessageBox.confirm(t("m.d90db694ea", { p0: space.name }), t("m.7327966572"), {
      type: 'error',
      confirmButtonText: t("m.7327966572"),
    })
    await purgeTrash(space.id)
    ElMessage.success(t("m.557a52f9bb"))
    await load()
  } catch (err) {
    if (err instanceof Error) ElMessage.error(err.message)
  }
}

onMounted(load)
</script>

<template>
  <div class="page">
    <h2>{{ t("m.2896bd79f2") }}</h2>
    <p class="muted">{{ t("m.3edc5bd75b", { p0: retentionDays }) }}</p>
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />

    <el-table v-loading="loading" :data="spaces" class="table">
      <el-table-column prop="name" :label="t('m.1a1d03f3dc')" min-width="160" />
      <el-table-column prop="ownerName" :label="t('m.b01ecc8ca0')" width="130" />
      <el-table-column prop="trashedFrom" :label="t('m.49473dbdb6')" min-width="200" />
      <el-table-column prop="trashedAt" :label="t('m.3b89bb87a1')" min-width="180" />
      <el-table-column :label="t('m.2b6bc0f293')" width="180" fixed="right">
        <template #default="{ row }">
          <el-button text type="primary" @click="restore(row)">{{ t("m.c7db6d4f1a") }}</el-button>
          <el-button text type="danger" @click="purge(row)">{{ t("m.7327966572") }}</el-button>
        </template>
      </el-table-column>
    </el-table>
  </div>
</template>

<style scoped>
.table {
  margin-top: 16px;
}
</style>
