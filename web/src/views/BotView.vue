<script setup lang="ts">
import { t } from '@/i18n'

import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import {
  ChatDotRound,
  Close,
  Download,
  EditPen,
  MagicStick,
  Promotion,
  RefreshLeft,
} from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import {
  agentChat,
  agentChatStream,
  createAgentSession,
  deleteAgentSession,
  fetchAgentSessionMessages,
  listAgentSessions,
  readMemory,
  renameAgentSession,
  truncateAgentSession,
} from '@/api'
import type {
  AgentChatResult,
  AgentCitation,
  AgentSessionMessage,
  AgentSessionSummary,
  AgentStep,
  ChatTurn,
  MemoryEntry,
  QueryEvidence,
} from '@/api/types'
import { useSpaceStore } from '@/stores/space'
import { renderMarkdown } from '@/utils/markdown'

const SUMMARY_QUESTION = computed(() => t("m.978e83ca76"))
const HISTORY_TURNS = 10

const SUGGESTIONS = computed(() => [
  { label: t("m.8a2896800a"), prompt: SUMMARY_QUESTION.value },
  { label: t("m.d0690c4201"), prompt: t("m.cec831b0fc") },
  { label: t("m.7072bbfcec"), prompt: t("m.bb64c81813") },
  { label: t("m.22b173571d"), prompt: t("m.38931e83bd") },
])

interface ChatMessage {
  id: number
  role: 'user' | 'assistant'
  content: string
  time: string
  mode?: string
  model?: string
  searchMode?: string
  note?: string
  evidence?: QueryEvidence[]
  steps?: AgentStep[]
  citations?: AgentCitation[]
  reasoning?: string
  showReasoning?: boolean
  streaming?: boolean
  pending?: boolean
  error?: boolean
  aborted?: boolean
  interrupted?: boolean
  durationMs?: number
}

const space = useSpaceStore()

const sessions = ref<AgentSessionSummary[]>([])
const sessionQuery = ref('')
const sessionTotal = ref(0)
const SESSION_PAGE = 30
let sessionSearchTimer: number | undefined
const sessionsOpen = ref(true)
const activeId = ref('')
const loadingSessions = ref(false)
const loadingMessages = ref(false)

const messages = ref<ChatMessage[]>([])
const draft = ref('')
const sending = ref(false)
const scroller = ref<HTMLElement | null>(null)
const controller = ref<AbortController | null>(null)
const stickToBottom = ref(true)

const citationVisible = ref(false)
const citationLoading = ref(false)
const citationError = ref('')
const citationEntry = ref<MemoryEntry | null>(null)

let sequence = Date.now()

const canSend = computed(() => draft.value.trim() !== '' && !sending.value)
const activeSession = computed(
  () => sessions.value.find((item) => item.id === activeId.value) ?? null,
)
const lastAssistantId = computed<number | null>(() => {
  for (let index = messages.value.length - 1; index >= 0; index -= 1) {
    const item = messages.value[index]
    if (item.role === 'assistant') return item.pending ? null : item.id
  }
  return null
})

function nextId(): number {
  sequence += 1
  return sequence
}

function stamp(): string {
  return new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
}

function formatTime(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
}

function formatSessionTime(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  const now = new Date()
  const sameDay =
    date.getFullYear() === now.getFullYear() &&
    date.getMonth() === now.getMonth() &&
    date.getDate() === now.getDate()
  return sameDay
    ? date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
    : date.toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' })
}

function toChatMessage(message: AgentSessionMessage): ChatMessage {
  return {
    id: message.id,
    role: message.role,
    content: message.content,
    time: formatTime(message.createdAt),
    reasoning: message.reasoning || '',
    showReasoning: false,
    steps: message.steps ?? [],
    citations: message.citations ?? [],
    evidence: message.evidence ?? [],
    note: message.note ?? undefined,
    interrupted: message.interrupted === true,
  }
}

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : t("m.f50bf41832")
}

async function loadSessions(): Promise<void> {
  loadingSessions.value = true
  try {
    const result = await listAgentSessions({
      q: sessionQuery.value.trim() || undefined,
      limit: SESSION_PAGE,
      offset: 0,
    })
    sessions.value = result.sessions
    sessionTotal.value = result.total ?? result.sessions.length
    if (!activeId.value && sessions.value.length > 0) {
      await activateSession(sessions.value[0].id)
    }
  } catch (error) {
    ElMessage.error(errorText(error))
  } finally {
    loadingSessions.value = false
  }
}

async function loadMoreSessions(): Promise<void> {
  if (sessions.value.length >= sessionTotal.value) return
  try {
    const result = await listAgentSessions({
      q: sessionQuery.value.trim() || undefined,
      limit: SESSION_PAGE,
      offset: sessions.value.length,
    })
    sessions.value = [...sessions.value, ...result.sessions]
    sessionTotal.value = result.total ?? sessions.value.length
  } catch (error) {
    ElMessage.error(errorText(error))
  }
}

