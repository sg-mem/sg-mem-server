<script setup lang="ts">
import { t } from '@/i18n'

import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import { fetchCurrentSpace, fetchSpace } from '@/api'
import type { CurrentSpaceInfo, SpaceDetail } from '@/api/types'
import { useSessionStore } from '@/stores/session'
import { useSpaceStore } from '@/stores/space'

const router = useRouter()
const session = useSessionStore()
const spaceStore = useSpaceStore()

const loading = ref(true)
const error = ref('')
const current = ref<CurrentSpaceInfo | null>(null)
const detail = ref<SpaceDetail | null>(null)

const stats = computed(() => detail.value?.stats)
const canManage = computed(() => Boolean(detail.value?.canManage))
const spaceBase = computed(() => (current.value ? `/spaces/${current.value.spaceId}` : '/spaces'))

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    if (!spaceStore.loaded) await spaceStore.refresh(session.user?.role === 'admin' ? 'all' : 'mine')
    current.value = await fetchCurrentSpace()
    if (current.value?.spaceId) {
      detail.value = (await fetchSpace(current.value.spaceId)).space
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : t("m.866b795eae")
  } finally {
    loading.value = false
  }
}

function goto(path: string): void {
  void router.push(path)
}

onMounted(load)
</script>

<template>
  <div v-loading="loading" class="page">
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />

    <el-card v-if="current" shadow="never" class="block">
      <template #header>
        <div class="card-head">
          <b>{{ t("m.4098eb2206", { p0: current.space.spaceName || current.space.spaceId }) }}</b>
          <el-tag size="small">{{ current.space.role }} · {{ current.space.memoryAccess }}</el-tag>
        </div>
      </template>
      <el-descriptions :column="4" border>
        <el-descriptions-item :label="t('m.8fd578b58a')">{{ stats?.entries ?? 0 }}</el-descriptions-item>
        <el-descriptions-item :label="t('m.ab5dea2979')">{{ stats?.members ?? 0 }}</el-descriptions-item>
        <el-descriptions-item :label="t('m.2a0c4740f1')">{{ stats?.files ?? 0 }}</el-descriptions-item>
        <el-descriptions-item :label="t('m.4499b4634a')">{{ stats?.captures?.lines ?? 0 }}</el-descriptions-item>
      </el-descriptions>
      <div class="quick">
        <el-button type="primary" @click="goto('/search')">{{ t("m.3b3605a626") }}</el-button>
        <el-button @click="goto(`${spaceBase}?tab=members`)">{{ t("m.cfe4e50896") }}</el-button>
        <el-button @click="goto(`${spaceBase}?tab=settings`)">{{ t("m.2c491fe958") }}</el-button>
        <el-button @click="goto(`${spaceBase}?tab=rules`)">{{ t("m.054fb09083") }}</el-button>
        <el-button v-if="canManage" @click="goto(`${spaceBase}?tab=distill`)">{{ t("m.f2b2cd4805") }}</el-button>
      </div>
      <p class="muted mono">{{ current.spaceDir }}</p>
    </el-card>

    <el-card v-if="current" shadow="never" class="block">
      <template #header><b>{{ t("m.6e5fae5e89") }}</b></template>
      <ul class="tips">
        <li>{{ t("m.79cbfb92c2") }} <code>{{ t("m.0e30be2990") }}</code>{{ t("m.8eb0d43f2f") }} <code>public/</code>。</li>
        <li>{{ t("m.a56356daa3") }}</li>
        <li>{{ t("m.1eb7673cba") }}</li>
        <li>{{ t("m.1ad7b34d8a") }}</li>
      </ul>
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
.tips {
  margin: 0;
  padding-left: 20px;
  line-height: 1.9;
}
</style>
