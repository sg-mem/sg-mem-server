<script setup lang="ts">
import { t } from '@/i18n'

import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'

import {
  downloadEmbeddingModel,
  fetchConfigStatus,
  fetchEmbeddingStatus,
  fetchHealth,
  probeConfig,
  removeEmbeddingModel,
  requestRestart,
  saveConfig,
} from '@/api'
import { probeHealth } from '@/api/client'
import type {
  ConfigStatus,
  EmbeddingStatus,
  HealthInfo,
  ModelProvider,
  ProbeResult,
  ProviderDefaults,
  ProviderSet,
} from '@/api/types'
import RestartOverlay from '@/components/RestartOverlay.vue'

type TabName = 'storage' | 'retrieval' | 'llm' | 'capture' | 'admin' | 'service'
type ProviderKind = 'embedding' | 'llm'

const TABS = computed<Array<{ name: TabName; label: string }>>(() => [
  { name: 'storage', label: t("m.a39cf1ca12") },
  { name: 'retrieval', label: t("m.ef5aae49b2") },
  { name: 'llm', label: t("m.6737638850") },
  { name: 'capture', label: t("m.e8bc2616b4") },
  { name: 'admin', label: t("m.b1dae9bc5c") },
  { name: 'service', label: t("m.47d68cd0f4") },
])

const route = useRoute()
const router = useRouter()

const loading = ref(true)
const saving = ref(false)
const error = ref('')
const status = ref<ConfigStatus | null>(null)
const health = ref<HealthInfo | null>(null)
const embedding = ref<EmbeddingStatus | null>(null)
const probeResult = ref<ProbeResult | null>(null)
const llmDialog = ref(false)
const llmEditingIndex = ref(-1)
const llmDraft = reactive<ModelProvider>({
  id: '',
  name: '',
  enabled: false,
  baseURL: '',
  model: '',
  apiKey: '',
  apiKeyEnv: '',
  maxTokens: 2048,
  params: {},
})
const llmParamsText = ref('')
const embDialog = ref(false)
const embEditingIndex = ref(-1)
const embDraft = reactive<ModelProvider>({
  id: '',
  name: '',
  enabled: false,
  type: 'local',
  model: '',
  baseURL: '',
  apiKey: '',
  apiKeyEnv: '',
  hasApiKey: false,
})
const probeTarget = ref('')
const probing = ref(false)
const restarting = ref(false)
let pollTimer: number | null = null

const form = reactive({
  dataDir: '',
  providers: { embedding: [], llm: [] } as ProviderSet,
  providerDefaults: { embedding: '', llm: '', agent: '' } as ProviderDefaults,
  agentEnabled: false,
  captureEnabled: true,
  autoDistill: false,
  adminName: '',
  adminPassword: '',
})

const tabNames = TABS.value.map((tab) => tab.name)

function resolveTab(value: unknown): TabName {
  const name = typeof value === 'string' ? value : ''
  return tabNames.includes(name as TabName) ? (name as TabName) : 'storage'
}

const activeTab = ref<TabName>(resolveTab(route.query.tab))

watch(activeTab, (name) => {
  if (route.query.tab === name) return
  void router.replace({ query: { ...route.query, tab: name } })
})

watch(
  () => route.query.tab,
  (value) => {
    const next = resolveTab(value)
    if (next !== activeTab.value) activeTab.value = next
  },
)

const models = computed(() => embedding.value?.models ?? [])
const installedModels = computed(() => models.value.filter((model) => model.installed))
const downloading = computed(() =>
  models.value.some((model) => model.download?.state === 'downloading'),
)

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value ?? null)) as T
}

function providerById(kind: ProviderKind, id: string): ModelProvider | undefined {
  return form.providers[kind].find((item) => item.id === id)
}

function bytesLabel(bytes: number): string {
  if (bytes >= 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024 / 1024).toFixed(1)} GB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

function progressOf(modelId: string, done: number, total: number): number {
  const model = models.value.find((item) => item.id === modelId)
  const denominator = total || model?.bytes || 0
  return denominator ? Math.min(100, Math.round((done / denominator) * 100)) : 0
}

