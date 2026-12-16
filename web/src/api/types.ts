/** 管理台接口类型（与 docs/admin-api.md 对齐；首版手写，暂不引入代码生成）。 */

export interface AdminUser {
  id: string
  name: string
  nickname?: string
  role: string
  createdAt?: string
  disabled?: boolean
  locale?: string
}

export interface SessionInfo {
  ok: boolean
  hasAdmin: boolean
  setupCompleted: boolean
  user: AdminUser | null
  expiresAt: number | null
}

export interface LoginResult {
  ok: boolean
  user?: AdminUser
  token?: string
  message?: string
}

export interface BootstrapStatus {
  ok: boolean
  hasAdmin: boolean
  setupCompleted: boolean
}

export interface HealthInfo {
  ok: boolean
  version: string
  dataDir: string
  configPath?: string | null
  counts: Record<string, number>
  capture: { lines: number; files: number }
  error: string | null
}

export interface ConfigStatus {
  ok: boolean
  completed: boolean
  dataDir: string
  usersExist: number
  agent: { enabled: boolean; reason: string; model?: string | null }
  embedding: {
    enabled: boolean
    reason: string
    provider?: 'local' | 'remote'
    baseURL?: string | null
    model?: string | null
    modelDir?: string | null
  }
  llm: { baseURL?: string | null; model?: string | null }
  capture: { enabled?: boolean; autoDistill?: boolean }
  providers?: ProviderSet
  providerDefaults?: ProviderDefaults
  restartRequired: boolean
}

export interface SaveConfigResult {
  ok: boolean
  dataDir?: string
  restartRequired?: boolean
  configPath?: string
  next?: string
  message?: string
}

export interface MemoryHit {
  uri: string
  type: string
  title: string
  tags: string[]
  score: number
  snippet: string
  updated?: string
  keywordScore?: number
  vectorScore?: number
}

export interface SearchResult {
  ok: boolean
  mode: string
  total: number
  results: MemoryHit[]
  note?: string
}

export interface MemoryEntry {
  ok: boolean
  uri: string
  type: string
  title: string
  tags: string[]
  created: string
  updated: string
  source?: string | null
  confidence?: number | null
  links: string[]
  content: string
}

export interface MemoryListItem {
  uri: string
  type: string
  title: string
  tags: string[]
  created: string
  updated: string
  layer?: string
  author?: string
  authorName?: string
}

export interface MemoryListResult {
  ok: boolean
  total: number
  offset: number
  entries: MemoryListItem[]
  counts: Record<string, number>
}

export interface QueryEvidence {
  uri: string
  type: string
  title: string
  score: number
  snippet: string
}

export interface QueryResult {
  ok: boolean
  question: string
  evidence: QueryEvidence[]
  mode: 'retrieval' | 'agent' | string
  answer?: string | null
  note?: string
  model?: string
  searchMode?: string
  message?: string
}

/** Agent Bot 多轮对话里回传给服务端的一轮上下文。 */
export interface ChatTurn {
  role: 'user' | 'assistant'
  content: string
}

/** agent 工具循环里的一次工具调用（展示用，入参已截断）。 */
export interface AgentStep {
  tool: string
  args: Record<string, string>
  ok: boolean
  ms?: number
  error?: string
  /** 结果摘要（命中几条/标题/字数），仅展示用。 */
  summary?: string
  /** 前端流式展示用：step_start 已到、step 还没到。 */
  running?: boolean
}

export interface AgentCitation {
  uri: string
  title: string
  type: string
}

export interface AgentSessionSummary {
  id: string
  title: string
  createdAt: string
  updatedAt: string
  messageCount?: number
}

export interface AgentSessionMessage {
  id: number
  role: 'user' | 'assistant'
  content: string
  reasoning?: string
  steps?: AgentStep[]
  citations?: AgentCitation[]
  evidence?: QueryEvidence[]
  note?: string | null
  interrupted?: boolean
  createdAt: string
}

