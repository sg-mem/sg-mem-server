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
import type { ConfigStatus, EmbeddingStatus, HealthInfo, ProbeResult } from '@/api/types'
import RestartOverlay from '@/components/RestartOverlay.vue'

type TabName = 'storage' | 'retrieval' | 'llm' | 'capture' | 'admin' | 'service'
type EmbeddingMode = 'off' | 'local' | 'remote'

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
const probing = ref(false)
const restarting = ref(false)
let pollTimer: number | null = null

const form = reactive({
  dataDir: '',
  embeddingMode: 'off' as EmbeddingMode,
  localModel: 'bge-small-zh-v1.5',
  remoteBaseURL: '',
  remoteModel: '',
  remoteApiKey: '',
  remoteApiKeyIsEnv: false,
  llmBaseURL: '',
  llmModel: '',
  llmApiKey: '',
  llmApiKeyIsEnv: false,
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

const modeOptions = [
  { label: '关闭', value: 'off' },
  { label: '本地', value: 'local' },
  { label: '远程', value: 'remote' },
]

const models = computed(() => embedding.value?.models ?? [])
const downloading = computed(() =>
  models.value.some((model) => model.download?.state === 'downloading'),
)

/** 「使用中」= 后台配置确实启用了本地，且就是这个模型（不是「选中了」）。 */
function isInUse(modelId: string): boolean {
  return Boolean(
    embedding.value?.enabled &&
      embedding.value.provider === 'local' &&
      embedding.value.model === modelId,
  )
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
    form.embeddingMode = data.embedding?.enabled
      ? data.embedding.provider === 'remote'
        ? 'remote'
        : 'local'
      : 'off'
    const installed = embeddingData.models.filter((model) => model.installed)
    const savedLocal = data.embedding?.enabled && data.embedding.provider !== 'remote'
      ? String(data.embedding?.model || '')
      : ''
    form.localModel = installed.some((model) => model.id === savedLocal)
      ? savedLocal
      : installed[0]?.id || ''
    form.remoteBaseURL = data.embedding?.baseURL || ''
    form.remoteModel = data.embedding?.provider === 'remote' ? String(data.embedding?.model || '') : ''
    form.llmBaseURL = data.llm?.baseURL || ''
    form.llmModel = data.llm?.model || ''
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

async function runProbe(): Promise<void> {
  probing.value = true
  probeResult.value = null
  try {
    probeResult.value = await probeConfig('embedding', {
      embedding:
        form.embeddingMode === 'local'
          ? { provider: 'local', model: form.localModel }
          : {
              provider: 'remote',
              baseURL: form.remoteBaseURL,
              model: form.remoteModel,
              apiKey: form.remoteApiKey,
            },
    })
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

async function save(): Promise<void> {
  if (!form.dataDir.trim()) {
    activeTab.value = 'storage'
    ElMessage.warning('请填写记忆库目录')
    return
  }
  if (form.embeddingMode === 'local' && !form.localModel) {
    activeTab.value = 'retrieval'
    ElMessage.warning('请先下载并选择一个本地模型')
    return
  }
  if (form.embeddingMode === 'remote' && (!form.remoteBaseURL.trim() || !form.remoteModel.trim())) {
    activeTab.value = 'retrieval'
    ElMessage.warning('远程检索需要填写端点 URL 和模型名')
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
    const embeddingBody: Record<string, unknown> = {
      enabled: form.embeddingMode !== 'off',
      provider: form.embeddingMode === 'remote' ? 'remote' : 'local',
      model: form.embeddingMode === 'remote' ? form.remoteModel.trim() : form.localModel,
    }
    if (form.embeddingMode === 'remote') {
      embeddingBody.baseURL = form.remoteBaseURL.trim()
      if (form.remoteApiKey.trim()) {
        if (form.remoteApiKeyIsEnv) embeddingBody.apiKeyEnv = form.remoteApiKey.trim()
        else embeddingBody.apiKey = form.remoteApiKey.trim()
      }
    }
    const body: Record<string, unknown> = {
      dataDir: form.dataDir.trim(),
      embedding: embeddingBody,
      llm: { baseURL: form.llmBaseURL.trim(), model: form.llmModel.trim() },
      agent: {
        enabled: form.agentEnabled,
        baseURL: form.llmBaseURL.trim(),
        model: form.llmModel.trim(),
      },
      capture: { enabled: form.captureEnabled, autoDistill: form.autoDistill },
    }
    if (form.llmApiKey.trim()) {
      const llm = body.llm as Record<string, unknown>
      if (form.llmApiKeyIsEnv) llm.apiKeyEnv = form.llmApiKey.trim()
      else llm.apiKey = form.llmApiKey.trim()
    }
    if (form.adminName.trim()) body.adminName = form.adminName.trim()
    if (form.adminPassword) body.adminPassword = form.adminPassword

    const result = await saveConfig(body)
    if (!result.ok) {
      error.value = result.message || '保存失败'
      return
    }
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
        <p class="sub">按分类分页维护；保存即写入服务配置文件并自动重启（记忆内容不受影响）。</p>
      </div>
      <div class="toolbar">
        <el-button :loading="loading" @click="load">重新加载</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存并重启</el-button>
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

        <!-- 语义检索：关闭 / 本地（内置 ONNX 模型）/ 远程（OpenAI 兼容） -->
        <el-tab-pane label="语义检索" name="retrieval">
          <div class="retrieval-head">
            <div>
              <b>语义检索（嵌入源）</b>
              <p class="muted" style="margin: 2px 0 0">
                当前：{{ embedding?.ready ? `生效 · ${embedding.model}` : embedding?.reason || '未就绪' }}
              </p>
            </div>
            <el-segmented v-model="form.embeddingMode" :options="modeOptions" />
          </div>

          <template v-if="form.embeddingMode === 'local'">
            <p class="muted" style="margin: 0 0 12px">
              本地模型目录：<code>{{ embedding?.modelDir }}</code> · 下载后离线可用，不随安装包分发。
            </p>
            <div class="model-list">
              <div
                v-for="model in models"
                :key="model.id"
                class="model-row"
                :class="{ active: form.embeddingMode === 'local' && model.id === form.localModel }"
              >
                <div class="model-main">
                  <div class="model-title">
                    <b>{{ model.name }}</b>
                    <el-tag v-for="tag in model.tags" :key="tag" size="small" effect="plain">
                      {{ tag }}
                    </el-tag>
                    <el-tag v-if="model.installed" size="small" type="success" effect="plain">
                      已下载
                    </el-tag>
                    <el-tag v-if="isInUse(model.id)" size="small" type="warning" effect="plain">
                      使用中
                    </el-tag>
                  </div>
                  <p class="muted model-desc">{{ model.description }}</p>
                  <p class="muted model-meta">
                    {{ model.dims }} 维 · 上下文 {{ model.contextTokens }} · {{ bytesLabel(model.bytes) }} ·
                    {{ model.pooling === 'mean' ? '均值池化' : 'CLS 池化' }}
                  </p>
                  <el-progress
                    v-if="model.download?.state === 'downloading'"
                    :percentage="progressOf(model.id, model.download.done, model.download.total)"
                    :stroke-width="6"
                    style="max-width: 320px"
                  />
                  <p
                    v-if="model.download?.state === 'error'"
                    class="error-text"
                    style="margin: 4px 0 0"
                  >
                    {{ model.download.message }}
                  </p>
                </div>
                <div class="model-actions">
                  <el-button
                    v-if="!model.installed"
                    size="small"
                    type="primary"
                    plain
                    :disabled="model.download?.state === 'downloading'"
                    @click="startDownload(model.id)"
                  >
                    {{ model.download?.state === 'downloading' ? '下载中…' : '下载' }}
                  </el-button>
                  <el-button
                    v-else
                    size="small"
                    type="primary"
                    :plain="model.id !== form.localModel"
                    :disabled="model.id === form.localModel"
                    @click="form.localModel = model.id"
                  >
                    {{ model.id === form.localModel ? '已选用' : '选用' }}
                  </el-button>
                  <el-button v-if="model.installed" size="small" text @click="deleteModel(model.id)">
                    删除
                  </el-button>
                </div>
              </div>
            </div>
            <el-alert
              v-if="!form.localModel"
              type="info"
              :closable="false"
              style="margin-top: 12px"
              title="还没有可用的本地模型：先下载一个（BGE small 中文最小，25MB），再点「选用」。"
            />
            <div class="toolbar" style="margin-top: 12px">
              <el-button :loading="probing" :disabled="!form.localModel" @click="runProbe">
                检测本地模型
              </el-button>
              <span v-if="probeResult" class="muted">
                {{ probeResult.ok
                  ? `可用：${probeResult.dimensions} 维，${probeResult.ms}ms`
                  : probeResult.message }}
              </span>
            </div>
          </template>

          <template v-else-if="form.embeddingMode === 'remote'">
            <div class="form-grid">
              <el-form-item label="端点 URL">
                <el-input v-model="form.remoteBaseURL" placeholder="https://api.example.com/v1" />
              </el-form-item>
              <el-form-item label="模型名">
                <el-input v-model="form.remoteModel" placeholder="text-embedding-3-small" />
              </el-form-item>
              <el-form-item label="API Key（留空表示不修改）">
                <el-input v-model="form.remoteApiKey" type="password" show-password />
              </el-form-item>
              <el-form-item label=" ">
                <el-checkbox v-model="form.remoteApiKeyIsEnv">上面填写的是环境变量名</el-checkbox>
              </el-form-item>
            </div>
            <div class="toolbar">
              <el-button :loading="probing" @click="runProbe">检测远程服务</el-button>
              <span v-if="probeResult" class="muted">
                {{ probeResult.ok
                  ? `可用：${probeResult.dimensions} 维，${probeResult.ms ?? 0}ms`
                  : probeResult.message }}
              </span>
            </div>
          </template>

          <p v-else class="muted" style="margin: 0">
            关闭后使用内置关键词检索（无需外部模型）：中文按二元组切分打分，库小的时候毫秒级。
          </p>

          <p class="muted" style="margin: 14px 0 0">
            状态：{{ status.embedding?.reason || '就绪' }}<template v-if="embedding?.dims">
              · {{ embedding.dims }} 维
            </template>
          </p>
        </el-tab-pane>

        <el-tab-pane label="LLM 与 Agent" name="llm">
          <div class="form-grid">
            <el-form-item label="LLM 地址">
              <el-input v-model="form.llmBaseURL" placeholder="https://api.example.com/v1" />
            </el-form-item>
            <el-form-item label="LLM 模型">
              <el-input v-model="form.llmModel" placeholder="模型名" />
            </el-form-item>
            <el-form-item label="API Key（留空表示不修改）">
              <el-input v-model="form.llmApiKey" type="password" show-password />
            </el-form-item>
            <el-form-item label=" ">
              <el-checkbox v-model="form.llmApiKeyIsEnv">上面填写的是环境变量名</el-checkbox>
            </el-form-item>
          </div>
          <el-divider />
          <el-checkbox v-model="form.agentEnabled">启用服务器 agent</el-checkbox>
          <p class="muted" style="margin: 10px 0 0">{{ status.agent?.reason }}</p>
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