function isDefault(kind: ProviderKind, provider: ModelProvider): boolean {
  return form.providerDefaults[kind] === provider.id
}

function providerLabel(kind: ProviderKind, id: string): string {
  return providerById(kind, id)?.name || id || t("m.f0409ecf2c")
}

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const [data, healthData, embeddingData] = await Promise.all([
      fetchConfigStatus(),
      fetchHealth(),
      fetchEmbeddingStatus(),
    ])
    status.value = data
    health.value = healthData
    embedding.value = embeddingData
    form.dataDir = data.dataDir || ''
    form.providers = clone(data.providers ?? { embedding: [], llm: [] })
    form.providerDefaults = {
      embedding: data.providerDefaults?.embedding || '',
      llm: data.providerDefaults?.llm || '',
      agent: data.providerDefaults?.agent || data.providerDefaults?.llm || '',
    }
    if (!form.providerDefaults.embedding) {
      form.providerDefaults.embedding = form.providers.embedding[0]?.id || ''
    }
    if (!form.providerDefaults.llm) {
      form.providerDefaults.llm = form.providers.llm[0]?.id || ''
      form.providerDefaults.agent = form.providerDefaults.llm
    }
    form.agentEnabled = Boolean(data.agent?.enabled)
    form.captureEnabled = data.capture?.enabled !== false
    form.autoDistill = Boolean(data.capture?.autoDistill)
    if (downloading.value) startPolling()
  } catch (err) {
    error.value = err instanceof Error ? err.message : t("m.49fd59e344")
  } finally {
    loading.value = false
  }
}

async function refreshEmbedding(): Promise<void> {
  try {
    embedding.value = await fetchEmbeddingStatus()
  } catch {
    // 轮询失败不打扰用户，下一轮继续。
  }
}

function startPolling(): void {
  if (pollTimer !== null) return
  pollTimer = window.setInterval(() => {
    void refreshEmbedding().then(() => {
      if (!downloading.value) stopPolling()
    })
  }, 1500)
}

function stopPolling(): void {
  if (pollTimer === null) return
  window.clearInterval(pollTimer)
  pollTimer = null
}

async function startDownload(modelId: string): Promise<void> {
  try {
    await downloadEmbeddingModel(modelId)
    ElMessage.success(t("m.11afbef1f7"))
    await refreshEmbedding()
    startPolling()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.65e200d30c"))
  }
}

async function deleteModel(modelId: string): Promise<void> {
  try {
    await removeEmbeddingModel(modelId)
    ElMessage.success(t("m.024f4ac9d0"))
    await refreshEmbedding()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.acf0664a54"))
  }
}

function openEmbCreate(): void {
  embEditingIndex.value = -1
  Object.assign(embDraft, {
    id: '',
    name: t("m.1307480bd6", { p0: form.providers.embedding.length + 1 }),
    enabled: false,
    type: 'local',
    model: installedModels.value[0]?.id || '',
    baseURL: '',
    apiKey: '',
    apiKeyEnv: '',
    hasApiKey: false,
    modelDir: '',
  })
  embDialog.value = true
}

function openEmbEdit(index: number): void {
  embEditingIndex.value = index
  Object.assign(embDraft, {
    id: '',
    name: '',
    enabled: false,
    type: 'local',
    model: '',
    baseURL: '',
    apiKey: '',
    apiKeyEnv: '',
    hasApiKey: false,
    modelDir: '',
  }, clone(form.providers.embedding[index]))
  embDraft.apiKey = ''
  embDialog.value = true
}

function saveEmbDraft(): void {
  if (!embDraft.name.trim() || !embDraft.model.trim()) {
    ElMessage.warning(t("m.bb7e9a4a88"))
    return
  }
  if (embDraft.type === 'remote' && !String(embDraft.baseURL || '').trim()) {
    ElMessage.warning(t("m.ea0eb32b92"))
    return
  }
  const payload = clone(embDraft)
  if (embEditingIndex.value >= 0) {
    form.providers.embedding[embEditingIndex.value] = payload
  } else {
    form.providers.embedding.push(payload)
  }
  embDialog.value = false
  ElMessage.success(t("m.1b068ac6b3"))
}

