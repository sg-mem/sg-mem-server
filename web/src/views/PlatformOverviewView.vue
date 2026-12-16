<script setup lang="ts">
import { t } from '@/i18n'

import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import { fetchAudit, fetchHealth } from '@/api'
import type { AuditEvent, HealthInfo } from '@/api/types'

const router = useRouter()
const loading = ref(true)
const error = ref('')
const health = ref<HealthInfo | null>(null)
const events = ref<AuditEvent[]>([])

const cards = computed(() => [
  { key: 'users', label: t("m.1fd02a90c3"), path: '/platform/users' },
  { key: 'spaces', label: t("m.1a1d03f3dc"), path: '/platform/spaces' },
  { key: 'keys', label: t("m.2f4d60d114"), path: '/platform/spaces' },
  { key: 'trashedSpaces', label: t("m.7f5fb232b5"), path: '/platform/trash' },
])

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const [h, a] = await Promise.all([fetchHealth(), fetchAudit(10)])
    health.value = h
    events.value = a.events
  } catch (err) {
    error.value = err instanceof Error ? err.message : t("m.866b795eae")
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div v-loading="loading" class="page">
    <h2>{{ t("m.36b8f9e771") }}</h2>
    <p class="muted">{{ t("m.30754eb429") }}</p>
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />

    <div class="cards">
      <el-card v-for="card in cards" :key="card.key" shadow="never" class="card" @click="router.push(card.path)">
        <div class="card-label">{{ card.label }}</div>
        <div class="card-value">{{ health?.counts?.[card.key] ?? 0 }}</div>
      </el-card>
    </div>

    <el-card shadow="never" class="block">
      <template #header><b>{{ t("m.a226e84228") }}</b></template>
      <el-descriptions :column="2" border>
        <el-descriptions-item :label="t('m.fe2df04a16')">{{ health?.version }}</el-descriptions-item>
        <el-descriptions-item :label="t('m.0d50838436')">{{ health?.dataDir }}</el-descriptions-item>
        <el-descriptions-item :label="t('m.15c64aa0b4')">{{ health?.configPath || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t('m.fb844b8b5a')">
          <el-tag :type="health?.ok ? 'success' : 'danger'">{{ health?.ok ? t("m.fd6e80f1e0") : t("m.c195df6308") }}</el-tag>
        </el-descriptions-item>
      </el-descriptions>
      <div class="quick">
        <el-button type="primary" @click="router.push('/platform/settings')">{{ t("m.1409769510") }}</el-button>
        <el-button @click="router.push('/platform/audit')">{{ t("m.a722bf4356") }}</el-button>
      </div>
    </el-card>

    <el-card shadow="never" class="block">
      <template #header><b>{{ t("m.dc48c860a9") }}</b></template>
      <el-table :data="events" size="small">
        <el-table-column prop="ts" :label="t('m.19fcb9eb25')" width="190" />
        <el-table-column prop="action" :label="t('m.c500cfabde')" width="180" />
        <el-table-column prop="actorUserId" :label="t('m.6b0bc6432d')" min-width="140" />
        <el-table-column prop="spaceId" :label="t('m.1a1d03f3dc')" min-width="150" />
        <el-table-column prop="target" :label="t('m.73e82552c8')" min-width="180" />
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