export interface AgentChatResult {
  ok: boolean
  mode: 'agent' | 'retrieval' | string
  answer?: string | null
  citations?: AgentCitation[]
  steps?: AgentStep[]
  usage?: { steps?: number; model?: string }
  model?: string
  note?: string
  searchMode?: string
  evidence?: QueryEvidence[]
  message?: string
  spaceId?: string
}

export interface DecisionResult {
  ok: boolean
  id?: string
  uri?: string
  selected?: string | null
  answer?: string
  rationale?: string
  confidence?: number | null
  evidence?: QueryEvidence[]
  model?: string
  message?: string
}

export interface UserRecord {
  id: string
  name: string
  nickname?: string
  role: string
  createdAt?: string
  disabled?: boolean
}

export interface UserList {
  ok: boolean
  users: UserRecord[]
}

export interface CreatedUser {
  ok: boolean
  user?: UserRecord
  password?: string
  space?: SpaceSummary
  message?: string
}

export interface BasicResult {
  ok: boolean
  message?: string
}

/** 本地嵌入模型目录项（与后端 local_embed.CATALOG 对齐）。 */
export interface EmbeddingModel {
  id: string
  name: string
  dims: number
  contextTokens: number
  pooling: 'cls' | 'mean'
  tags: string[]
  description: string
  bytes: number
  installed: boolean
  active: boolean
  download?: { state: 'idle' | 'downloading' | 'done' | 'error'; done: number; total: number; message?: string }
}

export interface EmbeddingStatus {
  ok: boolean
  enabled: boolean
  provider: 'local' | 'remote'
  model: string
  dims?: number | null
  ready: boolean
  reason: string
  modelDir: string
  mirror: string
  models: EmbeddingModel[]
}

export interface ProbeResult {
  ok: boolean
  message?: string
  model?: string
  dimensions?: number
  ms?: number
  dataDir?: string
  writable?: boolean
}

// ---- 空间 / 成员 / 密钥 ----

export interface SpaceSummary {
  id: string
  name: string
  ownerUserId: string
  ownerName?: string
  status: string
  storageMode: string
  storagePath: string
  role?: string | null
  memoryAccess?: string | null
  createdAt?: string
  updatedAt?: string
  trashedAt?: string | null
  trashedFrom?: string | null
  trashedTo?: string | null
  settings?: Record<string, unknown>
}

export interface SpaceStats {
  entries: number
  bytes: number
  files: number
  members: number
  perType?: Record<string, number>
  lastUpdated?: string | null
  captures?: { lines: number; files: number }
}

export interface SpaceDetail extends SpaceSummary {
  canWrite: boolean
  canManage: boolean
  spaceDir: string
  stats?: SpaceStats
  members?: number
}

export interface SpaceList {
  ok: boolean
  view: string
  spaces: SpaceSummary[]
}

export interface MemberRecord {
  userId: string
  spaceId: string
  name: string
  nickname?: string
  role: string
  memoryAccess: string
  joinedAt?: string
  invitedBy?: string | null
  userRole?: string
  disabled?: boolean
}

export interface CaptureMessage {
  role: string
  content: string
  time?: string | number | null
  id?: string
  seq?: number
  chars?: number
  truncated?: boolean
  sha256?: string
}

export interface CaptureAgent {
  id?: string
  name?: string
  preset?: string
  kind?: string
  origin?: string | null
  parentSessionId?: string | null
  delegationDepth?: number
  source?: string
}

export interface CaptureTurnMeta {
  startedAt?: string
  endedAt?: string
  durationMs?: number
  steps?: number
  reason?: string
  interrupted?: boolean
  usage?: Record<string, number>
}

export interface CaptureStats {
  messages?: number
  chars?: number
  estimatedTokens?: number
  redacted?: Record<string, number>
}