function openLlmCreate(): void {
  llmEditingIndex.value = -1
  Object.assign(llmDraft, {
    id: '',
    name: t("m.845fa6fa3e", { p0: form.providers.llm.length + 1 }),
    enabled: false,
    baseURL: '',
    model: '',
    apiKey: '',
    apiKeyEnv: '',
    maxTokens: 2048,
    params: {},
  })
  llmParamsText.value = ''
  llmDialog.value = true
}

function openLlmEdit(index: number): void {
  llmEditingIndex.value = index
  Object.assign(llmDraft, {
    id: '',
    name: '',
    enabled: false,
    baseURL: '',
    model: '',
    apiKey: '',
    apiKeyEnv: '',
    maxTokens: 2048,
    params: {},
  }, clone(form.providers.llm[index]))
  llmDraft.apiKey = ''
  const params = llmDraft.params || {}
  llmParamsText.value = Object.keys(params).length ? JSON.stringify(params, null, 2) : ''
  llmDialog.value = true
}

function saveLlmDraft(): void {
  if (!llmDraft.name.trim() || !llmDraft.model.trim()) {
    ElMessage.warning(t("m.4538e4e930"))
    return
  }
  if (llmDraft.enabled && !String(llmDraft.baseURL || '').trim()) {
    ElMessage.warning(t("m.98562d29f6"))
    return
  }
  const rawParams = llmParamsText.value.trim()
  let params: Record<string, unknown> = {}
  if (rawParams) {
    let parsed: unknown
    try {
      parsed = JSON.parse(rawParams)
    } catch {
      ElMessage.warning(t("m.380a7a9e98"))
      return
    }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      ElMessage.warning(t("m.b6f86ebc6e"))
      return
    }
    const blocked = ['messages', 'stream'].filter((key) => key in (parsed as Record<string, unknown>))
    if (blocked.length) {
      ElMessage.warning(t("m.86e4908dc2", { p0: blocked.join(' / ') }))
      return
    }
    params = parsed as Record<string, unknown>
  }
  const payload = clone(llmDraft)
  payload.params = params
  if (llmEditingIndex.value >= 0) {
    form.providers.llm[llmEditingIndex.value] = payload
  } else {
    form.providers.llm.push(payload)
  }
  llmDialog.value = false
  ElMessage.success(t("m.1b068ac6b3"))
}

function removeProvider(kind: ProviderKind, index: number): void {
  const removed = form.providers[kind][index]
  form.providers[kind].splice(index, 1)
  if (removed && form.providerDefaults[kind] === removed.id) {
    form.providerDefaults[kind] = form.providers[kind][0]?.id || ''
  }
}

function setDefault(kind: ProviderKind, provider: ModelProvider): void {
  form.providerDefaults[kind] = provider.id
  if (kind === 'llm' && !form.providerDefaults.agent) form.providerDefaults.agent = provider.id
}

async function probeProvider(kind: ProviderKind, provider: ModelProvider): Promise<void> {
  probing.value = true
  probeResult.value = null
  probeTarget.value = `${provider.name}（${provider.id || t("m.50b1419905")}）`
  try {
    const payload = { provider: clone(provider) }
    probeResult.value = await probeConfig(kind, payload)
  } catch (err) {
    probeResult.value = { ok: false, message: err instanceof Error ? err.message : t("m.6bc0fbb8e4") }
  } finally {
    probing.value = false
  }
}

async function waitForRestart(timeoutMs = 30_000): Promise<boolean> {
  const started = Date.now()
  while (Date.now() - started < timeoutMs) {
    if (await probeHealth()) return true
    await new Promise((resolve) => setTimeout(resolve, 700))
  }
  return false
}

