<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'

import { createSpace, fetchSpaces } from '@/api'
import type { SpaceSummary } from '@/api/types'
import { useSessionStore } from '@/stores/session'
import { useSpaceStore } from '@/stores/space'

const props = withDefaults(defineProps<{ platform?: boolean }>(), { platform: false })
const router = useRouter()
const session = useSessionStore()
const spaceStore = useSpaceStore()

const spaces = ref<SpaceSummary[]>([])
const loading = ref(false)
const error = ref('')
const dialogVisible = ref(false)
const creating = ref(false)
const newName = ref('')

const isAdmin = computed(() => session.user?.role === 'admin')
const viewMode = computed<'mine' | 'all'>(() => (props.platform || isAdmin.value ? 'all' : 'mine'))

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const result = await fetchSpaces(viewMode.value)
    spaces.value = result.spaces
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载失败'
  } finally {
    loading.value = false
  }
}

async function submitCreate(): Promise<void> {
  const name = newName.value.trim()
  if (!name) {
    ElMessage.warning('请输入空间名')
    return
  }
  creating.value = true
  try {
    const result = await createSpace(name)
    ElMessage.success('空间已创建')
    dialogVisible.value = false
    newName.value = ''
    await spaceStore.refresh(viewMode.value)
    if (result.space?.id) {
      await router.push({ name: 'space-detail', params: { id: result.space.id } })
    } else {
      await load()
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '创建失败')
  } finally {
    creating.value = false
  }
}

function selectSpace(space: SpaceSummary): void {
  spaceStore.select(space.id)
  ElMessage.success(`已切换到「${space.name}」`)
}

function open(space: SpaceSummary): void {
  spaceStore.select(space.id)
  void router.push({ name: 'space-detail', params: { id: space.id }, query: { tab: 'overview' } })
}

onMounted(load)
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>{{ props.platform ? '空间管理' : '我的空间' }}</h2>
        <p class="muted">
          {{ props.platform
            ? '全平台所有空间；进入某个空间会切换到该空间的管理界面。'
            : '空间是记忆的边界：每个空间有自己的目录、成员与规则。' }}
        </p>
      </div>
      <el-button v-if="!props.platform" type="primary" @click="dialogVisible = true">新建空间</el-button>
    </div>

    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />

    <el-table v-loading="loading" :data="spaces" class="table">
      <el-table-column prop="name" label="空间" min-width="180">
        <template #default="{ row }">
          <router-link :to="{ name: 'space-detail', params: { id: row.id } }">
            {{ row.name }}
          </router-link>
          <el-tag v-if="row.id === spaceStore.currentId" size="small" class="ml8">当前</el-tag>
        </template>
      </el-table-column>
      <el-table-column v-if="props.platform" prop="ownerName" label="Owner" width="120" />
      <el-table-column prop="role" label="我的角色" width="110" />
      <el-table-column prop="memoryAccess" label="记忆范围" width="110" />
      <el-table-column prop="storagePath" label="存储位置" min-width="200" />
      <el-table-column prop="status" label="状态" width="100" />
      <el-table-column label="操作" width="220" fixed="right">
        <template #default="{ row }">
          <el-button text type="primary" @click="open(row)">
            {{ props.platform ? '进入空间' : '详情' }}
          </el-button>
          <el-button v-if="!props.platform" text @click="selectSpace(row)">设为当前</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog v-if="!props.platform" v-model="dialogVisible" title="新建空间" width="420px">
      <el-form label-position="top">
        <el-form-item label="空间名">
          <el-input v-model="newName" placeholder="例如：红警复刻" @keyup.enter="submitCreate" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="submitCreate">创建</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 18px;
}
.page-head h2 {
  margin: 0 0 6px;
}
.table {
  margin-top: 16px;
}
.ml8 {
  margin-left: 8px;
}
</style>
