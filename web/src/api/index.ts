/** 管理台 API：只做 HTTP 与类型，不做业务判断（错误由 client.ts 统一收敛）。 */

import { t } from '@/i18n'
import { ApiError, UNAUTHORIZED_EVENT, currentSpaceId, http } from './client'
import type {
  AdminUser,
  AgentChatResult,
  AgentSessionMessage,
  AgentSessionSummary,
  AgentStep,
  BasicResult,
  BootstrapStatus,
  CaptureEntry,
  ChatTurn,
  ConfigStatus,
  CreatedUser,
  DecisionResult,
  EmbeddingStatus,
  HealthInfo,
  LoginResult,
  MemoryEntry,
  MemoryListResult,
  ProbeResult,
  QueryResult,
  SaveConfigResult,
  SearchResult,
  SessionInfo,
  UserList,
  ApiKeyRecord,
  AuditList,
  CreatedKey,
  CurrentSpaceInfo,
  DistillDraftList,
  KeyList,
  MeInfo,
  MemberRecord,
  RuleDetail,
  RuleFile,
  SpaceBackup,
  SpaceDetail,
  SpaceList,
  SpaceProviderState,
  SoulDetail,
  SoulHistory,
  SoulRollbackResult,
  SoulSaveResult,
  SoulVersionDetail,
  TrashList,
  EmbedCallDetail,
  EmbedCallRow,
  LlmCallDetail,
  LlmCallRow,
  ObservabilityQueues,
  ObservabilitySummary,
  SpaceDatabaseResult,
  SpaceFileContent,
  SpaceRealFilesResult,
  SpaceVirtualTreeResult,
} from './types'

// ---- 会话 ----

export async function fetchSession(): Promise<SessionInfo> {
  const { data } = await http.get<SessionInfo>('/auth/session')
  return data
}

export async function loginRequest(name: string, password: string): Promise<LoginResult> {
  const { data } = await http.post<LoginResult>('/auth/login', { name, password })
  return data
}

export async function logoutRequest(): Promise<BasicResult> {
  const { data } = await http.post<BasicResult>('/auth/logout')
  return data
}

export async function fetchBootstrapStatus(): Promise<BootstrapStatus> {
  const { data } = await http.get<BootstrapStatus>('/bootstrap/status')
  return data
}

export async function initAdminRequest(name: string, password: string): Promise<BasicResult> {
  const { data } = await http.post<BasicResult>('/bootstrap/init-admin', { name, password })
  return data
}

// ---- 概览 / 配置 ----

export async function fetchHealth(): Promise<HealthInfo> {
  const { data } = await http.get<HealthInfo>('/health')
  return data
}

export async function fetchConfigStatus(): Promise<ConfigStatus> {
  const { data } = await http.get<ConfigStatus>('/config')
  return data
}

export async function saveConfig(body: Record<string, unknown>): Promise<SaveConfigResult> {
  const { data } = await http.post<SaveConfigResult>('/config', body)
  return data
}

export async function fetchEmbeddingStatus(): Promise<EmbeddingStatus> {
  const { data } = await http.get<EmbeddingStatus>('/embedding')
  return data
}

export async function downloadEmbeddingModel(id: string): Promise<BasicResult> {
  const { data } = await http.post<BasicResult>('/embedding/download', { id })
  return data
}

export async function removeEmbeddingModel(id: string): Promise<BasicResult> {
  const { data } = await http.post<BasicResult>('/embedding/remove', { id })
  return data
}

export async function probeConfig(
  kind: 'embedding' | 'llm' | 'agent' | 'storage',
  body: Record<string, unknown> = {},
): Promise<ProbeResult> {
  const { data } = await http.post<ProbeResult>('/config/probe', { kind, ...body })
  return data
}

export async function requestRestart(): Promise<BasicResult> {
  const { data } = await http.post<BasicResult>('/restart')
  return data
}

// ---- 记忆（admin 域，作用于服务自身记忆库） ----

export interface AgentStreamHandlers {
  onMeta?: (meta: { mode: string; model?: string; maxSteps?: number }) => void
  onReasoning?: (delta: string) => void
  onContent?: (delta: string) => void
  onStepStart?: (step: { tool: string; args: Record<string, string> }) => void
  onStep?: (step: AgentStep) => void
  onResetContent?: () => void
  onDone?: (result: AgentChatResult) => void
}