function validateProviders(): string {
  for (const provider of form.providers.embedding) {
    if (!provider.name.trim() || !provider.model.trim()) return t("m.bb7e9a4a88")
    if (provider.type === 'remote' && !String(provider.baseURL || '').trim()) {
      return t("m.d493a1b0d6", { p0: provider.name })
    }
  }
  for (const provider of form.providers.llm) {
    if (!provider.name.trim() || !provider.model.trim()) return t("m.ff69555b2b")
    if (provider.enabled && !String(provider.baseURL || '').trim()) {
      return t("m.8a05eb2c16", { p0: provider.name })
    }
  }
  if (form.providerDefaults.embedding &&
      !form.providers.embedding.some((item) => item.id === form.providerDefaults.embedding)) {
    return t("m.d4645f77f5")
  }
  if (form.providerDefaults.llm &&
      !form.providers.llm.some((item) => item.id === form.providerDefaults.llm)) {
    return t("m.d94b6e4aa6")
  }
  return ''
}

async function save(): Promise<void> {
  if (!form.dataDir.trim()) {
    activeTab.value = 'storage'
    ElMessage.warning(t("m.7919cac76c"))
    return
  }
  const invalid = validateProviders()
  if (invalid) {
    activeTab.value = 'retrieval'
    ElMessage.warning(invalid)
    return
  }
  if (form.adminPassword && form.adminPassword.length < 6) {
    activeTab.value = 'admin'
    ElMessage.warning(t("m.0d4c2ea44b"))
    return
  }
  saving.value = true
  error.value = ''
  try {
    const body: Record<string, unknown> = {
      dataDir: form.dataDir.trim(),
      providers: form.providers,
      providerDefaults: form.providerDefaults,
      agent: { enabled: form.agentEnabled },
      capture: { enabled: form.captureEnabled, autoDistill: form.autoDistill },
    }
    if (form.adminName.trim()) body.adminName = form.adminName.trim()
    if (form.adminPassword) body.adminPassword = form.adminPassword

    const result = await saveConfig(body)
    if (!result.ok) {
      error.value = result.message || t("m.6de920b4e4")
      return
    }
    if (result.restartRequired) {
      ElMessage.success(t("m.fbfd3396e0"))
      restarting.value = true
      try {
        await requestRestart()
      } catch {
        // 重启瞬间连接被断开是正常现象，继续轮询健康检查。
      }
      const recovered = await waitForRestart()
      if (recovered) {
        window.setTimeout(() => window.location.reload(), 600)
      } else {
        restarting.value = false
        error.value = t("m.5d95207f82")
      }
      return
    }
    ElMessage.success(t("m.320283c5af"))
    await load()
  } catch (err) {
    error.value = err instanceof Error ? err.message : t("m.6de920b4e4")
  } finally {
    saving.value = false
  }
}

/** 服务页的独立重启：不写配置，只让进程重启。 */
async function restartService(): Promise<void> {
  restarting.value = true
  try {
    await requestRestart()
  } catch {
    // 同上：重启瞬间断开属正常。
  }
  const recovered = await waitForRestart()
  if (recovered) {
    window.setTimeout(() => window.location.reload(), 600)
  } else {
    restarting.value = false
    error.value = t("m.5d95207f82")
  }
}

onMounted(load)