async function activateSession(id: string): Promise<void> {
  if (id === activeId.value && messages.value.length > 0) return
  loadingMessages.value = true
  stickToBottom.value = true
  try {
    const result = await fetchAgentSessionMessages(id)
    activeId.value = id
    messages.value = result.messages.map(toChatMessage)
    repairMessages()
    await nextTick()
    scrollToBottom(true)
  } catch (error) {
    ElMessage.error(errorText(error))
  } finally {
    loadingMessages.value = false
  }
}

/** 服务端最后一条只有提问（回答没落库）时，补一条本地「未完成」，避免只剩提问。 */
function repairMessages(): void {
  const last = messages.value[messages.value.length - 1]
  if (!last || last.role !== 'user') return
  messages.value.push({
    id: nextId(),
    role: 'assistant',
    content: '',
    time: stamp(),
    interrupted: true,
    showReasoning: false,
  })
}

async function rollbackSession(keep: number): Promise<void> {
  if (!activeId.value) return
  try {
    await truncateAgentSession(activeId.value, keep)
  } catch (error) {
    ElMessage.error(errorText(error))
  }
}

async function ensureSession(): Promise<boolean> {
  if (activeId.value) return true
  try {
    const created = await createAgentSession()
    sessions.value.unshift(created.session)
    activeId.value = created.session.id
    messages.value = []
    return true
  } catch (error) {
    ElMessage.error(errorText(error))
    return false
  }
}

async function newConversation(): Promise<void> {
  if (sending.value) {
    ElMessage.warning(t("m.3c86780890"))
    return
  }
  try {
    const created = await createAgentSession()
    sessions.value.unshift(created.session)
    activeId.value = created.session.id
    messages.value = []
    draft.value = ''
    await nextTick()
    scrollToBottom(true)
  } catch (error) {
    ElMessage.error(errorText(error))
  }
}

async function switchSession(id: string): Promise<void> {
  if (sending.value) {
    ElMessage.warning(t("m.6dafc7e685"))
    return
  }
  if (id === activeId.value) return
  draft.value = ''
  await activateSession(id)
}

async function removeSession(session: AgentSessionSummary): Promise<void> {
  if (sending.value) {
    ElMessage.warning(t("m.1e9f490a08"))
    return
  }
  try {
    await ElMessageBox.confirm(t("m.64b8caa5a1", { p0: session.title }), t("m.1021bde029"), {
      type: 'warning',
      confirmButtonText: t("m.2f4aaddde3"),
      cancelButtonText: t("m.625fb26b4b"),
    })
  } catch {
    return
  }
  try {
    await deleteAgentSession(session.id)
    sessions.value = sessions.value.filter((item) => item.id !== session.id)
    if (activeId.value === session.id) {
      activeId.value = ''
      messages.value = []
      if (sessions.value.length > 0) await activateSession(sessions.value[0].id)
    }
  } catch (error) {
    ElMessage.error(errorText(error))
  }
}

async function renameSession(session: AgentSessionSummary): Promise<void> {
  try {
    const result = await ElMessageBox.prompt(t("m.20ffc4a57c"), t("m.ea7a732c91"), {
      inputValue: session.title,
      confirmButtonText: t("m.be5fbbe34c"),
      cancelButtonText: t("m.625fb26b4b"),
      inputValidator: (value: string) => (value.trim() !== '' ? true : t("m.7bcb6e9879")),
    })
    const title = String(result.value || '').trim()
    if (!title) return
    const renamed = await renameAgentSession(session.id, title)
    session.title = renamed.session.title
  } catch (error) {
    if (error instanceof Error) ElMessage.error(errorText(error))
  }
}

async function refreshSessionList(): Promise<void> {
  try {
    const result = await listAgentSessions({
      q: sessionQuery.value.trim() || undefined,
      limit: Math.max(SESSION_PAGE, sessions.value.length),
      offset: 0,
    })
    sessions.value = result.sessions
    sessionTotal.value = result.total ?? result.sessions.length
  } catch {
    // 列表刷新失败不影响当前回答。
  }
}

watch(sessionQuery, () => {
  if (sessionSearchTimer !== undefined) window.clearTimeout(sessionSearchTimer)
  sessionSearchTimer = window.setTimeout(() => {
    sessionSearchTimer = undefined
    void loadSessions()
  }, 300)
})

function historyTurns(): ChatTurn[] {
  return messages.value
    .filter(
      (item) =>
        !item.pending && !item.error && !item.aborted && !item.interrupted &&
        item.content.trim() !== '',
    )
    .slice(-HISTORY_TURNS)
    .map((item) => ({ role: item.role, content: item.content }))
}

function scrollToBottom(force = false): void {
  void nextTick(() => {
    const el = scroller.value
    if (!el) return
    if (!force && !stickToBottom.value) return
    el.scrollTop = el.scrollHeight
    stickToBottom.value = true
  })
}

function onScroll(): void {
  const el = scroller.value
  if (!el) return
  stickToBottom.value = el.scrollHeight - el.scrollTop - el.clientHeight < 96
}

let scrollFrame = 0