function dispatchSseFrame(frame: string, handlers: AgentStreamHandlers): void {
  let event = 'message'
  const dataLines: string[] = []
  for (const line of frame.split('\n')) {
    if (line.startsWith('event:')) event = line.slice(6).trim()
    else if (line.startsWith('data:')) dataLines.push(line.slice(5).replace(/^ /, ''))
  }
  if (dataLines.length === 0) return
  let payload: Record<string, unknown>
  try {
    payload = JSON.parse(dataLines.join('\n')) as Record<string, unknown>
  } catch {
    return
  }
  if (event === 'meta') handlers.onMeta?.(payload as never)
  else if (event === 'reasoning') handlers.onReasoning?.(String(payload.delta ?? ''))
  else if (event === 'content') handlers.onContent?.(String(payload.delta ?? ''))
  else if (event === 'step_start') handlers.onStepStart?.(payload as never)
  else if (event === 'step') handlers.onStep?.(payload as unknown as AgentStep)
  else if (event === 'reset_content') handlers.onResetContent?.()
  else if (event === 'done') handlers.onDone?.(payload as unknown as AgentChatResult)
}

/**
 * 流式 agent：用 fetch 读 SSE（axios 浏览器端拿不到流），逐块回调。
 * 取消时传 AbortSignal；401 与普通接口一样广播登出事件。
 */
export async function agentChatStream(
  message: string,
  history: ChatTurn[],
  handlers: AgentStreamHandlers,
  options: AgentChatOptions = {},
): Promise<void> {
  const spaceId = currentSpaceId()
  const response = await fetch('/admin/api/agent/chat/stream', {
    method: 'POST',
    credentials: 'same-origin',
    headers: {
      'content-type': 'application/json',
      ...(spaceId ? { 'X-SG-MEM-Space': spaceId } : {}),
    },
    body: JSON.stringify({ message, history, maxSteps: options.maxSteps, sessionId: options.sessionId }),
    signal: options.signal,
  })
  if (response.status === 401) {
    window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT))
    throw new ApiError(t("m.db3375dc5a"), 401)
  }
  if (!response.ok) {
    let text = `HTTP ${response.status}`
    try {
      const body = (await response.json()) as { message?: string; error?: string }
      text = body.message || body.error || text
    } catch {
      // 非 JSON 错误体：用状态码。
    }
    throw new ApiError(text, response.status)
  }
  if (!response.body) {
    throw new ApiError(t("m.68bfe1dbfa"))
  }
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      let boundary = buffer.indexOf('\n\n')
      while (boundary >= 0) {
        dispatchSseFrame(buffer.slice(0, boundary), handlers)
        buffer = buffer.slice(boundary + 2)
        boundary = buffer.indexOf('\n\n')
      }
    }
    if (buffer.trim()) dispatchSseFrame(buffer, handlers)
  } finally {
    reader.releaseLock()
  }
}

export interface SearchPayload {
  query: string
  type?: string
  limit?: number
}

export async function searchMemory(payload: SearchPayload): Promise<SearchResult> {
  const { data } = await http.post<SearchResult>('/memory/search', payload)
  return data
}

export async function listSpaceBackups(
  spaceId: string,
): Promise<{ ok: boolean; backups: SpaceBackup[]; keep: number }> {
  const { data } = await http.get<{ ok: boolean; backups: SpaceBackup[]; keep: number }>(
    `/spaces/${spaceId}/backups`,
  )
  return data
}

export async function createSpaceBackup(spaceId: string): Promise<{ ok: boolean; name: string }> {
  const { data } = await http.post<{ ok: boolean; name: string }>(`/spaces/${spaceId}/backups`)
  return data
}

export async function restoreSpaceBackup(
  spaceId: string,
  name: string,
): Promise<{ ok: boolean; restoredFrom: string; safetyBackup: string }> {
  const { data } = await http.post<{ ok: boolean; restoredFrom: string; safetyBackup: string }>(
    `/spaces/${spaceId}/backups/${encodeURIComponent(name)}/restore`,
    { confirm: true },
  )
  return data
}

export async function listCaptures(
  spaceId: string,
  payload: {
    user?: string
    day?: string
    server?: string
    agent?: string
    sessionId?: string
    limit?: number
  } = {},
): Promise<{ ok: boolean; entries: CaptureEntry[]; users: string[] }> {
  const { data } = await http.post<{ ok: boolean; entries: CaptureEntry[]; users: string[] }>(
    `/spaces/${spaceId}/captures`,
    payload,
  )
  return data
}