export interface CaptureEntry {
  user: string
  day: string
  sessionId?: string | null
  turn?: number | null
  title?: string
  cwd?: string
  pwd?: string
  projectId?: string
  source?: string
  receivedAt?: string | null
  occurredAt?: string | null
  serverId?: string
  agent?: CaptureAgent | null
  session?: Record<string, unknown>
  client?: Record<string, unknown>
  model?: Record<string, unknown>
  turnMeta?: CaptureTurnMeta
  stats?: CaptureStats
  metadata?: Record<string, unknown>
  path?: string
  redacted?: string[]
  messages: CaptureMessage[]
}

export interface SpaceBackup {
  name: string
  createdAt: string
  files: number
  bytes: number
}

export interface KeyGrant {
  spaceId: string
  spaceName?: string | null
  permission: 'read' | 'write'
  role?: string | null
  effectiveMemoryAccess?: string | null
  spaceStatus?: string | null
}

export interface ApiKeyRecord {
  id: string
  name: string
  ownerUserId: string
  ownerName?: string | null
  hint: string
  status: string
  createdAt: string
  lastUsedAt?: string | null
  expiresAt?: string | null
  revokedAt?: string | null
  grants: KeyGrant[]
  canReveal: boolean
}

export interface KeyList {
  ok: boolean
  view: string
  keys: ApiKeyRecord[]
}

export interface CreatedKey {
  ok: boolean
  token: string
  key: ApiKeyRecord
}

export interface RuleFile {
  name: string
  file: string
  bytes: number
  sha256: string
  updatedAt: string
}

export interface RuleDetail {
  name: string
  content: string
  sha256: string
  updatedAt: string
  canEdit?: boolean
}

export interface SoulInfo {
  exists: boolean
  layer: string
  content: string
  updated: string | null
  charCount: number
}

export interface SoulDetail {
  ok: boolean
  soul: SoulInfo
  layer: string
  targetUserId: string
  canEdit: boolean
}

export interface SoulSaveResult {
  ok: boolean
  mode: string
  layer: string
  targetUserId: string
  soul: SoulInfo
  exists?: boolean
  charCount?: number
  updated?: string | null
  merged?: boolean
  model?: string | null
  message?: string
}

export interface SoulVersion {
  name: string
  updatedAt: string
  bytes: number
}

export interface SoulHistory {
  ok: boolean
  versions: SoulVersion[]
  layer: string
  targetUserId: string
  canEdit: boolean
}

export interface SoulVersionDetail {
  ok: boolean
  version: SoulVersion & { content: string }
  layer: string
  targetUserId: string
  canEdit: boolean
}

export interface SoulRollbackResult extends SoulSaveResult {
  version: string
}

export interface CurrentSpaceInfo {
  ok: boolean
  space: {
    userId: string
    name: string
    spaceId: string
    spaceName?: string | null
    role: string
    memoryAccess: string
    canWrite: boolean
    isSystemAdmin: boolean
  }
  spaceId: string
  spaceDir: string
}

export interface TrashList {
  ok: boolean
  spaces: SpaceSummary[]
  trash: { enabled: boolean; path: string; retentionDays: number; autoPurge: boolean }
}

export interface MeInfo {
  ok: boolean
  user: AdminUser
  isSystemAdmin: boolean
  spaces: SpaceSummary[]
  keyCount: number
}

export interface DistillDraft {
  uri: string
  title: string
  type: string
  reviewStatus: string
  sources: string[]
  distilledAt?: string | null
  rulesVersion?: string | null
  author?: string | null
  authorName?: string | null
}

export interface DistillDraftList {
  ok: boolean
  drafts: DistillDraft[]
  autoPublished: string[]
  autoPublishHours: number
}

export interface AuditEvent {
  id: number
  ts: string
  actorKind: string
  actorUserId?: string | null
  apiKeyId?: string | null
  spaceId?: string | null
  action: string
  target?: string | null
  detail?: Record<string, unknown> | null
  requestId?: string | null
}