/** 流式增量很密：一帧最多滚一次，避免每个 token 都触发重排。 */
function scheduleScroll(force = false): void {
  if (scrollFrame !== 0) return
  scrollFrame = requestAnimationFrame(() => {
    scrollFrame = 0
    scrollToBottom(force)
  })
}

function isAbortError(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === 'AbortError') ||
    (typeof error === 'object' && error !== null &&
      (error as { name?: string }).name === 'AbortError')
  )
}

function applyResult(message: ChatMessage, result: AgentChatResult): void {
  message.pending = false
  message.streaming = false
  message.interrupted = false
  message.showReasoning = false
  message.mode = result.mode
  message.model = result.model
  message.searchMode = result.searchMode
  message.note = result.note
  message.evidence = result.evidence ?? []
  message.steps = result.steps ?? message.steps ?? []
  message.citations = result.citations ?? []
  const answer = (result.answer ?? '').trim()
  message.content =
    answer || message.content || (result.mode === 'agent' ? t("m.ab8961b578") : '')
}

function formatStepArgs(args: Record<string, string> | undefined): string {
  return Object.entries(args ?? {})
    .map(([key, value]) => `${key}=${value}`)
    .join(' · ')
}

function canRegenerate(item: ChatMessage): boolean {
  return (
    item.role === 'assistant' &&
    !item.pending &&
    !item.streaming &&
    !item.error &&
    item.id === lastAssistantId.value
  )
}

async function submit(text: string, clearDraft = false): Promise<void> {
  const content = text.trim()
  if (content === '' || sending.value) return
  if (!(await ensureSession())) return
  const history = historyTurns()
  messages.value.push({ id: nextId(), role: 'user', content, time: stamp() })
  if (clearDraft) draft.value = ''
  const placeholder = reactive<ChatMessage>({
    id: nextId(),
    role: 'assistant',
    content: '',
    time: stamp(),
    pending: true,
    streaming: true,
    reasoning: '',
    showReasoning: true,
    steps: [],
  })
  messages.value.push(placeholder)
  sending.value = true
  controller.value = new AbortController()
  stickToBottom.value = true
  scheduleScroll(true)
  const startedAt = performance.now()
  let finished = false
  let receivedAny = false
  const sessionId = activeId.value
  try {
    await agentChatStream(
      content,
      history,
      {
        onMeta(meta) {
          receivedAny = true
          placeholder.mode = meta.mode
          placeholder.model = meta.model
        },
        onReasoning(delta) {
          receivedAny = true
          placeholder.reasoning = (placeholder.reasoning ?? '') + delta
          scheduleScroll()
        },
        onContent(delta) {
          receivedAny = true
          placeholder.content += delta
          scheduleScroll()
        },
        onResetContent() {
          // 这一轮只是「我先查一下」的过程话，调用工具后清掉。
          placeholder.content = ''
        },
        onStepStart(step) {
          receivedAny = true
          const steps = placeholder.steps ?? []
          steps.push({ tool: step.tool, args: step.args, ok: true, running: true })
          placeholder.steps = steps
          scheduleScroll()
        },
        onStep(step) {
          receivedAny = true
          const steps = placeholder.steps ?? []
          const index = steps.findIndex((item) => item.running && item.tool === step.tool)
          if (index >= 0) steps[index] = step
          else steps.push(step)
          placeholder.steps = steps
          scheduleScroll()
        },
        onDone(result) {
          finished = true
          placeholder.durationMs = Math.round(performance.now() - startedAt)
          applyResult(placeholder, result)
        },
      },
      { sessionId, signal: controller.value.signal },
    )
    if (!finished && !controller.value?.signal.aborted) {
      if (!receivedAny) {
        // 代理不支持 SSE 时退回普通接口，保证还能回答。
        const result = await agentChat(content, history, {
          sessionId,
          signal: controller.value.signal,
        })
        placeholder.durationMs = Math.round(performance.now() - startedAt)
        applyResult(placeholder, result)
      } else {
        placeholder.pending = false
        placeholder.streaming = false
        placeholder.interrupted = true
      }
    }
  } catch (error) {
    placeholder.pending = false
    placeholder.streaming = false
    if (isAbortError(error)) {
      placeholder.aborted = true
      placeholder.content = placeholder.content || t("m.f927f58b85")
    } else {
      placeholder.error = true
      placeholder.content = errorText(error)
    }
  } finally {
    controller.value = null
    sending.value = false
    scheduleScroll()
    void refreshSessionList()
  }
}

function stopGeneration(): void {
  controller.value?.abort()
}

function sendDraft(): void {
  if (!canSend.value) return
  void submit(draft.value, true)
}

function sendSummary(): void {
  void submit(SUMMARY_QUESTION.value)
}

async function retry(message: ChatMessage): Promise<void> {
  const index = messages.value.findIndex((item) => item.id === message.id)
  if (index <= 0) return
  const previous = messages.value[index - 1]
  if (previous.role !== 'user') return
  const question = previous.content
  // 服务端保留前 index-1 条（删掉这条提问及之后的回答），再重新发问，避免重复提问。
  await rollbackSession(index - 1)
  messages.value.splice(index - 1, 2)
  void submit(question)
}

