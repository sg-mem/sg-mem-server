<script setup lang="ts">
import { t } from '@/i18n'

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
    error.value = err instanceof Error ? err.message : t("m.866b795eae")
  } finally {
    loading.value = false
  }
}

async function submitCreate(): Promise<void> {
  const name = newName.value.trim()
  if (!name) {
    ElMessage.warning(t("m.1e012b8ca4"))
    return
  }
  creating.value = true
  try {
    const result = await createSpace(name)
    ElMessage.success(t("m.08b269337e"))
    dialogVisible.value = false
    newName.value = ''
    await spaceStore.refresh(viewMode.value)
    if (result.space?.id) {
      await router.push({ name: 'space-detail', params: { id: result.space.id } })
    } else {
      await load()
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.a889286a51"))
  } finally {
    creating.value = false
  }
}

function selectSpace(space: SpaceSummary): void {
  spaceStore.select(space.id)
  ElMessage.success(t("m.90b955f8b9", { p0: space.name }))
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
        <h2>{{ props.platform ? t("m.e876b943e0") : t("m.0c62bc2620") }}</h2>
        <p class="muted">
          {{ props.platform
            ? t("m.53b3af5cb3")
            : t("m.b4880893ca") }}
        </p>
      </div>
      <el-button v-if="!props.platform" type="primary" @click="dialogVisible = true">{{ t("m.06dfc638e7") }}</el-button>
    </div>

    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />

    <el-table v-loading="loading" :data="spaces" class="table">
      <el-table-column prop="name" :label="t('m.1a1d03f3dc')" min-width="180">
        <template #default="{ row }">
          <router-link :to="{ name: 'space-detail', params: { id: row.id } }">
            {{ row.name }}
          </router-link>
          <el-tag v-if="row.id === spaceStore.currentId" size="small" class="ml8">{{ t("m.48ac479789") }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column v-if="props.platform" prop="ownerName" label="Owner" width="120" />
      <el-table-column prop="role" :label="t('m.63fdbfa7e7')" width="110" />
      <el-table-column prop="memoryAccess" :label="t('m.995950d68d')" width="110" />
      <el-table-column prop="storagePath" :label="t('m.e0e3f0406d')" min-width="200" />
      <el-table-column prop="status" :label="t('m.3fea7ca76c')" width="100" />
      <el-table-column :label="t('m.2b6bc0f293')" width="220" fixed="right">
        <template #default="{ row }">
          <el-button text type="primary" @click="open(row)">
            {{ props.platform ? t("m.74f2d70910") : t("m.f26225bde6") }}
          </el-button>
          <el-button v-if="!props.platform" text @click="selectSpace(row)">{{ t("m.6b7f7569ac") }}</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog v-if="!props.platform" v-model="dialogVisible" :title="t('m.06dfc638e7')" width="420px">
      <el-form label-position="top">
        <el-form-item :label="t('m.7b6b5eb657')">
          <el-input v-model="newName" :placeholder="t('m.27d2aee410')" @keyup.enter="submitCreate" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">{{ t("m.625fb26b4b") }}</el-button>
        <el-button type="primary" :loading="creating" @click="submitCreate">{{ t("m.d9ac9228e8") }}</el-button>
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