onUnmounted(() => {
  stopPolling()
})
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h1>{{ t("m.1409769510") }}</h1>
        <p class="sub">{{ t("m.e56b62f3c3") }}</p>
      </div>
      <div class="toolbar">
        <el-button :loading="loading" @click="load">{{ t("m.64ca9bab92") }}</el-button>
        <el-button type="primary" :loading="saving" @click="save">{{ t("m.ed752639f1") }}</el-button>
      </div>
    </div>

    <el-alert v-if="error" type="error" :closable="false" :title="error" />

    <el-skeleton v-if="loading && !status" :rows="8" animated />

    <el-card v-if="status" shadow="never">
      <el-tabs v-model="activeTab" class="settings-tabs">
        <el-tab-pane :label="t('m.a39cf1ca12')" name="storage">
          <el-form label-position="top">
            <el-form-item :label="t('m.f105c3d82a')">
              <el-input v-model="form.dataDir" placeholder="/home/dongasai/sg-mem" />
            </el-form-item>
            <p class="muted" style="margin: 0">
              {{ t("m.358662f2d8", { p0: status.dataDir }) }}<template v-if="status.usersExist"> {{ t("m.1952f9f6c8", { p0: status.usersExist }) }} </template>
            </p>
          </el-form>
        </el-tab-pane>

        <el-tab-pane :label="t('m.ef5aae49b2')" name="retrieval">
          <div class="retrieval-head">
            <div>
              <b>{{ t("m.d93e993cba") }}</b>
              <p class="muted" style="margin: 2px 0 0"> {{ t("m.26ada89ff5", { p0: providerLabel('embedding', form.providerDefaults.embedding), p1: embedding?.ready ? t("m.a14f6f9541", { p0: embedding.model }) : embedding?.reason || t("m.0a4782f3c0") }) }} </p>
            </div>
            <el-button type="primary" plain @click="openEmbCreate">{{ t("m.776aca86f9") }}</el-button>
          </div>

          <p class="muted" style="margin: 0 0 8px"> {{ t("m.951c457688") }}<code>{{ embedding?.modelDir || t("m.b82abe66bb") }}</code>{{ t("m.73555ee397") }} </p>
          <el-table :data="form.providers.embedding" class="provider-table">
            <el-table-column :label="t('m.18c63459a2')" width="80">
              <template #default="{ row }">
                <el-tag v-if="isDefault('embedding', row)" type="warning" size="small">{{ t("m.18c63459a2") }}</el-tag>
                <el-button v-else text size="small" @click="setDefault('embedding', row)">{{ t("m.1af3ec21f4") }}</el-button>
              </template>
            </el-table-column>
            <el-table-column prop="name" :label="t('m.d7ec2d3fea')" min-width="140" show-overflow-tooltip />
            <el-table-column :label="t('m.226b091218')" width="90">
              <template #default="{ row }">
                <el-tag size="small" effect="plain">{{ row.type === 'remote' ? t("m.a7d3091f92") : t("m.8e7eca1f70") }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="model" :label="t('m.8000f187a5')" min-width="170" show-overflow-tooltip />
            <el-table-column :label="t('m.b9014fdaf0')" min-width="210" show-overflow-tooltip>
              <template #default="{ row }">
                <span v-if="row.type === 'remote'">{{ row.baseURL || '—' }}</span>
                <span v-else class="muted">{{ t("m.4c84a69628") }}</span>
              </template>
            </el-table-column>
            <el-table-column label="API Key" width="110">
              <template #default="{ row }">
                <el-tag v-if="row.hasApiKey" size="small" type="success" effect="plain">{{ t("m.da208e9c74") }}</el-tag>
                <span v-else class="muted">{{ t("m.71dc8feb59") }}</span>
              </template>
            </el-table-column>
            <el-table-column :label="t('m.7854b52a88')" width="80">
              <template #default="{ row }">
                <el-tag v-if="row.enabled" size="small" type="success">{{ t("m.7854b52a88") }}</el-tag>
                <span v-else class="muted">{{ t("m.5c56a88945") }}</span>
              </template>
            </el-table-column>
            <el-table-column :label="t('m.2b6bc0f293')" width="200" fixed="right">
              <template #default="{ row, $index }">
                <el-button text type="primary" @click="openEmbEdit($index)">{{ t("m.95b351c862") }}</el-button>
                <el-button text :loading="probing" @click="probeProvider('embedding', row)">{{ t("m.69d6005038") }}</el-button>
                <el-button text type="danger" @click="removeProvider('embedding', $index)">{{ t("m.2f4aaddde3") }}</el-button>
              </template>
            </el-table-column>
          </el-table>

          <el-dialog v-model="embDialog" :title="embEditingIndex >= 0 ? t('m.a058a4121d') : t('m.776aca86f9')" width="560px">
            <el-form label-position="top">
              <el-form-item :label="t('m.d7ec2d3fea')">
                <el-input v-model="embDraft.name" :placeholder="t('m.fd47b166f6')" />
              </el-form-item>
              <el-form-item :label="t('m.226b091218')">
                <el-select v-model="embDraft.type" style="width: 100%">
                  <el-option :label="t('m.8e7eca1f70')" value="local" />
                  <el-option :label="t('m.a7d3091f92')" value="remote" />
                </el-select>
              </el-form-item>
              <el-form-item :label="t('m.8000f187a5')">
                <el-select
                  v-if="embDraft.type === 'local'" v-model="embDraft.model"
                  :placeholder="t('m.0365dcd28b')" style="width: 100%"
                >
                  <el-option v-for="model in installedModels" :key="model.id" :label="model.name" :value="model.id" />
                </el-select>
                <el-input v-else v-model="embDraft.model" :placeholder="t('m.8e8b79b622')" />
              </el-form-item>
              <el-form-item v-if="embDraft.type === 'remote'" :label="t('m.bcfbd51b5d')">
                <el-input v-model="embDraft.baseURL" placeholder="https://api.example.com/v1" />
              </el-form-item>
              <el-form-item :label="t('m.7c7402707f')">
                <el-input
                  v-model="embDraft.apiKey" type="password" show-password
                  :placeholder="embDraft.hasApiKey ? t('m.b51d02dba2') : t('m.c20cba8992')"
                />
              </el-form-item>
              <el-form-item :label="t('m.74337d254a')">
                <el-input v-model="embDraft.apiKeyEnv" :placeholder="t('m.9f28c11096')" />
              </el-form-item>
              <el-checkbox v-model="embDraft.enabled">{{ t("m.dc98050a3c") }}</el-checkbox>
            </el-form>
            <template #footer>
              <el-button @click="embDialog = false">{{ t("m.625fb26b4b") }}</el-button>
              <el-button type="primary" @click="saveEmbDraft">{{ t("m.38cf16f220") }}</el-button>
            </template>
          </el-dialog>

          <p v-if="probeResult" class="muted" style="margin: 10px 0 0">
            {{ probeTarget }}：{{ probeResult.ok ? t("m.f318737bd5", { p0: probeResult.dimensions ?? '', p1: probeResult.ms ?? '' }) : probeResult.message }}
          </p>

          <el-divider>{{ t("m.216411ee76") }}</el-divider>
          <p class="muted" style="margin: 0 0 10px">
            {{ t("m.2b5f2fa49d") }}<code>{{ embedding?.modelDir }}</code>
          </p>
          <div class="model-list">
            <div v-for="model in models" :key="model.id" class="model-row">
              <div class="model-main">
                <div class="model-title">
                  <b>{{ model.name }}</b>
                  <el-tag v-for="tag in model.tags" :key="tag" size="small" effect="plain">{{ tag }}</el-tag>
                  <el-tag v-if="model.installed" size="small" type="success" effect="plain">{{ t("m.9719fec8fe") }}</el-tag>
                </div>
                <p class="muted model-meta"> {{ t("m.d5e72f518e", { p0: model.dims, p1: model.contextTokens, p2: bytesLabel(model.bytes) }) }} </p>
                <el-progress
                  v-if="model.download?.state === 'downloading'"
                  :percentage="progressOf(model.id, model.download.done, model.download.total)"
                  :stroke-width="6"
                  style="max-width: 320px"
                />
                <p v-if="model.download?.state === 'error'" class="error-text">{{ model.download.message }}</p>
              </div>
              <div class="model-actions">
                <el-button
                  v-if="!model.installed" size="small" type="primary" plain
                  :disabled="model.download?.state === 'downloading'"
                  @click="startDownload(model.id)"
                >
                  {{ model.download?.state === 'downloading' ? t("m.0164eeb469") : t("m.f26ef91424") }}
                </el-button>
                <el-button v-else size="small" text @click="deleteModel(model.id)">{{ t("m.2f4aaddde3") }}</el-button>
              </div>
            </div>
          </div>
        </el-tab-pane>

        <el-tab-pane :label="t('m.6737638850')" name="llm">
          <div class="retrieval-head">
            <div>
              <b>{{ t("m.5b4e8f59cf") }}</b>
              <p class="muted" style="margin: 2px 0 0"> {{ t("m.cccf7dc2db", { p0: providerLabel('llm', form.providerDefaults.llm) }) }} </p>
            </div>
            <el-button type="primary" plain @click="openLlmCreate">{{ t("m.bdeac64cd8") }}</el-button>
          </div>

          <el-table :data="form.providers.llm" class="provider-table">
            <el-table-column :label="t('m.18c63459a2')" width="80">
              <template #default="{ row }">
                <el-tag v-if="isDefault('llm', row)" type="warning" size="small">{{ t("m.18c63459a2") }}</el-tag>
                <el-button v-else text size="small" @click="setDefault('llm', row)">{{ t("m.1af3ec21f4") }}</el-button>
              </template>
            </el-table-column>
            <el-table-column prop="name" :label="t('m.d7ec2d3fea')" min-width="150" />
            <el-table-column prop="baseURL" :label="t('m.bcfbd51b5d')" min-width="230" show-overflow-tooltip />
            <el-table-column prop="model" :label="t('m.8000f187a5')" min-width="170" show-overflow-tooltip />
            <el-table-column label="API Key" width="110">
              <template #default="{ row }">
                <el-tag v-if="row.hasApiKey" size="small" type="success" effect="plain">{{ t("m.da208e9c74") }}</el-tag>
                <span v-else class="muted">{{ t("m.71dc8feb59") }}</span>
              </template>
            </el-table-column>
            <el-table-column :label="t('m.7854b52a88')" width="80">
              <template #default="{ row }">
                <el-tag v-if="row.enabled" size="small" type="success">{{ t("m.7854b52a88") }}</el-tag>
                <span v-else class="muted">{{ t("m.5c56a88945") }}</span>
              </template>
            </el-table-column>
            <el-table-column :label="t('m.2b6bc0f293')" width="200" fixed="right">
              <template #default="{ row, $index }">
                <el-button text type="primary" @click="openLlmEdit($index)">{{ t("m.95b351c862") }}</el-button>
                <el-button text :loading="probing" @click="probeProvider('llm', row)">{{ t("m.69d6005038") }}</el-button>
                <el-button text type="danger" @click="removeProvider('llm', $index)">{{ t("m.2f4aaddde3") }}</el-button>
              </template>
            </el-table-column>
          </el-table>

          <p v-if="probeResult" class="muted" style="margin: 10px 0 0">
            {{ probeTarget }}：{{ probeResult.ok ? t("m.ad6b70383f") : probeResult.message }}
          </p>

          <el-divider />
          <el-checkbox v-model="form.agentEnabled">{{ t("m.64d1e96051") }}</el-checkbox>
          <p class="muted" style="margin: 10px 0 0">{{ status.agent?.reason }}</p>

          <el-dialog v-model="llmDialog" :title="llmEditingIndex >= 0 ? t('m.270e6b994b') : t('m.bdeac64cd8')" width="560px">
            <el-form label-position="top">
              <el-form-item :label="t('m.d7ec2d3fea')">
                <el-input v-model="llmDraft.name" :placeholder="t('m.4a9addb1ab')" />
              </el-form-item>
              <el-form-item :label="t('m.bcfbd51b5d')">
                <el-input v-model="llmDraft.baseURL" placeholder="https://api.example.com/v1" />
              </el-form-item>
              <el-form-item :label="t('m.0e0f4df36c')">
                <el-input v-model="llmDraft.model" placeholder="deepseek-chat" />
              </el-form-item>
              <el-form-item :label="t('m.7c7402707f')">
                <el-input
                  v-model="llmDraft.apiKey" type="password" show-password
                  :placeholder="llmDraft.hasApiKey ? t('m.b51d02dba2') : t('m.c20cba8992')"
                />
              </el-form-item>
              <el-form-item :label="t('m.74337d254a')">
                <el-input v-model="llmDraft.apiKeyEnv" :placeholder="t('m.fe91b2c131')" />
              </el-form-item>
              <el-form-item :label="t('m.e0cf2ff9e4')">
                <el-input-number v-model="llmDraft.maxTokens" :min="1" :max="65536" />
              </el-form-item>
              <el-form-item :label="t('m.0cece5ffe4')">
                <el-input
                  v-model="llmParamsText" type="textarea" :rows="6" class="params-input"
                  placeholder="{&#10;  &quot;temperature&quot;: 0.7,&#10;  &quot;top_p&quot;: 0.9&#10;}"
                />
                <p class="muted" style="margin: 6px 0 0"> {{ t("m.b213bf39ea") }} </p>
              </el-form-item>
              <el-checkbox v-model="llmDraft.enabled">{{ t("m.dc98050a3c") }}</el-checkbox>
            </el-form>
            <template #footer>
              <el-button @click="llmDialog = false">{{ t("m.625fb26b4b") }}</el-button>
              <el-button type="primary" @click="saveLlmDraft">{{ t("m.38cf16f220") }}</el-button>
            </template>
          </el-dialog>
        </el-tab-pane>

        <el-tab-pane :label="t('m.e8bc2616b4')" name="capture">
          <el-checkbox v-model="form.captureEnabled">{{ t("m.a78c2f6b40") }}</el-checkbox>
          <el-checkbox v-model="form.autoDistill">{{ t("m.074a8ee2ad") }}</el-checkbox>
          <p class="muted" style="margin: 10px 0 0"> {{ t("m.7e61aaf145") }} </p>
        </el-tab-pane>

        <el-tab-pane :label="t('m.b1dae9bc5c')" name="admin">
          <el-alert
            type="info"
            :closable="false"
            :title="t('m.0a1657de7c')"
            style="margin-bottom: 12px"
          />
          <div class="form-grid">
            <el-form-item :label="t('m.568df23c4e')">
              <el-input v-model="form.adminName" :placeholder="t('m.67e9f7c772')" />
            </el-form-item>
            <el-form-item :label="t('m.1c26b990ed')">
              <el-input v-model="form.adminPassword" type="password" show-password />
            </el-form-item>
          </div>
          <p class="muted" style="margin: 0">
            {{ t("m.4496b3a057") }} <code>python3 server/memory_server.py --data-dir ~/sg-mem --reset-admin-password admin</code>。
          </p>
        </el-tab-pane>

        <el-tab-pane :label="t('m.47d68cd0f4')" name="service">
          <el-descriptions :column="1" border>
            <el-descriptions-item :label="t('m.e0f801c9d5')">v{{ health?.version ?? '—' }}</el-descriptions-item>
            <el-descriptions-item :label="t('m.f105c3d82a')">{{ status.dataDir }}</el-descriptions-item>
            <el-descriptions-item :label="t('m.15c64aa0b4')">{{ health?.configPath || t("m.736c8dea7b") }}</el-descriptions-item>
            <el-descriptions-item :label="t('m.e85c4d54c6')">{{ status.usersExist ?? 0 }}</el-descriptions-item>
            <el-descriptions-item :label="t('m.cf9398a1ae')">
              {{ Object.values(health?.counts ?? {}).reduce((sum, n) => sum + Number(n || 0), 0) }}
            </el-descriptions-item>
          </el-descriptions>
          <el-divider />
          <div class="toolbar">
            <el-button type="warning" :loading="restarting" @click="restartService">{{ t("m.b4fef633f0") }}</el-button>
            <span class="muted">{{ t("m.2de6973277") }}</span>
          </div>
        </el-tab-pane>
      </el-tabs>
    </el-card>

    <RestartOverlay :visible="restarting" />
  </div>
</template>

<style scoped>
.params-input :deep(textarea) {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
}

.settings-tabs :deep(.el-tabs__header) {
  margin-bottom: 18px;
}

.retrieval-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 14px;
}

.model-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.model-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 12px 14px;
  border: 1px solid var(--sgm-line);
  border-radius: 12px;
}

.model-row.active {
  border-color: var(--sgm-accent);
  background: var(--sgm-accent-soft);
}

.model-main {
  min-width: 0;
}

.model-title {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.model-desc {
  margin: 4px 0 0;
}

.model-meta {
  margin: 2px 0 6px;
  font-size: 12px;
}

.model-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex: none;
}

@media (max-width: 760px) {
  .retrieval-head {
    flex-direction: column;
  }
  .model-row {
    flex-direction: column;
    align-items: stretch;
  }
}
</style>