async function editMessage(message: ChatMessage): Promise<void> {
  if (sending.value || message.role !== 'user') return
  const index = messages.value.findIndex((item) => item.id === message.id)
  if (index < 0) return
  try {
    const result = await ElMessageBox.prompt(t("m.5343c53417"), t("m.0a222b79a3"), {
      inputValue: message.content,
      inputType: 'textarea',
      confirmButtonText: t("m.1535fcfa4c"),
      cancelButtonText: t("m.625fb26b4b"),
      inputValidator: (value: string) => (value.trim() !== '' ? true : t("m.9f0dc1288a")),
    })
    const text = String(result.value || '').trim()
    if (!text) return
    await rollbackSession(index)
    messages.value.splice(index)
    void submit(text)
  } catch {
    // 取消编辑
  }
}

async function copyText(text: string): Promise<void> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
    } else {
      const area = document.createElement('textarea')
      area.value = text
      area.style.position = 'fixed'
      area.style.opacity = '0'
      document.body.appendChild(area)
      area.select()
      document.execCommand('copy')
      document.body.removeChild(area)
    }
    ElMessage.success(t("m.52e6abbe5c"))
  } catch {
    ElMessage.error(t("m.42c11077e1"))
  }
}

function exportConversation(): void {
  if (messages.value.length === 0) return
  const title = activeSession.value?.title || t("m.ae2095e5e5")
  const body = messages.value
    .filter((item) => !item.pending && (item.content || item.note))
    .map((item) => `### ${item.role === 'user' ? t("m.1681525453") : 'Agent'}\n\n${item.content || item.note || ''}`)
    .join('\n\n---\n\n')
  const blob = new Blob([`# ${title}\n\n${body}\n`], { type: 'text/markdown;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `${title.replace(/[\\/:*?"<>|]/g, '_') || 'conversation'}.md`
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
  URL.revokeObjectURL(url)
}

async function openCitation(citation: AgentCitation): Promise<void> {
  citationVisible.value = true
  citationLoading.value = true
  citationError.value = ''
  citationEntry.value = null
  try {
    citationEntry.value = await readMemory(citation.uri)
  } catch (error) {
    citationError.value = errorText(error)
  } finally {
    citationLoading.value = false
  }
}

function onComposerKeydown(event: KeyboardEvent): void {
  if (event.key !== 'Enter' || event.shiftKey) return
  // 中文输入法选词时的 Enter 不发送。
  if (event.isComposing || event.keyCode === 229) return
  event.preventDefault()
  sendDraft()
}

onMounted(() => {
  if (window.innerWidth < 960) sessionsOpen.value = false
  void loadSessions()
})

onBeforeUnmount(() => {
  controller.value?.abort()
})
</script>

<template>
  <div class="page chat-page">
    <div class="page-header">
      <div>
        <h1>Agent Bot</h1>
        <p class="sub"> {{ t("m.3fd2c7eb87") }} </p>
      </div>
      <div class="toolbar">
        <el-button :icon="ChatDotRound" @click="sessionsOpen = !sessionsOpen">
          {{ sessionsOpen ? t("m.073040aa02") : t("m.50161b0859") }}
        </el-button>
        <el-tag v-if="space.current" type="info" effect="plain">{{ space.current.name }}</el-tag>
        <el-button :icon="MagicStick" :disabled="sending" @click="sendSummary">{{ t("m.8a2896800a") }}</el-button>
        <el-button :icon="Download" :disabled="messages.length === 0" @click="exportConversation"> {{ t("m.55405ea6ff") }} </el-button>
        <el-button :icon="RefreshLeft" :disabled="sending" @click="newConversation">{{ t("m.1ac07a4bb2") }}</el-button>
      </div>
    </div>

    <div class="chat-body">
      <aside v-if="sessionsOpen" class="sessions">
        <div class="sessions-head">
          <span>{{ t("m.50161b0859") }}</span>
          <el-button link type="primary" :disabled="sending" @click="newConversation">{{ t("m.26bb841878") }}</el-button>
        </div>
        <div class="sessions-search">
          <el-input v-model="sessionQuery" size="small" :placeholder="t('m.92a62b4740')" clearable />
        </div>
        <div v-loading="loadingSessions" class="session-list">
          <div
            v-for="session in sessions"
            :key="session.id"
            class="session-item"
            :class="{ active: session.id === activeId }"
            @click="switchSession(session.id)"
          >
            <div class="session-main">
              <div class="session-title" :title="session.title" @dblclick.stop="renameSession(session)">
                {{ session.title }}
              </div>
              <div class="session-meta">
                {{ formatSessionTime(session.updatedAt) }}
                <template v-if="session.messageCount"> {{ t("m.1295de155f", { p0: session.messageCount }) }}</template>
              </div>
            </div>
            <el-icon class="session-edit" :title="t('m.c8ce4b36cb')" @click.stop="renameSession(session)">
              <EditPen />
            </el-icon>
            <el-icon class="session-del" :title="t('m.1021bde029')" @click.stop="removeSession(session)">
              <Close />
            </el-icon>
          </div>
          <div v-if="!loadingSessions && sessions.length === 0" class="muted sessions-empty">
            {{ sessionQuery ? t("m.1923634a49") : t("m.873b1744a8") }}
          </div>
          <el-button
            v-if="sessions.length < sessionTotal"
            link
            size="small"
            class="sessions-more"
            @click="loadMoreSessions"
          >
            {{ t("m.01ec39def9", { p0: sessionTotal }) }}
          </el-button>
        </div>
      </aside>

      <div class="chat-card">
        <div ref="scroller" v-loading="loadingMessages" class="chat-scroll" @scroll="onScroll">
          <div v-if="messages.length === 0" class="empty-state">
            <div class="orb">
              <el-icon><ChatDotRound /></el-icon>
            </div>
            <h3>{{ t("m.eadf9129f9") }}</h3>
            <p>{{ t("m.6762c94b51") }}</p>
            <div class="suggestions">
              <button
                v-for="item in SUGGESTIONS"
                :key="item.label"
                class="suggestion"
                @click="submit(item.prompt)"
              >
                {{ item.label }}
              </button>
            </div>
          </div>

          <div v-for="item in messages" :key="item.id" class="msg" :class="item.role">
            <div class="avatar" :class="item.role">{{ item.role === 'user' ? t("m.1681525453") : 'AI' }}</div>
            <div class="body">
              <div class="bubble" :class="{ 'bubble-error': item.error, 'bubble-aborted': item.aborted }">
                <div v-if="item.pending && !item.content && !item.reasoning" class="typing">
                  <i /><i /><i />
                </div>
                <template v-else>
                  <el-alert
                    v-if="item.interrupted"
                    class="note"
                    type="warning"
                    :closable="false"
                    :title="t('m.4691cc5004')"
                  />
                  <div v-if="item.reasoning" class="thinking">
                    <button
                      class="thinking-head"
                      type="button"
                      @click="item.showReasoning = !item.showReasoning"
                    >
                      <span class="thinking-label">{{ t("m.0178ef0681") }}</span>
                      <span class="muted">
                        {{ item.streaming ? t("m.4cd7a41809") : item.showReasoning ? t("m.def9e98b60") : t("m.e2edde5adb") }}
                      </span>
                    </button>
                    <pre v-if="item.showReasoning" class="thinking-body">{{ item.reasoning }}</pre>
                  </div>
                  <el-collapse v-if="item.steps?.length" class="steps">
                    <el-collapse-item :name="`steps-${item.id}`">
                      <template #title>
                        <span class="steps-title">{{ t("m.850b4e4dcc") }} <b>{{ item.steps.length }}</b> {{ t("m.7229ecc631") }}</span>
                      </template>
                      <div
                        v-for="(step, index) in item.steps"
                        :key="`${item.id}-${index}`"
                        class="step"
                      >
                        <div class="step-head">
                          <span class="step-index">{{ index + 1 }}</span>
                          <span class="step-tool mono">{{ step.tool }}</span>
                          <span class="step-status" :class="{ failed: !step.ok }">
                            {{ step.running ? t("m.8d11c5c893") : step.ok ? 'ok' : t("m.acd5cb847a") }}
                          </span>
                          <span v-if="step.ms !== undefined" class="muted">{{ step.ms }} ms</span>
                        </div>
                        <div v-if="formatStepArgs(step.args)" class="step-args mono">
                          {{ formatStepArgs(step.args) }}
                        </div>
                        <div v-if="step.summary" class="step-summary">{{ step.summary }}</div>
                        <div v-if="step.error" class="step-error">{{ step.error }}</div>
                      </div>
                    </el-collapse-item>
                  </el-collapse>
                  <!-- renderMarkdown 先转义 HTML 再套标签，模型输出不会当标签执行 -->
                  <!-- eslint-disable-next-line vue/no-v-html -->
                  <div v-if="item.content" class="md" v-html="renderMarkdown(item.content)" />
                  <div
                    v-else-if="!item.pending && !item.note && !item.evidence?.length && !item.interrupted"
                    class="muted"
                  >
                    {{ t("m.2f9bdd14cd") }}
                  </div>
                  <div v-if="item.citations?.length" class="citations">
                    <span class="citations-label muted">{{ t("m.3b61c966c8") }}</span>
                    <button
                      v-for="citation in item.citations"
                      :key="citation.uri"
                      class="citation"
                      type="button"
                      :title="citation.uri"
                      @click="openCitation(citation)"
                    >
                      {{ citation.title }}
                    </button>
                  </div>
                  <el-alert v-if="item.note" class="note" type="warning" :closable="false" :title="item.note" />
                  <el-collapse v-if="item.evidence && item.evidence.length" class="evidence">
                    <el-collapse-item :name="String(item.id)">
                      <template #title>
                        <span class="evidence-head">{{ t("m.83145fc88f") }} <b>{{ item.evidence.length }}</b></span>
                      </template>
                      <div v-for="hit in item.evidence" :key="hit.uri" class="evidence-item">
                        <div class="evidence-title">
                          {{ hit.title }}
                          <span class="muted mono">{{ hit.type }} · {{ hit.uri }}</span>
                        </div>
                        <pre class="block">{{ hit.snippet }}</pre>
                      </div>
                    </el-collapse-item>
                  </el-collapse>
                </template>
              </div>
              <div class="meta">
                <template v-if="item.role === 'assistant' && !item.error">
                  <span v-if="item.mode">{{ item.mode === 'agent' ? 'agent' : t("m.8bedce4e54") }}</span>
                  <template v-if="item.model">
                    <span class="dot">·</span>
                    <span>{{ item.model }}</span>
                  </template>
                  <template v-if="item.searchMode">
                    <span class="dot">·</span>
                    <span>{{ item.searchMode }}</span>
                  </template>
                  <template v-if="item.durationMs !== undefined">
                    <span class="dot">·</span>
                    <span>{{ (item.durationMs / 1000).toFixed(1) }}s</span>
                  </template>
                  <span v-if="item.streaming" class="muted">{{ t("m.069491f75d") }}</span>
                </template>
                <span class="time">{{ item.time }}</span>
                <button
                  v-if="item.role === 'user' && item.content && !item.pending"
                  class="link-btn"
                  type="button"
                  @click="editMessage(item)"
                >
                  {{ t("m.95b351c862") }}
                </button>
                <button
                  v-if="item.role === 'assistant' && item.content && !item.pending && !item.error && !item.aborted"
                  class="link-btn"
                  type="button"
                  @click="copyText(item.content)"
                >
                  {{ t("m.79d3abe929") }}
                </button>
                <button
                  v-if="item.error || item.interrupted || canRegenerate(item)"
                  class="link-btn"
                  type="button"
                  @click="retry(item)"
                >
                  {{ item.error ? t("m.132c5cdcce") : t("m.a7c23201a2") }}
                </button>
              </div>
            </div>
          </div>
        </div>

        <div class="composer">
          <el-input
            v-model="draft"
            class="composer-input"
            type="textarea"
            :autosize="{ minRows: 2, maxRows: 6 }"
            resize="none"
            :disabled="sending"
            :placeholder="t('m.d1ce48c982')"
            @keydown="onComposerKeydown"
          />
          <el-button v-if="sending" @click="stopGeneration">{{ t("m.095e938e2a") }}</el-button>
          <el-button
            v-else
            type="primary"
            :icon="Promotion"
            :disabled="!canSend"
            @click="sendDraft"
          >
            {{ t("m.1535fcfa4c") }}
          </el-button>
        </div>
        <div class="composer-hint">
          <span>{{ t("m.78fec2220a") }}</span>
          <span v-if="sending">{{ t("m.6ef3a67fa4") }}</span>
        </div>
      </div>
    </div>

    <el-drawer v-model="citationVisible" :title="t('m.bfcdae3cab')" size="min(560px, 94vw)">
      <div v-if="citationLoading" class="muted">{{ t("m.fb4ca1cf1b") }}</div>
      <el-alert v-else-if="citationError" type="error" :closable="false" :title="citationError" />
      <template v-else-if="citationEntry">
        <h3 class="citation-title">{{ citationEntry.title }}</h3>
        <div class="citation-meta muted mono">{{ citationEntry.type }} · {{ citationEntry.uri }}</div>
        <pre class="block citation-body">{{ citationEntry.content }}</pre>
      </template>
    </el-drawer>
  </div>
</template>

<style scoped>
.chat-page {
  height: calc(100vh - 102px);
}

.chat-card {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--sgm-panel);
  border: 1px solid var(--sgm-line);
  border-radius: 16px;
  overflow: hidden;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}

.chat-scroll {
  flex: 1;
  overflow-y: auto;
  padding: 20px 22px 10px;
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.empty-state {
  margin: auto;
  max-width: 560px;
  padding: 24px;
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  gap: 6px;
}

.orb {
  width: 46px;
  height: 46px;
  border-radius: 15px;
  display: grid;
  place-items: center;
  background: var(--sgm-accent-soft);
  color: var(--sgm-accent);
  font-size: 24px;
}

.empty-state h3 {
  margin: 8px 0 0;
  font-size: 17px;
}

.empty-state p {
  margin: 0;
  color: var(--sgm-muted);
  font-size: 13px;
}

.suggestions {
  margin-top: 12px;
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
}

.suggestion {
  border: 1px solid var(--sgm-line);
  background: #fff;
  color: var(--sgm-text);
  border-radius: 999px;
  padding: 7px 14px;
  font: inherit;
  font-size: 13px;
  cursor: pointer;
  transition:
    border-color 0.15s ease,
    color 0.15s ease,
    background 0.15s ease;
}

.suggestion:hover {
  border-color: var(--sgm-accent);
  color: var(--sgm-accent);
  background: var(--sgm-accent-soft);
}

.msg {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}

.msg.user {
  flex-direction: row-reverse;
}

.avatar {
  flex: 0 0 32px;
  height: 32px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  font-size: 12px;
  font-weight: 600;
  user-select: none;
}

.msg.assistant .avatar {
  background: var(--sgm-accent-soft);
  color: var(--sgm-accent);
}

.msg.user .avatar {
  background: var(--sgm-accent);
  color: #fff;
}

.body {
  max-width: min(76%, 780px);
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.msg.user .body {
  align-items: flex-end;
}

.bubble {
  padding: 10px 14px;
  border-radius: 14px;
  border: 1px solid var(--sgm-line);
  background: #fff;
  font-size: 14px;
  line-height: 1.75;
  word-break: break-word;
}

.msg.assistant .bubble {
  border-bottom-left-radius: 4px;
}

.msg.user .bubble {
  background: var(--sgm-accent);
  border-color: transparent;
  color: #fff;
  white-space: pre-wrap;
  border-bottom-right-radius: 4px;
}

.bubble-error {
  border-color: #fecaca;
  background: #fef2f2;
  color: #b91c1c;
}

.bubble-aborted {
  color: var(--sgm-muted);
}

.meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding: 0 4px;
  font-size: 12px;
  color: var(--sgm-muted);
}

.meta .dot {
  opacity: 0.6;
}

.link-btn {
  border: none;
  background: transparent;
  padding: 0;
  font: inherit;
  color: var(--sgm-accent);
  cursor: pointer;
}

.link-btn:hover {
  text-decoration: underline;
}

.typing {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 2px;
}

.typing i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--sgm-accent);
  opacity: 0.3;
  animation: sgm-blink 1.2s infinite ease-in-out;
}