export interface AuditList {
  ok: boolean
  events: AuditEvent[]
}

export interface ModelProvider {
  id: string
  name: string
  enabled: boolean
  type?: 'local' | 'remote'
  model: string
  modelDir?: string
  baseURL?: string
  apiKey?: string
  apiKeyEnv?: string
  hasApiKey?: boolean
  dim?: number
  maxTokens?: number
  /** LLM 请求参数覆盖：与默认请求体合并，同名键覆盖（messages/stream 禁止）。 */
  params?: Record<string, unknown> | null
}

export interface ProviderSet {
  embedding: ModelProvider[]
  llm: ModelProvider[]
}

export interface ProviderDefaults {
  embedding: string
  llm: string
  agent?: string
}

export interface SpaceProviderState {
  ok: boolean
  available: ProviderSet
  all: ProviderSet
  active: { embedding: string; llm: string }
  policy: { embedding?: string[]; llm?: string[] }
  defaults: ProviderDefaults
  canManagePolicy: boolean
  canSelect: boolean
}

// ---- 运行观测 ----

export interface LlmCallRow {
  id: number
  ts: string
  scope?: string | null
  spaceId?: string | null
  model?: string | null
  endpoint?: string | null
  status: 'ok' | 'error'
  httpStatus?: number | null
  durationMs: number
  promptChars?: number | null
  outputChars?: number | null
  params?: Record<string, unknown> | null
  error?: string | null
  hasPayload?: boolean
  promptTokens?: number | null
  completionTokens?: number | null
}

export interface LlmCallDetail {
  ok: boolean
  call: LlmCallRow & {
    request?: unknown
    response?: unknown
  }
}

export interface EmbedCallRow {
  id: number
  ts: string
  scope?: string | null
  spaceId?: string | null
  kind?: string | null
  model?: string | null
  status: 'ok' | 'error'
  durationMs: number
  inputs?: number | null
  chars?: number | null
  dims?: number | null
  error?: string | null
  hasPayload?: boolean
}

export interface EmbedCallDetail {
  ok: boolean
  call: EmbedCallRow & {
    request?: unknown
    response?: unknown
  }
}

export interface CallStats {
  total: number
  errors: number
  avgMs: number
  lastTs?: string | null
}

export interface ObservabilitySummary {
  ok: boolean
  generatedAt: string
  windowHours: number
  llm: CallStats
  embed: CallStats
  inflight: Record<string, number>
}

export interface SchedulerState {
  enabled: boolean
  intervalSeconds: number
  startedAt?: string | null
  lastTick?: string | null
  lastError?: string | null
}

export interface QueueSpaceRow {
  spaceId: string
  name?: string | null
  distillEnabled: boolean
  schedule?: string | null
  autoPublishHours: number
  lastRun?: string | null
  nextRun?: string | null
  pendingDrafts: number
  unpublishedDrafts: number
  oldestDraftAt?: string | null
}

export interface DownloadItem {
  modelId: string
  state: string
  done: number
  total: number
  message: string
}

export interface ObservabilityQueues {
  ok: boolean
  generatedAt: string
  scheduler: SchedulerState
  inflight: Record<string, number>
  spaces: QueueSpaceRow[]
  downloads: DownloadItem[]
}

// ---- 技能 ----

export interface SkillSummary {
  name: string
  layer: 'self' | 'space'
  ownerUserId?: string | null
  title: string
  description: string
  tags: string[]
  status: 'draft' | 'in_review' | 'published' | 'rejected' | 'archived'
  currentVersion: number
  latestVersion: number
  draftVersion: number
  evidenceCount: number
  sessionCount: number
  confidence?: number | null
  createdAt?: string | null
  updatedAt?: string | null
  canManage?: boolean
  canForceArchive?: boolean
}

