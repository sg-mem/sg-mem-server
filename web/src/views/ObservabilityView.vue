<script setup lang="ts">
import { t } from '@/i18n'

import { computed, onMounted, onUnmounted, ref, watch } from 'vue'

import {
  fetchEmbedCall,
  fetchEmbedCalls,
  fetchLlmCall,
  fetchLlmCalls,
  fetchObservabilitySummary,
  fetchQueues,
} from '@/api'
import type {
  EmbedCallDetail,
  EmbedCallRow,
  LlmCallDetail,
  LlmCallRow,
  ObservabilityQueues,
  ObservabilitySummary,
} from '@/api/types'

type TabName = 'llm' | 'embed' | 'queues'

const loading = ref(false)
const error = ref('')
const activeTab = ref<TabName>('llm')
const summary = ref<ObservabilitySummary | null>(null)
const llmCalls = ref<LlmCallRow[]>([])
const embedCalls = ref<EmbedCallRow[]>([])
const queues = ref<ObservabilityQueues | null>(null)
const statusFilter = ref('')
const scopeFilter = ref('')
const limit = ref(100)
const autoRefresh = ref(true)
let timer: number | null = null

const inflight = computed(() => summary.value?.inflight ?? {})

const embedDetailVisible = ref(false)
const embedDetailLoading = ref(false)
const embedDetailError = ref('')
const embedDetail = ref<EmbedCallDetail | null>(null)

const detailVisible = ref(false)
const detailLoading = ref(false)
const detailError = ref('')
const detail = ref<LlmCallDetail | null>(null)

async function openDetail(row: LlmCallRow): Promise<void> {
  detailVisible.value = true
  detailLoading.value = true
  detailError.value = ''
  detail.value = null
  try {
    detail.value = await fetchLlmCall(row.id)
  } catch (err) {
    detailError.value = err instanceof Error ? err.message : t("m.866b795eae")
  } finally {
    detailLoading.value = false
  }
}

async function openEmbedDetail(row: EmbedCallRow): Promise<void> {
  embedDetailVisible.value = true
  embedDetailLoading.value = true
  embedDetailError.value = ''
  embedDetail.value = null
  try {
    embedDetail.value = await fetchEmbedCall(row.id)
  } catch (err) {
    embedDetailError.value = err instanceof Error ? err.message : t("m.866b795eae")
  } finally {
    embedDetailLoading.value = false
  }
}

function pretty(value: unknown): string {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'string') return value
  try {
    return JSON.stringify(value, null, 2)
  } catch {
    return String(value)
  }
}

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const query = {
      limit: limit.value,
      status: statusFilter.value || undefined,
      scope: scopeFilter.value.trim() || undefined,
    }
    const [summaryData, llm, embed, queueData] = await Promise.all([
      fetchObservabilitySummary(24),
      fetchLlmCalls(query),
      fetchEmbedCalls(query),
      fetchQueues(),
    ])
    summary.value = summaryData
    llmCalls.value = llm
    embedCalls.value = embed
    queues.value = queueData
  } catch (err) {
    error.value = err instanceof Error ? err.message : t("m.866b795eae")
  } finally {
    loading.value = false
  }
}

function schedule(): void {
  if (timer !== null) return
  timer = window.setInterval(() => void load(), 5000)
}

function unschedule(): void {
  if (timer === null) return
  window.clearInterval(timer)
  timer = null
}

watch(autoRefresh, (value) => {
  if (value) schedule()
  else unschedule()
})

onMounted(() => {
  void load()
  if (autoRefresh.value) schedule()
})

onUnmounted(unschedule)

function timeLabel(value?: string | null): string {
  if (!value) return '—'
  return value.replace('T', ' ').slice(0, 19)
}

function tokensLabel(prompt?: number | null, completion?: number | null): string {
  if (prompt === null || prompt === undefined) return '—'
  return `${prompt} → ${completion ?? 0}`
}