.typing i:nth-child(2) {
  animation-delay: 0.15s;
}

.typing i:nth-child(3) {
  animation-delay: 0.3s;
}

@keyframes sgm-blink {
  0%,
  80%,
  100% {
    opacity: 0.25;
    transform: translateY(0);
  }
  40% {
    opacity: 1;
    transform: translateY(-2px);
  }
}

.note {
  margin-top: 8px;
}

.evidence {
  margin-top: 8px;
  border-top: 1px dashed var(--sgm-line);
}

.evidence :deep(.el-collapse) {
  border: none;
}

.evidence :deep(.el-collapse-item__header) {
  height: 34px;
  line-height: 34px;
  border-bottom: none;
  background: transparent;
  font-size: 12px;
  color: var(--sgm-muted);
}

.evidence :deep(.el-collapse-item__wrap) {
  border-bottom: none;
}

.evidence-head b {
  color: var(--sgm-accent);
  margin-left: 2px;
}

.evidence-item {
  padding: 8px 0;
}

.evidence-item + .evidence-item {
  border-top: 1px solid var(--sgm-line);
}

.evidence-title {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: baseline;
  font-size: 13px;
  font-weight: 600;
  margin-bottom: 6px;
  word-break: break-all;
}

.evidence-title .muted {
  font-weight: 400;
  font-size: 11.5px;
}