export interface SkillListResult {
  ok: boolean
  spaceId?: string
  skills: SkillSummary[]
  total: number
  pendingReview: number
  canManage: boolean
}

export interface SkillVersion {
  version: number
  status: string
  hash?: string
  createdAt?: string | null
  updatedAt?: string | null
  publishedAt?: string | null
  archivedAt?: string | null
  rejectedAt?: string | null
  reviewedBy?: string | null
  reviewNote?: string | null
  confidence?: number | null
  rulesVersion?: string | null
  model?: string | null
  promptVersion?: string | null
  mergedFrom?: string[]
  splitFrom?: string | null
  evidenceCount?: number
}

export interface SkillUsage {
  days: number
  recalls: number
  reads: number
  lastRecallAt?: string | null
  lastReadAt?: string | null
}

export interface SkillDetailResult {
  ok: boolean
  spaceId?: string
  skill: SkillSummary
  versions: SkillVersion[]
  currentContent?: string | null
  draftContent?: string | null
  evidence: Array<{ uri: string; summary?: string; sessionId?: string; at?: string }>
  usage: SkillUsage
  stale?: boolean
  reviews: Array<{ action: string; target?: string; actor?: string; ts?: string; detail?: Record<string, unknown> }>
}

export interface SkillSettings {
  enabled: boolean
  auto: boolean
  schedule: string
  minIntervalHours: number
  selfEnabled: boolean
  selfMinIntervalHours: number
  selfMaxUsersPerRun: number
  minEvidence: number
  minDistinctSessions: number
  minConfidence: number
  maxDraftsPerRun: number
  maxEvidencePerRun: number
  model: string
}

export interface SkillSettingsResult {
  ok: boolean
  spaceId?: string
  settings: SkillSettings
  canManage: boolean
}

export interface SkillCrystallizeResult {
  ok: boolean
  spaceId?: string
  dryRun?: boolean
  created?: Array<{ name: string; version: number; title?: string }>
  updated?: Array<{ name: string; version: number }>
  submitted?: Array<{ name: string; version: number }>
  proposed?: Array<Record<string, unknown>>
  skipped?: Array<Record<string, unknown>>
  note?: string
  message?: string
}

// ---- 空间内容浏览（真实文件 / 虚拟文件 / 数据库快照） ----

export interface SpaceFileEntry {
  path: string
  size: number
  mtime: string
  symlink?: boolean
  kind?: string
  layer?: string
  author?: string | null
  authorName?: string | null
}

export interface SpaceRealFilesResult {
  ok: boolean
  spaceId: string
  scope: 'real'
  path: string
  dirs: Array<{ path: string }>
  files: SpaceFileEntry[]
  truncated: boolean
  count: number
}

export interface SpaceVirtualTarget {
  userId: string
  name?: string
  nickname?: string
  role?: string
  memoryAccess?: string
}

export interface SpaceVirtualLibrary {
  prefix: string
  layer?: string
  author?: string | null
  authorName?: string | null
  writable?: boolean
}

export interface SpaceVirtualTreeResult {
  ok: boolean
  spaceId: string
  scope: 'virtual'
  targetUser: SpaceVirtualTarget
  libraries: SpaceVirtualLibrary[]
  files: SpaceFileEntry[]
  truncated: boolean
  count: number
}

export interface SpaceFileContent {
  ok: boolean
  spaceId: string
  scope: 'real' | 'virtual'
  path: string
  size: number
  mtime: string
  binary: boolean
  truncated: boolean
  content?: string | null
  kind?: string
  layer?: string
  author?: string | null
  targetUser?: SpaceVirtualTarget
}

export interface SpaceDatabaseTable {
  name: string
  columns: string[]
  rows: Array<Record<string, unknown>>
  total: number
  truncated: boolean
}

export interface SpaceDatabaseResult {
  ok: boolean
  spaceId: string
  limit: number
  tables: SpaceDatabaseTable[]
}