export async function listMemory(payload: {
  type?: string
  limit?: number
  offset?: number
}): Promise<MemoryListResult> {
  const { data } = await http.post<MemoryListResult>('/memory/list', payload)
  return data
}

export async function readMemory(uri: string): Promise<MemoryEntry> {
  const { data } = await http.post<MemoryEntry>('/memory/read', { uri })
  return data
}

export async function reflectMemory(
  question: string,
  limit = 8,
  history: ChatTurn[] = [],
  signal?: AbortSignal,
): Promise<QueryResult> {
  const { data } = await http.post<QueryResult>(
    '/memory/reflect',
    { question, limit, history },
    { signal },
  )
  return data
}

export interface AgentChatOptions {
  sessionId?: string
  maxSteps?: number
  signal?: AbortSignal
}

export async function agentChat(
  message: string,
  history: ChatTurn[] = [],
  options: AgentChatOptions = {},
): Promise<AgentChatResult> {
  const { data } = await http.post<AgentChatResult>(
    '/agent/chat',
    { message, history, maxSteps: options.maxSteps, sessionId: options.sessionId },
    // 工具循环可能跑多轮 LLM，比普通接口慢：给 5 分钟，别被默认 90s 掐断。
    { signal: options.signal, timeout: 300_000 },
  )
  return data
}

export async function listAgentSessions(params: {
  q?: string
  limit?: number
  offset?: number
} = {}): Promise<{ ok: boolean; sessions: AgentSessionSummary[]; total: number }> {
  const { data } = await http.get<{
    ok: boolean
    sessions: AgentSessionSummary[]
    total: number
  }>('/agent/sessions', { params })
  return data
}

export async function createAgentSession(title = t("m.1ac07a4bb2")): Promise<{ ok: boolean; session: AgentSessionSummary }> {
  const { data } = await http.post<{ ok: boolean; session: AgentSessionSummary }>('/agent/sessions', { title })
  return data
}

export async function renameAgentSession(
  id: string,
  title: string,
): Promise<{ ok: boolean; session: AgentSessionSummary }> {
  const { data } = await http.patch<{ ok: boolean; session: AgentSessionSummary }>(
    `/agent/sessions/${encodeURIComponent(id)}`,
    { title },
  )
  return data
}

export async function deleteAgentSession(id: string): Promise<{ ok: boolean }> {
  const { data } = await http.delete<{ ok: boolean }>(`/agent/sessions/${encodeURIComponent(id)}`)
  return data
}

export async function truncateAgentSession(
  id: string,
  keep: number,
): Promise<{ ok: boolean; deleted: number }> {
  const { data } = await http.post<{ ok: boolean; deleted: number }>(
    `/agent/sessions/${encodeURIComponent(id)}/truncate`,
    { keep },
  )
  return data
}

export async function fetchAgentSessionMessages(
  id: string,
): Promise<{ ok: boolean; session: AgentSessionSummary; messages: AgentSessionMessage[] }> {
  const { data } = await http.get<{
    ok: boolean
    session: AgentSessionSummary
    messages: AgentSessionMessage[]
  }>(`/agent/sessions/${encodeURIComponent(id)}/messages`)
  return data
}

// ---- 决策 ----

export interface DecisionPayload {
  question: string
  options: string[]
  context?: string
  limit?: number
}

export async function solveDecision(payload: DecisionPayload): Promise<DecisionResult> {
  const { data } = await http.post<DecisionResult>('/decision/solve', payload)
  return data
}

// ---- 用户（系统管理员） ----

export async function listUsers(): Promise<UserList> {
  const { data } = await http.get<UserList>('/users')
  return data
}

export async function createUser(payload: {
  name: string
  nickname?: string
  role: string
  password?: string
}): Promise<CreatedUser> {
  const { data } = await http.post<CreatedUser>('/users', payload)
  return data
}

export async function patchUser(
  id: string,
  payload: { nickname?: string; status?: string; role?: string },
): Promise<{ ok: boolean; user: AdminUser }> {
  const { data } = await http.patch(`/users/${id}`, payload)
  return data
}

export async function changeUserPassword(id: string, password: string): Promise<BasicResult> {
  const { data } = await http.post<BasicResult>(`/users/${id}/password`, { password })
  return data
}