.evidence-item .block {
  max-height: 150px;
  font-size: 12px;
}

.md :deep(p) {
  margin: 0 0 8px;
}

.md :deep(p:last-child) {
  margin-bottom: 0;
}

.md :deep(h1),
.md :deep(h2),
.md :deep(h3),
.md :deep(h4) {
  margin: 4px 0 8px;
  line-height: 1.5;
}

.md :deep(h1) {
  font-size: 18px;
}

.md :deep(h2) {
  font-size: 16px;
}

.md :deep(h3),
.md :deep(h4) {
  font-size: 14.5px;
}

.md :deep(ul),
.md :deep(ol) {
  margin: 4px 0 8px;
  padding-left: 20px;
}

.md :deep(li) {
  margin: 2px 0;
}

.md :deep(code) {
  padding: 1px 5px;
  border-radius: 4px;
  background: #eef2f7;
  font-size: 12.5px;
}

.md :deep(pre.md-code) {
  margin: 6px 0;
  padding: 10px 12px;
  border-radius: 10px;
  background: #0f172a;
  color: #e2e8f0;
  overflow: auto;
}

.md :deep(pre.md-code code) {
  background: transparent;
  padding: 0;
  color: inherit;
}

.md :deep(blockquote) {
  margin: 6px 0;
  padding-left: 10px;
  border-left: 3px solid var(--sgm-line);
  color: var(--sgm-muted);
}