function msLabel(value?: number | null): string {
  return value === null || value === undefined ? '—' : `${value} ms`
}

function charsLabel(prompt?: number | null, output?: number | null): string {
  return `${prompt ?? 0} → ${output ?? 0}`
}

function paramsLabel(value?: Record<string, unknown> | null): string {
  return value && Object.keys(value).length ? JSON.stringify(value) : '—'
}

function scopeLabel(value?: string | null): string {
  return value || 'llm'
}

function queueScope(queuesValue: ObservabilityQueues | null): string {
  const inflightValue = queuesValue?.inflight ?? {}
  return t("m.f9dca2e8ac", { p0: inflightValue.llm ?? 0, p1: inflightValue.embed ?? 0 })
}
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>{{ t("m.2fa3f46e6f") }}</h2>
        <p class="muted"> {{ t("m.7eeea3f4d1") }} </p>
      </div>
      <div class="toolbar">
        <el-select v-model="statusFilter" :placeholder="t('m.443483c912')" clearable style="width: 120px" @change="load">
          <el-option :label="t('m.330363dfc5')" value="ok" />
          <el-option :label="t('m.acd5cb847a')" value="error" />
        </el-select>
        <el-input
          v-model="scopeFilter" :placeholder="t('m.15001ecbc5')" clearable
          style="width: 220px" @keyup.enter="load"
        />
        <el-select v-model="limit" style="width: 110px" @change="load">
          <el-option :label="t('m.3962459b6e')" :value="50" />
          <el-option :label="t('m.67e6b7e4c1')" :value="100" />
          <el-option :label="t('m.084afcf2a9')" :value="200" />
          <el-option :label="t('m.2b0e1217b7')" :value="500" />
        </el-select>
        <el-switch v-model="autoRefresh" :active-text="t('m.891db2373b')" />
        <el-button :loading="loading" @click="load">{{ t("m.694fc5efa9") }}</el-button>
      </div>
    </div>

    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />

    <div class="cards">
      <el-card shadow="never">
        <div class="card-label">{{ t("m.44041ba1a1") }}</div>
        <div class="card-value">{{ summary?.llm.total ?? 0 }}</div>
        <div class="muted">{{ t("m.a8d3ef8d0f", { p0: summary?.llm.errors ?? 0, p1: summary?.llm.avgMs ?? 0 }) }}</div>
      </el-card>
      <el-card shadow="never">
        <div class="card-label">{{ t("m.dd7a625c03") }}</div>
        <div class="card-value">{{ summary?.embed.total ?? 0 }}</div>
        <div class="muted">{{ t("m.a8d3ef8d0f", { p0: summary?.embed.errors ?? 0, p1: summary?.embed.avgMs ?? 0 }) }}</div>
      </el-card>
      <el-card shadow="never">
        <div class="card-label">{{ t("m.38aba8d450") }}</div>
        <div class="card-value">{{ (inflight.llm ?? 0) + (inflight.embed ?? 0) }}</div>
        <div class="muted">{{ t("m.f9dca2e8ac", { p0: inflight.llm ?? 0, p1: inflight.embed ?? 0 }) }}</div>
      </el-card>
      <el-card shadow="never">
        <div class="card-label">{{ t("m.48d92f9bd9") }}</div>
        <div class="card-value">
          {{ (queues?.spaces ?? []).reduce((sum, item) => sum + item.pendingDrafts, 0) }}
        </div>
        <div class="muted">{{ t("m.6a5be6cd30", { p0: queues?.spaces.length ?? 0 }) }}</div>
      </el-card>
    </div>

    <el-tabs v-model="activeTab">
      <el-tab-pane :label="t('m.204b3c4cc2')" name="llm">
        <el-table
          v-loading="loading"
          :data="llmCalls"
          class="table"
          :empty-text="t('m.684d589e74')"
          row-class-name="clickable-row"
          @row-click="openDetail"
        >
          <el-table-column :label="t('m.19fcb9eb25')" width="170">
            <template #default="{ row }">{{ timeLabel(row.ts) }}</template>
          </el-table-column>
          <el-table-column :label="t('m.4705b88497')" width="100">
            <template #default="{ row }">{{ scopeLabel(row.scope) }}</template>
          </el-table-column>
          <el-table-column prop="spaceId" :label="t('m.1a1d03f3dc')" min-width="140" show-overflow-tooltip />
          <el-table-column prop="model" :label="t('m.8000f187a5')" min-width="150" show-overflow-tooltip />
          <el-table-column :label="t('m.3fea7ca76c')" width="90">
            <template #default="{ row }">
              <el-tag :type="row.status === 'ok' ? 'success' : 'danger'" size="small">
                {{ row.status === 'ok' ? t("m.330363dfc5") : t("m.acd5cb847a") }}
              </el-tag>
              <span v-if="row.httpStatus" class="muted"> {{ row.httpStatus }}</span>
            </template>
          </el-table-column>
          <el-table-column :label="t('m.39f1374d36')" width="100">
            <template #default="{ row }">{{ msLabel(row.durationMs) }}</template>
          </el-table-column>
          <el-table-column :label="t('m.4b4b26eba3')" width="120">
            <template #default="{ row }">{{ charsLabel(row.promptChars, row.outputChars) }}</template>
          </el-table-column>
          <el-table-column :label="t('m.8084dd4b14')" width="120">
            <template #default="{ row }">{{ tokensLabel(row.promptTokens, row.completionTokens) }}</template>
          </el-table-column>
          <el-table-column :label="t('m.527466ff94')" min-width="160">
            <template #default="{ row }">
              <code v-if="row.params" class="detail">{{ paramsLabel(row.params) }}</code>
              <span v-else class="muted">-</span>
            </template>
          </el-table-column>
          <el-table-column :label="t('m.2d711b09bd')" width="90" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click.stop="openDetail(row)"> {{ t("m.607e7a4f37") }} </el-button>
            </template>
          </el-table-column>
          <el-table-column :label="t('m.7030ff6470')" min-width="220" show-overflow-tooltip>
            <template #default="{ row }">
              <span v-if="row.error" class="error-text">{{ row.error }}</span>
              <span v-else class="muted">-</span>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane :label="t('m.9986ea73d1')" name="embed">
        <el-alert
          type="info"
          :closable="false"
          :title="t('m.34fdfcd510')"
          style="margin-bottom: 10px"
        />
        <el-table
          v-loading="loading"
          :data="embedCalls"
          class="table"
          :empty-text="t('m.b7e14c8fec')"
          row-class-name="clickable-row"
          @row-click="openEmbedDetail"
        >
          <el-table-column :label="t('m.19fcb9eb25')" width="170">
            <template #default="{ row }">{{ timeLabel(row.ts) }}</template>
          </el-table-column>
          <el-table-column :label="t('m.26ca20b161')" width="90">
            <template #default="{ row }">
              <el-tag size="small" effect="plain">{{ row.kind === 'remote' ? t("m.a7d3091f92") : t("m.8e7eca1f70") }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="t('m.4705b88497')" width="100">
            <template #default="{ row }">{{ scopeLabel(row.scope) }}</template>
          </el-table-column>
          <el-table-column prop="spaceId" :label="t('m.1a1d03f3dc')" min-width="140" show-overflow-tooltip />
          <el-table-column prop="model" :label="t('m.8000f187a5')" min-width="170" show-overflow-tooltip />
          <el-table-column :label="t('m.3fea7ca76c')" width="90">
            <template #default="{ row }">
              <el-tag :type="row.status === 'ok' ? 'success' : 'danger'" size="small">
                {{ row.status === 'ok' ? t("m.330363dfc5") : t("m.acd5cb847a") }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="t('m.39f1374d36')" width="100">
            <template #default="{ row }">{{ msLabel(row.durationMs) }}</template>
          </el-table-column>
          <el-table-column prop="inputs" :label="t('m.a6f7f1353e')" width="80" />
          <el-table-column prop="chars" :label="t('m.9c07532d0c')" width="90" />
          <el-table-column prop="dims" :label="t('m.f29c543fff')" width="80" />
          <el-table-column :label="t('m.7030ff6470')" min-width="240" show-overflow-tooltip>
            <template #default="{ row }">
              <span v-if="row.error" class="error-text">{{ row.error }}</span>
              <span v-else class="muted">-</span>
            </template>
          </el-table-column>
          <el-table-column :label="t('m.2d711b09bd')" width="90" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click.stop="openEmbedDetail(row)"> {{ t("m.607e7a4f37") }} </el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane :label="t('m.ec3832e9af')" name="queues">
        <div class="queue-cards">
          <el-card shadow="never">
            <template #header><b>{{ t("m.8901809fb4") }}</b></template>
            <p class="muted" style="margin: 0 0 8px"> {{ t("m.3dcc33a82b", { p0: queues?.scheduler.enabled ? t("m.d679aea3aa") : t("m.92d58a724c"), p1: queues?.scheduler.intervalSeconds ?? 0 }) }} </p>
            <p class="muted" style="margin: 0">{{ t("m.a8ec744ed1", { p0: timeLabel(queues?.scheduler.lastTick) }) }}</p>
            <p v-if="queues?.scheduler.lastError" class="error-text" style="margin: 6px 0 0"> {{ t("m.15633fe85b", { p0: queues.scheduler.lastError }) }} </p>
          </el-card>
          <el-card shadow="never">
            <template #header><b>{{ t("m.032c369aa4") }}</b></template>
            <p class="muted" style="margin: 0 0 8px">{{ t("m.9215e5aa58", { p0: queueScope(queues) }) }}</p>
            <div v-if="!queues?.downloads.length" class="muted">{{ t("m.e0177f660a") }}</div>
            <div v-for="item in queues?.downloads ?? []" :key="item.modelId" class="download-row">
              <span>{{ item.modelId }}</span>
              <el-tag size="small" :type="item.state === 'error' ? 'danger' : 'warning'" effect="plain">
                {{ item.state }}
              </el-tag>
              <span class="muted">{{ item.done }} / {{ item.total || '?' }}</span>
              <span v-if="item.message" class="error-text">{{ item.message }}</span>
            </div>
          </el-card>
        </div>

        <el-table v-loading="loading" :data="queues?.spaces ?? []" class="table" :empty-text="t('m.b1df3ced6a')">
          <el-table-column prop="name" :label="t('m.1a1d03f3dc')" min-width="160" show-overflow-tooltip />
          <el-table-column prop="spaceId" :label="t('m.027d5268e6')" min-width="150" show-overflow-tooltip />
          <el-table-column :label="t('m.60920de92d')" width="130">
            <template #default="{ row }">
              <el-tag v-if="row.distillEnabled" size="small" type="success">{{ row.schedule }}</el-tag>
              <span v-else class="muted">{{ t("m.ea4a363d8f") }}</span>
            </template>
          </el-table-column>
          <el-table-column :label="t('m.7787a7f9d6')" width="170">
            <template #default="{ row }">{{ row.lastRun || '—' }}</template>
          </el-table-column>
          <el-table-column :label="t('m.40bd429d5d')" width="170">
            <template #default="{ row }">{{ timeLabel(row.nextRun) }}</template>
          </el-table-column>
          <el-table-column :label="t('m.b0bf01a4a8')" width="100">
            <template #default="{ row }">
              <el-tag v-if="row.pendingDrafts" size="small" type="warning">{{ row.pendingDrafts }}</el-tag>
              <span v-else class="muted">0</span>
            </template>
          </el-table-column>
          <el-table-column :label="t('m.661b03a977')" width="170">
            <template #default="{ row }">{{ timeLabel(row.oldestDraftAt) }}</template>
          </el-table-column>
          <el-table-column :label="t('m.62c472e75f')" width="110">
            <template #default="{ row }">
              {{ row.autoPublishHours ? t("m.6990e08083", { p0: row.autoPublishHours }) : t("m.b15d91274e") }}
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <el-drawer
      v-model="embedDetailVisible"
      :title="t('m.b006944f61')"
      size="min(760px, 94vw)"
      append-to-body
    >
      <div v-if="embedDetailLoading" class="muted">{{ t("m.fb4ca1cf1b") }}</div>
      <el-alert v-else-if="embedDetailError" type="error" :closable="false" :title="embedDetailError" />
      <template v-else-if="embedDetail">
        <div class="detail-meta muted"> {{ t("m.348185488f", { p0: timeLabel(embedDetail.call.ts), p1: embedDetail.call.kind, p2: embedDetail.call.model, p3: embedDetail.call.spaceId || '—', p4: embedDetail.call.inputs ?? 0, p5: embedDetail.call.chars ?? 0, p6: embedDetail.call.dims ?? '—', p7: msLabel(embedDetail.call.durationMs) }) }} </div>
        <el-alert
          v-if="embedDetail.call.request == null && embedDetail.call.response == null"
          type="info"
          :closable="false"
          :title="t('m.043af9ceef')"
        />
        <h3 class="payload-title">{{ t("m.75b160818f") }}</h3>
        <pre class="block payload">{{ pretty(embedDetail.call.request) }}</pre>
        <h3 class="payload-title">{{ t("m.5f411223ca") }}</h3>
        <pre class="block payload">{{ pretty(embedDetail.call.response) }}</pre>
      </template>
    </el-drawer>

    <el-drawer
      v-model="detailVisible"
      :title="t('m.a78055b12e')"
      size="min(760px, 94vw)"
      append-to-body
    >
      <div v-if="detailLoading" class="muted">{{ t("m.fb4ca1cf1b") }}</div>
      <el-alert v-else-if="detailError" type="error" :closable="false" :title="detailError" />
      <template v-else-if="detail">
        <div class="detail-meta muted">
          {{ timeLabel(detail.call.ts) }} · {{ detail.call.scope }} ·
          {{ detail.call.model }} · {{ detail.call.spaceId || '—' }} ·
          tokens {{ tokensLabel(detail.call.promptTokens, detail.call.completionTokens) }}
        </div>
        <el-alert
          v-if="detail.call.request == null && detail.call.response == null"
          type="info"
          :closable="false"
          :title="t('m.d31f7285f4')"
        />
        <h3 class="payload-title">{{ t("m.75b160818f") }}</h3>
        <pre class="block payload">{{ pretty(detail.call.request) }}</pre>
        <h3 class="payload-title">{{ t("m.5f411223ca") }}</h3>
        <pre class="block payload">{{ pretty(detail.call.response) }}</pre>
      </template>
      <div v-else class="muted">{{ t("m.946f659538") }}</div>
    </el-drawer>
  </div>
</template>

<style scoped>
:deep(.clickable-row) {
  cursor: pointer;
}

.detail-meta {
  margin-bottom: 12px;
  font-size: 12px;
}

.payload-title {
  margin: 14px 0 6px;
  font-size: 14px;
}

.payload {
  max-height: 340px;
  font-size: 12px;
  white-space: pre-wrap;
}
.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 12px;
  margin: 16px 0;
}

.card-label {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.card-value {
  font-size: 26px;
  font-weight: 600;
  line-height: 1.3;
}

.queue-cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
  gap: 12px;
  margin-bottom: 16px;
}

.download-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 4px 0;
}

.table {
  margin-top: 8px;
}

.detail {
  font-size: 12px;
  word-break: break-all;
}

.error-text {
  color: var(--el-color-danger);
  font-size: 12px;
}
</style>
