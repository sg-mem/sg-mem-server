<script setup lang="ts">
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
    detailError.value = err instanceof Error ? err.message : '加载失败'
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
    embedDetailError.value = err instanceof Error ? err.message : '加载失败'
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
    error.value = err instanceof Error ? err.message : '加载失败'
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
  return `LLM ${inflightValue.llm ?? 0} · 嵌入 ${inflightValue.embed ?? 0}`
}
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>运行观测</h2>
        <p class="muted">
          LLM 与嵌入处理都会保留本次请求/返回内容（超长截断，不含密钥），可点行或「查看」展开；
          另有调度、草稿审批队列与在途调用。
        </p>
      </div>
      <div class="toolbar">
        <el-select v-model="statusFilter" placeholder="全部状态" clearable style="width: 120px" @change="load">
          <el-option label="成功" value="ok" />
          <el-option label="失败" value="error" />
        </el-select>
        <el-input
          v-model="scopeFilter" placeholder="按作用域过滤（distill/agent/…）" clearable
          style="width: 220px" @keyup.enter="load"
        />
        <el-select v-model="limit" style="width: 110px" @change="load">
          <el-option label="最近 50" :value="50" />
          <el-option label="最近 100" :value="100" />
          <el-option label="最近 200" :value="200" />
          <el-option label="最近 500" :value="500" />
        </el-select>
        <el-switch v-model="autoRefresh" active-text="自动刷新" />
        <el-button :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />

    <div class="cards">
      <el-card shadow="never">
        <div class="card-label">24h LLM 调用</div>
        <div class="card-value">{{ summary?.llm.total ?? 0 }}</div>
        <div class="muted">失败 {{ summary?.llm.errors ?? 0 }} · 平均 {{ summary?.llm.avgMs ?? 0 }} ms</div>
      </el-card>
      <el-card shadow="never">
        <div class="card-label">24h 嵌入处理</div>
        <div class="card-value">{{ summary?.embed.total ?? 0 }}</div>
        <div class="muted">失败 {{ summary?.embed.errors ?? 0 }} · 平均 {{ summary?.embed.avgMs ?? 0 }} ms</div>
      </el-card>
      <el-card shadow="never">
        <div class="card-label">在途调用</div>
        <div class="card-value">{{ (inflight.llm ?? 0) + (inflight.embed ?? 0) }}</div>
        <div class="muted">LLM {{ inflight.llm ?? 0 }} · 嵌入 {{ inflight.embed ?? 0 }}</div>
      </el-card>
      <el-card shadow="never">
        <div class="card-label">待审批草稿</div>
        <div class="card-value">
          {{ (queues?.spaces ?? []).reduce((sum, item) => sum + item.pendingDrafts, 0) }}
        </div>
        <div class="muted">跨 {{ queues?.spaces.length ?? 0 }} 个空间</div>
      </el-card>
    </div>

    <el-tabs v-model="activeTab">
      <el-tab-pane label="LLM 请求" name="llm">
        <el-table
          v-loading="loading"
          :data="llmCalls"
          class="table"
          empty-text="还没有 LLM 调用记录"
          row-class-name="clickable-row"
          @row-click="openDetail"
        >
          <el-table-column label="时间" width="170">
            <template #default="{ row }">{{ timeLabel(row.ts) }}</template>
          </el-table-column>
          <el-table-column label="作用域" width="100">
            <template #default="{ row }">{{ scopeLabel(row.scope) }}</template>
          </el-table-column>
          <el-table-column prop="spaceId" label="空间" min-width="140" show-overflow-tooltip />
          <el-table-column prop="model" label="模型" min-width="150" show-overflow-tooltip />
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag :type="row.status === 'ok' ? 'success' : 'danger'" size="small">
                {{ row.status === 'ok' ? '成功' : '失败' }}
              </el-tag>
              <span v-if="row.httpStatus" class="muted"> {{ row.httpStatus }}</span>
            </template>
          </el-table-column>
          <el-table-column label="耗时" width="100">
            <template #default="{ row }">{{ msLabel(row.durationMs) }}</template>
          </el-table-column>
          <el-table-column label="字符 入→出" width="120">
            <template #default="{ row }">{{ charsLabel(row.promptChars, row.outputChars) }}</template>
          </el-table-column>
          <el-table-column label="tokens 入→出" width="120">
            <template #default="{ row }">{{ tokensLabel(row.promptTokens, row.completionTokens) }}</template>
          </el-table-column>
          <el-table-column label="请求参数" min-width="160">
            <template #default="{ row }">
              <code v-if="row.params" class="detail">{{ paramsLabel(row.params) }}</code>
              <span v-else class="muted">-</span>
            </template>
          </el-table-column>
          <el-table-column label="内容" width="90" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click.stop="openDetail(row)">
                查看
              </el-button>
            </template>
          </el-table-column>
          <el-table-column label="错误" min-width="220" show-overflow-tooltip>
            <template #default="{ row }">
              <span v-if="row.error" class="error-text">{{ row.error }}</span>
              <span v-else class="muted">-</span>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane label="嵌入处理" name="embed">
        <el-alert
          type="info"
          :closable="false"
          title="嵌入处理记录本次输入文本与维度（超长会截断），可点「查看」展开；不会记录密钥。"
          style="margin-bottom: 10px"
        />
        <el-table
          v-loading="loading"
          :data="embedCalls"
          class="table"
          empty-text="还没有嵌入处理记录"
          row-class-name="clickable-row"
          @row-click="openEmbedDetail"
        >
          <el-table-column label="时间" width="170">
            <template #default="{ row }">{{ timeLabel(row.ts) }}</template>
          </el-table-column>
          <el-table-column label="来源" width="90">
            <template #default="{ row }">
              <el-tag size="small" effect="plain">{{ row.kind === 'remote' ? '远程' : '本地' }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="作用域" width="100">
            <template #default="{ row }">{{ scopeLabel(row.scope) }}</template>
          </el-table-column>
          <el-table-column prop="spaceId" label="空间" min-width="140" show-overflow-tooltip />
          <el-table-column prop="model" label="模型" min-width="170" show-overflow-tooltip />
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag :type="row.status === 'ok' ? 'success' : 'danger'" size="small">
                {{ row.status === 'ok' ? '成功' : '失败' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="耗时" width="100">
            <template #default="{ row }">{{ msLabel(row.durationMs) }}</template>
          </el-table-column>
          <el-table-column prop="inputs" label="条数" width="80" />
          <el-table-column prop="chars" label="字符" width="90" />
          <el-table-column prop="dims" label="维度" width="80" />
          <el-table-column label="错误" min-width="240" show-overflow-tooltip>
            <template #default="{ row }">
              <span v-if="row.error" class="error-text">{{ row.error }}</span>
              <span v-else class="muted">-</span>
            </template>
          </el-table-column>
          <el-table-column label="内容" width="90" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click.stop="openEmbedDetail(row)">
                查看
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane label="队列与任务" name="queues">
        <div class="queue-cards">
          <el-card shadow="never">
            <template #header><b>后台调度器</b></template>
            <p class="muted" style="margin: 0 0 8px">
              {{ queues?.scheduler.enabled ? '运行中' : '未启用（SG_MEM_SCHEDULER 关闭或无任务）' }}
              · 间隔 {{ queues?.scheduler.intervalSeconds ?? 0 }} 秒
            </p>
            <p class="muted" style="margin: 0">上次 tick：{{ timeLabel(queues?.scheduler.lastTick) }}</p>
            <p v-if="queues?.scheduler.lastError" class="error-text" style="margin: 6px 0 0">
              上次错误：{{ queues.scheduler.lastError }}
            </p>
          </el-card>
          <el-card shadow="never">
            <template #header><b>在途与下载</b></template>
            <p class="muted" style="margin: 0 0 8px">在途：{{ queueScope(queues) }}</p>
            <div v-if="!queues?.downloads.length" class="muted">没有进行中的模型下载</div>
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

        <el-table v-loading="loading" :data="queues?.spaces ?? []" class="table" empty-text="还没有空间">
          <el-table-column prop="name" label="空间" min-width="160" show-overflow-tooltip />
          <el-table-column prop="spaceId" label="空间 ID" min-width="150" show-overflow-tooltip />
          <el-table-column label="定时蒸馏" width="130">
            <template #default="{ row }">
              <el-tag v-if="row.distillEnabled" size="small" type="success">{{ row.schedule }}</el-tag>
              <span v-else class="muted">未开启</span>
            </template>
          </el-table-column>
          <el-table-column label="上次运行" width="170">
            <template #default="{ row }">{{ row.lastRun || '—' }}</template>
          </el-table-column>
          <el-table-column label="下次运行" width="170">
            <template #default="{ row }">{{ timeLabel(row.nextRun) }}</template>
          </el-table-column>
          <el-table-column label="待审批" width="100">
            <template #default="{ row }">
              <el-tag v-if="row.pendingDrafts" size="small" type="warning">{{ row.pendingDrafts }}</el-tag>
              <span v-else class="muted">0</span>
            </template>
          </el-table-column>
          <el-table-column label="最早草稿" width="170">
            <template #default="{ row }">{{ timeLabel(row.oldestDraftAt) }}</template>
          </el-table-column>
          <el-table-column label="自动发布" width="110">
            <template #default="{ row }">
              {{ row.autoPublishHours ? `${row.autoPublishHours} 小时` : '关闭' }}
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <el-drawer
      v-model="embedDetailVisible"
      title="嵌入处理详情"
      size="min(760px, 94vw)"
      append-to-body
    >
      <div v-if="embedDetailLoading" class="muted">加载中…</div>
      <el-alert v-else-if="embedDetailError" type="error" :closable="false" :title="embedDetailError" />
      <template v-else-if="embedDetail">
        <div class="detail-meta muted">
          {{ timeLabel(embedDetail.call.ts) }} · {{ embedDetail.call.kind }} ·
          {{ embedDetail.call.model }} · {{ embedDetail.call.spaceId || '—' }} ·
          {{ embedDetail.call.inputs ?? 0 }} 条 / {{ embedDetail.call.chars ?? 0 }} 字符 ·
          维度 {{ embedDetail.call.dims ?? '—' }} · {{ msLabel(embedDetail.call.durationMs) }}
        </div>
        <el-alert
          v-if="embedDetail.call.request == null && embedDetail.call.response == null"
          type="info"
          :closable="false"
          title="这条记录产生于嵌入内容记录上线之前，没有保存输入文本。"
        />
        <h3 class="payload-title">请求</h3>
        <pre class="block payload">{{ pretty(embedDetail.call.request) }}</pre>
        <h3 class="payload-title">返回</h3>
        <pre class="block payload">{{ pretty(embedDetail.call.response) }}</pre>
      </template>
    </el-drawer>

    <el-drawer
      v-model="detailVisible"
      title="LLM 请求详情"
      size="min(760px, 94vw)"
      append-to-body
    >
      <div v-if="detailLoading" class="muted">加载中…</div>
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
          title="这条记录没有保存请求/返回内容：产生于请求内容记录上线之前，或写入日志失败。"
        />
        <h3 class="payload-title">请求</h3>
        <pre class="block payload">{{ pretty(detail.call.request) }}</pre>
        <h3 class="payload-title">返回</h3>
        <pre class="block payload">{{ pretty(detail.call.response) }}</pre>
      </template>
      <div v-else class="muted">这条记录没有保存请求/返回内容（旧记录或写入失败）。</div>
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
