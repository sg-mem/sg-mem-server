<script setup lang="ts">
import { t } from '@/i18n'

import { computed, onMounted, ref, watch } from 'vue'

import SpaceContentsPanel from '@/components/SpaceContentsPanel.vue'
import { fetchSpace, listMembers } from '@/api'
import type { MemberRecord } from '@/api/types'
import { useSpaceStore } from '@/stores/space'

const spaceStore = useSpaceStore()
const spaceId = computed(() => spaceStore.currentId)
const spaceName = computed(() => spaceStore.current?.name || spaceId.value)
const canManage = ref(false)
const members = ref<MemberRecord[]>([])
const loading = ref(false)
const error = ref('')

async function load(): Promise<void> {
  const id = spaceId.value
  if (!id) {
    members.value = []
    canManage.value = false
    return
  }
  loading.value = true
  error.value = ''
  try {
    const [detail, memberRows] = await Promise.all([fetchSpace(id), listMembers(id)])
    canManage.value = Boolean(detail.space.canManage)
    members.value = memberRows.members
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
    canManage.value = false
    members.value = []
  } finally {
    loading.value = false
  }
}

onMounted(load)
watch(spaceId, load)
</script>

<template>
  <div class="contents-page">
    <div class="page-head">
      <div>
        <h2>{{ t('m.7e997eab2f') }}</h2>
        <p class="muted">{{ spaceName }}</p>
      </div>
    </div>

    <el-alert v-if="error" type="error" :closable="false" :title="`${t('m.e6d921116c')}${error}`" />
    <el-empty v-if="!spaceId" :description="t('m.17f46d4194')" />
    <div v-loading="loading">
      <SpaceContentsPanel
        v-if="spaceId"
        :space-id="spaceId"
        :can-manage="canManage"
        :members="members"
      />
    </div>
  </div>
</template>

<style scoped>
.contents-page {
  min-height: 100%;
}

.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 14px;
}

.page-head h2 {
  margin: 0 0 4px;
}

.muted {
  color: var(--el-text-color-secondary);
  margin: 0;
}
</style>