.md :deep(a) {
  color: var(--sgm-accent);
  text-decoration: underline;
}

.thinking {
  margin-bottom: 10px;
}

.thinking-head {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  border: none;
  background: transparent;
  padding: 0;
  font: inherit;
  font-size: 12px;
  color: var(--sgm-muted);
  cursor: pointer;
}

.thinking-label {
  color: var(--sgm-accent);
  font-weight: 600;
}

.thinking-body {
  margin: 6px 0 0;
  padding: 10px 12px;
  border-left: 3px solid var(--sgm-line);
  border-radius: 0 8px 8px 0;
  background: #f8fafc;
  color: var(--sgm-muted);
  font-size: 12px;
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 260px;
  overflow: auto;
}

.steps {
  margin-bottom: 10px;
}

.steps :deep(.el-collapse) {
  border: none;
}

.steps :deep(.el-collapse-item__header) {
  height: 30px;
  line-height: 30px;
  border-bottom: none;
  background: transparent;
  font-size: 12px;
  color: var(--sgm-muted);
}

.steps :deep(.el-collapse-item__wrap) {
  border-bottom: none;
}

.steps-title b {
  color: var(--sgm-accent);
}

.step {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 6px 0;
}

.step + .step {
  border-top: 1px dashed var(--sgm-line);
}