export async function deleteUser(id: string): Promise<BasicResult> {
  const { data } = await http.delete<BasicResult>(`/users/${id}`)
  return data
}

// ---- 空间 ----

export async function fetchSpaces(view: 'mine' | 'all' = 'mine'): Promise<SpaceList> {
  const { data } = await http.get<SpaceList>('/spaces', { params: { view } })
  return data
}

export async function createSpace(name: string): Promise<{ ok: boolean; space: SpaceDetail }> {
  const { data } = await http.post('/spaces', { name })
  return data
}

export async function fetchSpace(id: string): Promise<{ ok: boolean; space: SpaceDetail }> {
  const { data } = await http.get(`/spaces/${id}`)
  return data
}

export async function patchSpace(
  id: string,
  payload: Record<string, unknown>,
): Promise<{ ok: boolean; space: SpaceDetail }> {
  const { data } = await http.patch(`/spaces/${id}`, payload)
  return data
}

export async function deleteSpace(id: string, confirm: string): Promise<BasicResult> {
  const { data } = await http.delete(`/spaces/${id}`, { data: { confirm } })
  return data
}

export async function listMembers(id: string): Promise<{ ok: boolean; members: MemberRecord[] }> {
  const { data } = await http.get(`/spaces/${id}/members`)
  return data
}

export async function addMember(
  id: string,
  payload: { name?: string; userId?: string; role: string; memoryAccess: string },
): Promise<{ ok: boolean; member: MemberRecord }> {
  const { data } = await http.post(`/spaces/${id}/members`, payload)
  return data
}

export async function patchMember(
  spaceId: string,
  userId: string,
  payload: { role?: string; memoryAccess?: string },
): Promise<{ ok: boolean; member: MemberRecord }> {
  const { data } = await http.patch(`/spaces/${spaceId}/members/${userId}`, payload)
  return data
}

export async function removeMember(spaceId: string, userId: string): Promise<BasicResult> {
  const { data } = await http.delete(`/spaces/${spaceId}/members/${userId}`)
  return data
}

export async function fetchSpaceRealFiles(
  spaceId: string,
  path = '',
  limit = 5000,
): Promise<SpaceRealFilesResult> {
  const { data } = await http.get<SpaceRealFilesResult>(`/spaces/${spaceId}/contents/real/files`, {
    params: { path, limit },
  })
  return data
}

export async function fetchSpaceRealFile(spaceId: string, path: string): Promise<SpaceFileContent> {
  const { data } = await http.get<SpaceFileContent>(`/spaces/${spaceId}/contents/real/file`, {
    params: { path },
  })
  return data
}

export async function fetchSpaceVirtualTree(
  spaceId: string,
  userId = '',
): Promise<SpaceVirtualTreeResult> {
  const { data } = await http.post<SpaceVirtualTreeResult>(
    `/spaces/${spaceId}/contents/virtual/tree`,
    { userId },
  )
  return data
}

export async function fetchSpaceVirtualFile(
  spaceId: string,
  path: string,
  userId = '',
): Promise<SpaceFileContent> {
  const { data } = await http.post<SpaceFileContent>(`/spaces/${spaceId}/contents/virtual/file`, {
    path,
    userId,
  })
  return data
}

export async function fetchSpaceDatabase(spaceId: string, limit = 100): Promise<SpaceDatabaseResult> {
  const { data } = await http.get<SpaceDatabaseResult>(`/spaces/${spaceId}/contents/database`, {
    params: { limit },
  })
  return data
}

export async function fetchSpaceStats(id: string): Promise<{ ok: boolean; stats: SpaceDetail['stats'] }> {
  const { data } = await http.get(`/spaces/${id}/stats`)
  return data
}

export async function fetchRules(id: string): Promise<{ ok: boolean; rules: RuleFile[]; canEdit: boolean }> {
  const { data } = await http.get(`/spaces/${id}/rules`)
  return data
}

export async function fetchRule(id: string, name: string): Promise<{ ok: boolean; rule: RuleDetail }> {
  const { data } = await http.get(`/spaces/${id}/rules/${name}`)
  return data
}

export async function saveRule(
  id: string,
  name: string,
  content: string,
): Promise<{ ok: boolean; rule: RuleDetail }> {
  const { data } = await http.put(`/spaces/${id}/rules/${name}`, { content })
  return data
}

// ---- 人物画像（soul） ----

