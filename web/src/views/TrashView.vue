<script setup lang="ts">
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
    error.value = err instanceof Error ? err.message : '加载失败'
  } finally {
    loading.value = false
  }
}

async function restore(space: SpaceSummary): Promise<void> {
  try {
    await ElMessageBox.confirm(`恢复空间「${space.name}」到原路径？key 授权不会自动恢复，需要新建 key。`, '恢复空间', { type: 'warning' })
    await restoreTrash(space.id)
    ElMessage.success('空间已恢复')
    await load()
  } catch (err) {
    if (err instanceof Error) ElMessage.error(err.message)
  }
}

async function purge(space: SpaceSummary): Promise<void> {
  try {
    await ElMessageBox.confirm(`彻底删除「${space.name}」？目录会被物理删除，不可恢复。`, '彻底删除', {
      type: 'error',
      confirmButtonText: '彻底删除',
    })
    await purgeTrash(space.id)
    ElMessage.success('已彻底删除')
    await load()
  } catch (err) {
    if (err instanceof Error) ElMessage.error(err.message)
  }
}

onMounted(load)
</script>

<template>
  <div class="page">
    <h2>回收站</h2>
    <p class="muted">保留期 {{ retentionDays }} 天；0 表示不自动清理，需要手动彻底删除。</p>
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />

    <el-table v-loading="loading" :data="spaces" class="table">
      <el-table-column prop="name" label="空间" min-width="160" />
      <el-table-column prop="ownerName" label="原 owner" width="130" />
      <el-table-column prop="trashedFrom" label="原路径" min-width="200" />
      <el-table-column prop="trashedAt" label="删除时间" min-width="180" />
      <el-table-column label="操作" width="180" fixed="right">
        <template #default="{ row }">
          <el-button text type="primary" @click="restore(row)">恢复</el-button>
          <el-button text type="danger" @click="purge(row)">彻底删除</el-button>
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
