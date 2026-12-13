<script setup lang="ts">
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

const TABS: Array<{ name: TabName; label: string }> = [
  { name: 'storage', label: '存储' },
  { name: 'retrieval', label: '语义检索' },
  { name: 'llm', label: 'LLM 与 Agent' },
  { name: 'capture', label: '采集' },
  { name: 'admin', label: '管理员' },
  { name: 'service', label: '服务' },
]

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

const tabNames = TABS.map((tab) => tab.name)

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
  return providerById(kind, id)?.name || id || '未选择'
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
    error.value = err instanceof Error ? err.message : '加载配置失败'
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
    ElMessage.success('已开始下载')
    await refreshEmbedding()
    startPolling()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '下载失败')
  }
}

async function deleteModel(modelId: string): Promise<void> {
  try {
    await removeEmbeddingModel(modelId)
    ElMessage.success('已删除本地模型')
    await refreshEmbedding()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '删除失败')
  }
}

function openEmbCreate(): void {
  embEditingIndex.value = -1
  Object.assign(embDraft, {
    id: '',
    name: `向量服务 ${form.providers.embedding.length + 1}`,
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
    ElMessage.warning('向量服务商需要名称与模型')
    return
  }
  if (embDraft.type === 'remote' && !String(embDraft.baseURL || '').trim()) {
    ElMessage.warning('远程向量服务必须填写端点 URL')
    return
  }
  const payload = clone(embDraft)
  if (embEditingIndex.value >= 0) {
    form.providers.embedding[embEditingIndex.value] = payload
  } else {
    form.providers.embedding.push(payload)
  }
  embDialog.value = false
  ElMessage.success('已加入列表，点「保存配置」后生效')
}

function openLlmCreate(): void {
  llmEditingIndex.value = -1
  Object.assign(llmDraft, {
    id: '',
    name: `LLM 服务 ${form.providers.llm.length + 1}`,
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
    ElMessage.warning('请填写服务商名称与模型')
    return
  }
  if (llmDraft.enabled && !String(llmDraft.baseURL || '').trim()) {
    ElMessage.warning('启用服务商必须填写端点 URL')
    return
  }
  const rawParams = llmParamsText.value.trim()
  let params: Record<string, unknown> = {}
  if (rawParams) {
    let parsed: unknown
    try {
      parsed = JSON.parse(rawParams)
    } catch {
      ElMessage.warning('请求参数不是合法 JSON，例如 {"temperature": 0.7, "top_p": 0.9}')
      return
    }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      ElMessage.warning('请求参数必须是 JSON 对象')
      return
    }
    const blocked = ['messages', 'stream'].filter((key) => key in (parsed as Record<string, unknown>))
    if (blocked.length) {
      ElMessage.warning(`请求参数不能覆盖 ${blocked.join(' / ')}`)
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
  ElMessage.success('已加入列表，点「保存配置」后生效')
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
  probeTarget.value = `${provider.name}（${provider.id || '未保存'}）`
  try {
    const payload = { provider: clone(provider) }
    probeResult.value = await probeConfig(kind, payload)
  } catch (err) {
    probeResult.value = { ok: false, message: err instanceof Error ? err.message : '检测失败' }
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
    if (!provider.name.trim() || !provider.model.trim()) return '向量服务商需要名称与模型'
    if (provider.type === 'remote' && !String(provider.baseURL || '').trim()) {
      return `向量服务商「${provider.name}」缺少端点 URL`
    }
  }
  for (const provider of form.providers.llm) {
    if (!provider.name.trim() || !provider.model.trim()) return 'LLM 服务商需要名称与模型'
    if (provider.enabled && !String(provider.baseURL || '').trim()) {
      return `LLM 服务商「${provider.name}」缺少端点 URL`
    }
  }
  if (form.providerDefaults.embedding &&
      !form.providers.embedding.some((item) => item.id === form.providerDefaults.embedding)) {
    return '默认向量服务商不存在'
  }
  if (form.providerDefaults.llm &&
      !form.providers.llm.some((item) => item.id === form.providerDefaults.llm)) {
    return '默认 LLM 服务商不存在'
  }
  return ''
}

async function save(): Promise<void> {
  if (!form.dataDir.trim()) {
    activeTab.value = 'storage'
    ElMessage.warning('请填写记忆库目录')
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
    ElMessage.warning('管理员新密码至少 6 位')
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
      error.value = result.message || '保存失败'
      return
    }
    if (result.restartRequired) {
      ElMessage.success('配置已保存，正在重启服务')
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
        error.value = '等待服务恢复超时：请检查服务日志后手动刷新页面。'
      }
      return
    }
    ElMessage.success('配置已保存并生效')
    await load()
  } catch (err) {
    error.value = err instanceof Error ? err.message : '保存失败'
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
    error.value = '等待服务恢复超时：请检查服务日志后手动刷新页面。'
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
        <h1>系统设置</h1>
        <p class="sub">按分类分页维护；保存即写入服务配置文件；服务商/检索/采集配置热生效，监听地址或数据目录变化才需要重启。</p>
      </div>
      <div class="toolbar">
        <el-button :loading="loading" @click="load">重新加载</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存配置</el-button>
      </div>
    </div>

    <el-alert v-if="error" type="error" :closable="false" :title="error" />

    <el-skeleton v-if="loading && !status" :rows="8" animated />

    <el-card v-if="status" shadow="never">
      <el-tabs v-model="activeTab" class="settings-tabs">
        <el-tab-pane label="存储" name="storage">
          <el-form label-position="top">
            <el-form-item label="记忆库目录">
              <el-input v-model="form.dataDir" placeholder="/home/dongasai/sg-mem" />
            </el-form-item>
            <p class="muted" style="margin: 0">
              当前配置：{{ status.dataDir }}<template v-if="status.usersExist">
                · 已注册 {{ status.usersExist }} 个用户
              </template>
            </p>
          </el-form>
        </el-tab-pane>

        <el-tab-pane label="语义检索" name="retrieval">
          <div class="retrieval-head">
            <div>
              <b>向量服务商（可多个，可设默认）</b>
              <p class="muted" style="margin: 2px 0 0">
                默认：{{ providerLabel('embedding', form.providerDefaults.embedding) }} ·
                状态：{{ embedding?.ready ? `生效 · ${embedding.model}` : embedding?.reason || '未就绪' }}
              </p>
            </div>
            <el-button type="primary" plain @click="openEmbCreate">添加向量服务商</el-button>
          </div>

          <p class="muted" style="margin: 0 0 8px">
            本地模型统一存放：<code>{{ embedding?.modelDir || '数据目录/.models' }}</code>（下载后离线可用）
          </p>
          <el-table :data="form.providers.embedding" class="provider-table">
            <el-table-column label="默认" width="80">
              <template #default="{ row }">
                <el-tag v-if="isDefault('embedding', row)" type="warning" size="small">默认</el-tag>
                <el-button v-else text size="small" @click="setDefault('embedding', row)">设为默认</el-button>
              </template>
            </el-table-column>
            <el-table-column prop="name" label="名称" min-width="140" show-overflow-tooltip />
            <el-table-column label="类型" width="90">
              <template #default="{ row }">
                <el-tag size="small" effect="plain">{{ row.type === 'remote' ? '远程' : '本地' }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="model" label="模型" min-width="170" show-overflow-tooltip />
            <el-table-column label="端点（远程）" min-width="210" show-overflow-tooltip>
              <template #default="{ row }">
                <span v-if="row.type === 'remote'">{{ row.baseURL || '—' }}</span>
                <span v-else class="muted">本地模型统一目录</span>
              </template>
            </el-table-column>
            <el-table-column label="API Key" width="110">
              <template #default="{ row }">
                <el-tag v-if="row.hasApiKey" size="small" type="success" effect="plain">已配置</el-tag>
                <span v-else class="muted">未配置</span>
              </template>
            </el-table-column>
            <el-table-column label="启用" width="80">
              <template #default="{ row }">
                <el-tag v-if="row.enabled" size="small" type="success">启用</el-tag>
                <span v-else class="muted">停用</span>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="200" fixed="right">
              <template #default="{ row, $index }">
                <el-button text type="primary" @click="openEmbEdit($index)">编辑</el-button>
                <el-button text :loading="probing" @click="probeProvider('embedding', row)">检测</el-button>
                <el-button text type="danger" @click="removeProvider('embedding', $index)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>

          <el-dialog v-model="embDialog" :title="embEditingIndex >= 0 ? '编辑向量服务商' : '添加向量服务商'" width="560px">
            <el-form label-position="top">
              <el-form-item label="名称">
                <el-input v-model="embDraft.name" placeholder="例如 BGE-M3" />
              </el-form-item>
              <el-form-item label="类型">
                <el-select v-model="embDraft.type" style="width: 100%">
                  <el-option label="本地" value="local" />
                  <el-option label="远程" value="remote" />
                </el-select>
              </el-form-item>
              <el-form-item label="模型">
                <el-select
                  v-if="embDraft.type === 'local'" v-model="embDraft.model"
                  placeholder="选择已下载的本地模型" style="width: 100%"
                >
                  <el-option v-for="model in installedModels" :key="model.id" :label="model.name" :value="model.id" />
                </el-select>
                <el-input v-else v-model="embDraft.model" placeholder="如 bge-m3" />
              </el-form-item>
              <el-form-item v-if="embDraft.type === 'remote'" label="端点 URL">
                <el-input v-model="embDraft.baseURL" placeholder="https://api.example.com/v1" />
              </el-form-item>
              <el-form-item label="API Key（留空表示保留原 Key）">
                <el-input
                  v-model="embDraft.apiKey" type="password" show-password
                  :placeholder="embDraft.hasApiKey ? '已保存，留空不修改' : '可选'"
                />
              </el-form-item>
              <el-form-item label="或使用环境变量名">
                <el-input v-model="embDraft.apiKeyEnv" placeholder="例如 OPENAI_API_KEY" />
              </el-form-item>
              <el-checkbox v-model="embDraft.enabled">启用该服务商</el-checkbox>
            </el-form>
            <template #footer>
              <el-button @click="embDialog = false">取消</el-button>
              <el-button type="primary" @click="saveEmbDraft">确定</el-button>
            </template>
          </el-dialog>

          <p v-if="probeResult" class="muted" style="margin: 10px 0 0">
            {{ probeTarget }}：{{ probeResult.ok ? `可用 ${probeResult.dimensions ?? ''} 维 ${probeResult.ms ?? ''}ms` : probeResult.message }}
          </p>

          <el-divider>本地模型（下载后离线可用）</el-divider>
          <p class="muted" style="margin: 0 0 10px">
            模型目录：<code>{{ embedding?.modelDir }}</code>
          </p>
          <div class="model-list">
            <div v-for="model in models" :key="model.id" class="model-row">
              <div class="model-main">
                <div class="model-title">
                  <b>{{ model.name }}</b>
                  <el-tag v-for="tag in model.tags" :key="tag" size="small" effect="plain">{{ tag }}</el-tag>
                  <el-tag v-if="model.installed" size="small" type="success" effect="plain">已下载</el-tag>
                </div>
                <p class="muted model-meta">
                  {{ model.dims }} 维 · 上下文 {{ model.contextTokens }} · {{ bytesLabel(model.bytes) }}
                </p>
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
                  {{ model.download?.state === 'downloading' ? '下载中…' : '下载' }}
                </el-button>
                <el-button v-else size="small" text @click="deleteModel(model.id)">删除</el-button>
              </div>
            </div>
          </div>
        </el-tab-pane>

        <el-tab-pane label="LLM 与 Agent" name="llm">
          <div class="retrieval-head">
            <div>
              <b>LLM 服务商（可多个，可设默认）</b>
              <p class="muted" style="margin: 2px 0 0">
                默认：{{ providerLabel('llm', form.providerDefaults.llm) }}；蒸馏与 Agent 使用空间生效的服务商。
              </p>
            </div>
            <el-button type="primary" plain @click="openLlmCreate">添加 LLM 服务商</el-button>
          </div>

          <el-table :data="form.providers.llm" class="provider-table">
            <el-table-column label="默认" width="80">
              <template #default="{ row }">
                <el-tag v-if="isDefault('llm', row)" type="warning" size="small">默认</el-tag>
                <el-button v-else text size="small" @click="setDefault('llm', row)">设为默认</el-button>
              </template>
            </el-table-column>
            <el-table-column prop="name" label="名称" min-width="150" />
            <el-table-column prop="baseURL" label="端点 URL" min-width="230" show-overflow-tooltip />
            <el-table-column prop="model" label="模型" min-width="170" show-overflow-tooltip />
            <el-table-column label="API Key" width="110">
              <template #default="{ row }">
                <el-tag v-if="row.hasApiKey" size="small" type="success" effect="plain">已配置</el-tag>
                <span v-else class="muted">未配置</span>
              </template>
            </el-table-column>
            <el-table-column label="启用" width="80">
              <template #default="{ row }">
                <el-tag v-if="row.enabled" size="small" type="success">启用</el-tag>
                <span v-else class="muted">停用</span>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="200" fixed="right">
              <template #default="{ row, $index }">
                <el-button text type="primary" @click="openLlmEdit($index)">编辑</el-button>
                <el-button text :loading="probing" @click="probeProvider('llm', row)">检测</el-button>
                <el-button text type="danger" @click="removeProvider('llm', $index)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>

          <p v-if="probeResult" class="muted" style="margin: 10px 0 0">
            {{ probeTarget }}：{{ probeResult.ok ? '可用' : probeResult.message }}
          </p>

          <el-divider />
          <el-checkbox v-model="form.agentEnabled">启用服务器 agent（蒸馏/召回/决策）</el-checkbox>
          <p class="muted" style="margin: 10px 0 0">{{ status.agent?.reason }}</p>

          <el-dialog v-model="llmDialog" :title="llmEditingIndex >= 0 ? '编辑 LLM 服务商' : '添加 LLM 服务商'" width="560px">
            <el-form label-position="top">
              <el-form-item label="名称">
                <el-input v-model="llmDraft.name" placeholder="例如 DeepSeek" />
              </el-form-item>
              <el-form-item label="端点 URL">
                <el-input v-model="llmDraft.baseURL" placeholder="https://api.example.com/v1" />
              </el-form-item>
              <el-form-item label="模型名">
                <el-input v-model="llmDraft.model" placeholder="deepseek-chat" />
              </el-form-item>
              <el-form-item label="API Key（留空表示保留原 Key）">
                <el-input
                  v-model="llmDraft.apiKey" type="password" show-password
                  :placeholder="llmDraft.hasApiKey ? '已保存，留空不修改' : '可选'"
                />
              </el-form-item>
              <el-form-item label="或使用环境变量名">
                <el-input v-model="llmDraft.apiKeyEnv" placeholder="例如 DEEPSEEK_API_KEY" />
              </el-form-item>
              <el-form-item label="最大输出 token">
                <el-input-number v-model="llmDraft.maxTokens" :min="1" :max="65536" />
              </el-form-item>
              <el-form-item label="请求参数（JSON，可选）">
                <el-input
                  v-model="llmParamsText" type="textarea" :rows="6" class="params-input"
                  placeholder="{&#10;  &quot;temperature&quot;: 0.7,&#10;  &quot;top_p&quot;: 0.9&#10;}"
                />
                <p class="muted" style="margin: 6px 0 0">
                  与默认请求体（model / messages / max_tokens / temperature=0.2）合并，同名键覆盖；不能写 messages、stream。
                </p>
              </el-form-item>
              <el-checkbox v-model="llmDraft.enabled">启用该服务商</el-checkbox>
            </el-form>
            <template #footer>
              <el-button @click="llmDialog = false">取消</el-button>
              <el-button type="primary" @click="saveLlmDraft">确定</el-button>
            </template>
          </el-dialog>
        </el-tab-pane>

        <el-tab-pane label="采集" name="capture">
          <el-checkbox v-model="form.captureEnabled">对话自动捕获</el-checkbox>
          <el-checkbox v-model="form.autoDistill">自动蒸馏</el-checkbox>
          <p class="muted" style="margin: 10px 0 0">
            关闭捕获后客户端不再写入原始对话；自动蒸馏依赖 LLM，未配置时自动跳过。
          </p>
        </el-tab-pane>

        <el-tab-pane label="管理员" name="admin">
          <el-alert
            type="info"
            :closable="false"
            title="只改后台登录密码，不影响用户 API token。"
            style="margin-bottom: 12px"
          />
          <div class="form-grid">
            <el-form-item label="管理员账号名（可选）">
              <el-input v-model="form.adminName" placeholder="不修改请留空" />
            </el-form-item>
            <el-form-item label="管理员新密码（可选，至少 6 位）">
              <el-input v-model="form.adminPassword" type="password" show-password />
            </el-form-item>
          </div>
          <p class="muted" style="margin: 0">
            忘记密码时在服务器上执行
            <code>python3 server/memory_server.py --data-dir ~/sg-mem --reset-admin-password admin</code>。
          </p>
        </el-tab-pane>

        <el-tab-pane label="服务" name="service">
          <el-descriptions :column="1" border>
            <el-descriptions-item label="服务版本">v{{ health?.version ?? '—' }}</el-descriptions-item>
            <el-descriptions-item label="记忆库目录">{{ status.dataDir }}</el-descriptions-item>
            <el-descriptions-item label="配置文件">{{ health?.configPath || '默认路径' }}</el-descriptions-item>
            <el-descriptions-item label="注册用户">{{ status.usersExist ?? 0 }}</el-descriptions-item>
            <el-descriptions-item label="记忆条目">
              {{ Object.values(health?.counts ?? {}).reduce((sum, n) => sum + Number(n || 0), 0) }}
            </el-descriptions-item>
          </el-descriptions>
          <el-divider />
          <div class="toolbar">
            <el-button type="warning" :loading="restarting" @click="restartService">仅重启服务</el-button>
            <span class="muted">不写配置，只重启进程；重启期间页面会自动等待恢复。</span>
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