.step-head {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}

.step-index {
  flex: 0 0 18px;
  height: 18px;
  border-radius: 50%;
  display: inline-grid;
  place-items: center;
  background: var(--sgm-accent-soft);
  color: var(--sgm-accent);
  font-size: 11px;
}

.step-tool {
  font-weight: 600;
  color: var(--sgm-text);
}

.step-status {
  color: var(--sgm-accent);
  font-size: 11.5px;
}

.step-status.failed {
  color: var(--el-color-danger);
}

.step-args {
  font-size: 11.5px;
  color: var(--sgm-muted);
  word-break: break-all;
}

.step-error {
  font-size: 12px;
  color: var(--el-color-danger);
}

.citations {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 10px;
}

.citations-label {
  font-size: 12px;
}

.citation {
  max-width: 260px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  border: 1px solid var(--sgm-line);
  border-radius: 999px;
  background: var(--sgm-bg);
  color: var(--sgm-accent);
  padding: 2px 10px;
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}

.citation:hover {
  border-color: var(--sgm-accent);
  background: var(--sgm-accent-soft);
}

.citation-title {
  margin: 0 0 6px;
  font-size: 16px;
}

.citation-meta {
  margin-bottom: 10px;
  font-size: 12px;
  word-break: break-all;
}

.citation-body {
  max-height: none;
}

.composer {
  display: flex;
  align-items: flex-end;
  gap: 10px;
  padding: 12px 16px 4px;
  border-top: 1px solid var(--sgm-line);
}

.composer-input {
  flex: 1;
}

.composer-input :deep(.el-textarea__inner) {
  resize: none;
}

.composer-hint {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 0 16px 10px;
  font-size: 12px;
  color: var(--sgm-muted);
}

@media (max-width: 860px) {
  .chat-page {
    height: calc(100vh - 90px);
  }

  .chat-scroll {
    padding: 14px 12px 8px;
  }

  .body {
    max-width: 86%;
  }

  .page-header .toolbar {
    width: 100%;
  }
}

.chat-body {
  flex: 1;
  min-height: 0;
  display: flex;
  gap: 14px;
}

.sessions {
  flex: 0 0 224px;
  width: 224px;
  display: flex;
  flex-direction: column;
  background: var(--sgm-panel);
  border: 1px solid var(--sgm-line);
  border-radius: 16px;
  overflow: hidden;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}

.sessions-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 14px 8px;
  font-size: 13px;
  font-weight: 600;
  border-bottom: 1px solid var(--sgm-line);
}

.sessions-search {
  padding: 0 10px 8px;
}

.sessions-more {
  margin-top: 6px;
}

.session-list {
  flex: 1;
  overflow-y: auto;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.session-item {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 10px;
  border-radius: 10px;
  cursor: pointer;
}

.session-item:hover {
  background: var(--sgm-bg);
}

.session-item.active {
  background: var(--sgm-accent-soft);
}

.session-main {
  flex: 1;
  min-width: 0;
}

.session-title {
  font-size: 13px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.session-meta {
  margin-top: 2px;
  font-size: 11px;
  color: var(--sgm-muted);
}

.session-edit,
.session-del {
  flex: 0 0 14px;
  font-size: 13px;
  color: var(--sgm-muted);
  opacity: 0;
}

.session-item:hover .session-edit,
.session-item:hover .session-del {
  opacity: 1;
}

.session-edit:hover {
  color: var(--sgm-accent);
}

.session-del:hover {
  color: var(--el-color-danger);
}

.sessions-empty {
  padding: 16px 8px;
  font-size: 12px;
  text-align: center;
}

.step-summary {
  font-size: 12px;
  color: var(--sgm-text);
}

.md :deep(table) {
  border-collapse: collapse;
  width: 100%;
  margin: 8px 0;
  font-size: 13px;
}

.md :deep(th),
.md :deep(td) {
  border: 1px solid var(--sgm-line);
  padding: 6px 10px;
  text-align: left;
  vertical-align: top;
}

.md :deep(th) {
  background: #f8fafc;
  font-weight: 600;
}

@media (max-width: 960px) {
  .chat-page {
    height: calc(100vh - 90px);
  }

  .chat-body {
    position: relative;
  }

  .sessions {
    position: absolute;
    inset: 0 auto 0 0;
    z-index: 10;
    width: 240px;
    flex-basis: 240px;
    box-shadow: 0 10px 30px rgba(15, 23, 42, 0.18);
  }
}
</style>