export async function fetchSoul(
  spaceId: string,
  layer: 'self' | 'space' = 'self',
  userId?: string,
): Promise<SoulDetail> {
  const { data } = await http.get<SoulDetail>(`/spaces/${spaceId}/soul`, {
    params: { layer, userId },
  })
  return data
}

export async function saveSoul(
  spaceId: string,
  payload: {
    content: string
    layer?: 'self' | 'space'
    mode?: 'replace' | 'merge'
    userId?: string
    expectedUpdated?: string | null
  },
): Promise<SoulSaveResult> {
  const { data } = await http.put<SoulSaveResult>(`/spaces/${spaceId}/soul`, payload)
  return data
}

export async function fetchSoulHistory(
  spaceId: string,
  layer: 'self' | 'space' = 'self',
  userId?: string,
): Promise<SoulHistory> {
  const { data } = await http.get<SoulHistory>(`/spaces/${spaceId}/soul/history`, {
    params: { layer, userId },
  })
  return data
}

export async function fetchSoulVersion(
  spaceId: string,
  name: string,
  layer: 'self' | 'space' = 'self',
  userId?: string,
): Promise<SoulVersionDetail> {
  const { data } = await http.get<SoulVersionDetail>(`/spaces/${spaceId}/soul/history/${name}`, {
    params: { layer, userId },
  })
  return data
}

export async function rollbackSoul(
  spaceId: string,
  payload: {
    name: string
    layer?: 'self' | 'space'
    userId?: string
    expectedUpdated?: string | null
  },
): Promise<SoulRollbackResult> {
  const { data } = await http.post<SoulRollbackResult>(`/spaces/${spaceId}/soul/rollback`, payload)
  return data
}

// ---- 密钥 ----

export async function fetchKeys(): Promise<KeyList> {
  const { data } = await http.get<KeyList>('/keys')
  return data
}

export async function createKey(payload: {
  name: string
  grants: { spaceId: string; permission: 'read' | 'write' }[]
  expiresAt?: string
}): Promise<CreatedKey> {
  const { data } = await http.post('/keys', payload)
  return data
}

export async function renameKey(id: string, name: string): Promise<{ ok: boolean; key: ApiKeyRecord }> {
  const { data } = await http.patch(`/keys/${id}`, { name })
  return data
}

export async function updateKeyGrants(
  id: string,
  grants: { spaceId: string; permission: 'read' | 'write' }[],
): Promise<{ ok: boolean; key: ApiKeyRecord }> {
  const { data } = await http.patch(`/keys/${id}`, { grants })
  return data
}

export async function rotateKey(id: string): Promise<{ ok: boolean; token: string; key: ApiKeyRecord }> {
  const { data } = await http.post(`/keys/${id}/rotate`)
  return data
}

export async function revealKey(id: string): Promise<{ ok: boolean; token: string }> {
  const { data } = await http.post(`/keys/${id}/reveal`)
  return data
}

export async function revokeKey(id: string): Promise<BasicResult> {
  const { data } = await http.post(`/keys/${id}/revoke`)
  return data
}

// ---- 账号 / 当前空间 / 回收站 ----

export async function fetchMe(): Promise<MeInfo> {
  const { data } = await http.get<MeInfo>('/me')
  return data
}

export async function changeMyPassword(
  oldPassword: string,
  password: string,
): Promise<BasicResult> {
  const { data } = await http.post('/me/password', { oldPassword, password })
  return data
}

export async function updateMyNickname(
  nickname: string,
): Promise<{ ok: boolean; nickname: string; user: AdminUser }> {
  const { data } = await http.patch('/me/nickname', { nickname })
  return data
}

export async function fetchCurrentSpace(): Promise<CurrentSpaceInfo> {
  const { data } = await http.get<CurrentSpaceInfo>('/current-space')
  return data
}

export async function fetchTrash(): Promise<TrashList> {
  const { data } = await http.get<TrashList>('/trash')
  return data
}

export async function restoreTrash(id: string): Promise<BasicResult> {
  const { data } = await http.post(`/trash/${id}/restore`)
  return data
}

export async function purgeTrash(id: string): Promise<BasicResult> {
  const { data } = await http.post(`/trash/${id}/purge`, { confirm: true })
  return data
}

// ---- 蒸馏 / 审批 ----

export async function runDistill(
  spaceId: string,
): Promise<{ ok: boolean; drafts: unknown[]; dropped: unknown[]; note?: string; rulesVersion?: string }> {
  const { data } = await http.post(`/spaces/${spaceId}/distill`, {})
  return data
}

export async function fetchDistillDrafts(spaceId: string): Promise<DistillDraftList> {
  const { data } = await http.get<DistillDraftList>(`/spaces/${spaceId}/distill/drafts`)
  return data
}

export async function approveDistillDraft(spaceId: string, uri: string): Promise<BasicResult> {
  const { data } = await http.post(`/spaces/${spaceId}/distill/drafts/approve`, { uri })
  return data
}

export async function rejectDistillDraft(
  spaceId: string,
  uri: string,
  reason: string,
): Promise<BasicResult> {
  const { data } = await http.post(`/spaces/${spaceId}/distill/drafts/reject`, { uri, reason })
  return data
}

// ---- 平台审计 ----

export async function fetchAudit(limit = 100, spaceId?: string): Promise<AuditList> {
  const { data } = await http.get<AuditList>('/audit', {
    params: { limit, ...(spaceId ? { spaceId } : {}) },
  })
  return data
}

// ---- 模型服务商 ----

export async function fetchSpaceProviders(spaceId: string): Promise<SpaceProviderState> {
  const { data } = await http.get<SpaceProviderState>(`/spaces/${spaceId}/providers`)
  return data
}

export async function saveSpaceProviderPolicy(
  spaceId: string,
  payload: { embedding: string[]; llm: string[] },
): Promise<SpaceProviderState> {
  const { data } = await http.put<SpaceProviderState>(`/spaces/${spaceId}/providers/policy`, payload)
  return data
}

export async function saveSpaceProviderActive(
  spaceId: string,
  payload: { embedding?: string; llm?: string; agent?: string },
): Promise<SpaceProviderState> {
  const { data } = await http.patch<SpaceProviderState>(`/spaces/${spaceId}/providers/active`, payload)
  return data
}

// ---- 运行观测 ----

export interface CallQuery {
  limit?: number
  offset?: number
  status?: string
  scope?: string
  spaceId?: string
}

function callParams(query: CallQuery): Record<string, string | number> {
  const params: Record<string, string | number> = { limit: query.limit ?? 100, offset: query.offset ?? 0 }
  if (query.status) params.status = query.status
  if (query.scope) params.scope = query.scope
  if (query.spaceId) params.spaceId = query.spaceId
  return params
}

export async function fetchObservabilitySummary(hours = 24): Promise<ObservabilitySummary> {
  const { data } = await http.get<ObservabilitySummary>('/observability/summary', { params: { hours } })
  return data
}

export async function fetchLlmCalls(query: CallQuery = {}): Promise<LlmCallRow[]> {
  const { data } = await http.get<{ ok: boolean; calls: LlmCallRow[] }>('/observability/llm', {
    params: callParams(query),
  })
  return data.calls
}

export async function fetchLlmCall(id: number): Promise<LlmCallDetail> {
  const { data } = await http.get<LlmCallDetail>(`/observability/llm/${id}`)
  return data
}

export async function fetchEmbedCall(id: number): Promise<EmbedCallDetail> {
  const { data } = await http.get<EmbedCallDetail>(`/observability/embed/${id}`)
  return data
}

export async function fetchEmbedCalls(query: CallQuery = {}): Promise<EmbedCallRow[]> {
  const { data } = await http.get<{ ok: boolean; calls: EmbedCallRow[] }>('/observability/embed', {
    params: callParams(query),
  })
  return data.calls
}

export async function fetchQueues(): Promise<ObservabilityQueues> {
  const { data } = await http.get<ObservabilityQueues>('/observability/queues')
  return data
}

// ---- 技能 ----

export async function fetchSkills(
  spaceId: string,
  params: { layer?: string; userId?: string; status?: string; q?: string; limit?: number; offset?: number } = {},
): Promise<import('./types').SkillListResult> {
  const { data } = await http.get(`/spaces/${spaceId}/skills`, { params })
  return data
}

export async function fetchSkillDetail(
  spaceId: string, layer: string, name: string, userId?: string,
): Promise<import('./types').SkillDetailResult> {
  const { data } = await http.get(`/spaces/${spaceId}/skills/${layer}/${encodeURIComponent(name)}`,
    { params: userId ? { userId } : {} })
  return data
}

export async function fetchSkillVersion(
  spaceId: string, layer: string, name: string, version: number, userId?: string,
): Promise<{ ok: boolean; version: Record<string, unknown> }> {
  const { data } = await http.get(
    `/spaces/${spaceId}/skills/${layer}/${encodeURIComponent(name)}/versions/${version}`,
    { params: userId ? { userId } : {} })
  return data
}

export async function editSkillVersion(
  spaceId: string, layer: string, name: string, version: number,
  body: Record<string, unknown>, userId?: string,
): Promise<{ ok: boolean }> {
  const { data } = await http.put(
    `/spaces/${spaceId}/skills/${layer}/${encodeURIComponent(name)}/versions/${version}`,
    body, { params: userId ? { userId } : {} })
  return data
}

export async function submitSkillVersion(
  spaceId: string, layer: string, name: string, version: number,
  body: Record<string, unknown> = {}, userId?: string,
): Promise<{ ok: boolean; blocked?: string[]; message?: string }> {
  const { data } = await http.post(
    `/spaces/${spaceId}/skills/${layer}/${encodeURIComponent(name)}/versions/${version}/submit`,
    body, { params: userId ? { userId } : {} })
  return data
}

export async function publishSkillVersion(
  spaceId: string, layer: string, name: string, version: number,
  body: Record<string, unknown> = {}, userId?: string,
): Promise<{ ok: boolean }> {
  const { data } = await http.post(
    `/spaces/${spaceId}/skills/${layer}/${encodeURIComponent(name)}/versions/${version}/publish`,
    body, { params: userId ? { userId } : {} })
  return data
}

export async function rejectSkillVersion(
  spaceId: string, layer: string, name: string, version: number,
  reason: string, userId?: string,
): Promise<{ ok: boolean }> {
  const { data } = await http.post(
    `/spaces/${spaceId}/skills/${layer}/${encodeURIComponent(name)}/versions/${version}/reject`,
    { reason }, { params: userId ? { userId } : {} })
  return data
}

export async function rollbackSkill(
  spaceId: string, layer: string, name: string, body: Record<string, unknown>, userId?: string,
): Promise<{ ok: boolean }> {
  const { data } = await http.post(
    `/spaces/${spaceId}/skills/${layer}/${encodeURIComponent(name)}/rollback`,
    body, { params: userId ? { userId } : {} })
  return data
}

export async function archiveSkill(
  spaceId: string, layer: string, name: string, reason: string, userId?: string,
): Promise<{ ok: boolean }> {
  const { data } = await http.post(
    `/spaces/${spaceId}/skills/${layer}/${encodeURIComponent(name)}/archive`,
    { reason }, { params: userId ? { userId } : {} })
  return data
}

export async function crystallizeSkills(
  spaceId: string, body: { layer: string; userId?: string; dryRun?: boolean },
): Promise<import('./types').SkillCrystallizeResult> {
  const { data } = await http.post(`/spaces/${spaceId}/skills/crystallize`, body)
  return data
}

export async function mergeSkills(
  spaceId: string, body: Record<string, unknown>,
): Promise<{ ok: boolean; name?: string; version?: number }> {
  const { data } = await http.post(`/spaces/${spaceId}/skills/merge`, body)
  return data
}

export async function splitSkill(
  spaceId: string, body: Record<string, unknown>,
): Promise<{ ok: boolean; created?: Array<{ name: string; version: number }> }> {
  const { data } = await http.post(`/spaces/${spaceId}/skills/split`, body)
  return data
}

export async function fetchSkillSettings(spaceId: string): Promise<import('./types').SkillSettingsResult> {
  const { data } = await http.get(`/spaces/${spaceId}/skills/settings`)
  return data
}

export async function saveSkillSettings(
  spaceId: string, settings: Record<string, unknown>,
): Promise<{ ok: boolean; settings: Record<string, unknown> }> {
  const { data } = await http.patch(`/spaces/${spaceId}/skills/settings`, { settings })
  return data
}

export async function exportSkill(
  spaceId: string, layer: string, name: string, version?: number,
): Promise<{ ok: boolean; filename: string; content: string }> {
  const { data } = await http.get(
    `/spaces/${spaceId}/skills/${layer}/${encodeURIComponent(name)}/export`,
    { params: version ? { version } : {} })
  return data
}

export async function updateMyLocale(locale: string): Promise<{ ok: boolean; locale: string }> {
  const { data } = await http.patch<{ ok: boolean; locale: string }>('/me/locale', { locale })
  return data
}
