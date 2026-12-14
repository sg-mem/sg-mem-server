<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'

import {
  addMember,
  approveDistillDraft,
  createSpaceBackup,
  deleteSpace,
  fetchDistillDrafts,
  rejectDistillDraft,
  runDistill,
  fetchRule,
  fetchRules,
  fetchSoul,
  fetchSoulHistory,
  fetchSoulVersion,
  fetchSpace,
  listCaptures,
  fetchSpaceProviders,
  listMembers,
  listSpaceBackups,
  patchMember,
  patchSpace,
  removeMember,
  rollbackSoul,
  saveRule,
  saveSoul,
  saveSpaceProviderActive,
  saveSpaceProviderPolicy,
  restoreSpaceBackup,
} from '@/api'
import type {
  CaptureEntry,
  DistillDraft,
  MemberRecord,
  ModelProvider,
  RuleFile,
  SoulInfo,
  SpaceBackup,
  SoulVersion,
  SpaceDetail,
  SpaceProviderState,
} from '@/api/types'
import { useSpaceStore } from '@/stores/space'

const route = useRoute()
const router = useRouter()
const spaceStore = useSpaceStore()
const spaceId = computed(() => String(route.params.id || ''))

const space = ref<SpaceDetail | null>(null)
const members = ref<MemberRecord[]>([])
const rules = ref<RuleFile[]>([])
const drafts = ref<DistillDraft[]>([])
const autoPublishHours = ref(0)
const distillRunning = ref(false)
const loading = ref(false)
const error = ref('')
const initialTab = String(route.query.tab || 'overview')
const tab = ref(initialTab === 'danger' ? 'settings' : initialTab)

const settingsForm = reactive({
  topK: 8,
  captureEnabled: true,
  autoPublishHours: 0,
  schedule: '',
  distillModel: '',
})
const savingSettings = ref(false)

const memberDialog = ref(false)
const memberForm = reactive({ name: '', role: 'writer', memoryAccess: 'self' })
const memberSaving = ref(false)

const ruleDialog = ref(false)
const ruleName = ref('')
const ruleContent = ref('')
const ruleSaving = ref(false)

const soul = ref<SoulInfo | null>(null)
const soulLayer = ref<'self' | 'space'>('self')
const soulContent = ref('')
const soulLoading = ref(false)
const soulSaving = ref(false)
const soulCanEdit = ref(false)
const soulHistoryDialog = ref(false)
const soulHistory = ref<SoulVersion[]>([])
const soulHistoryLoading = ref(false)
const soulPreview = ref('')

const backups = ref<SpaceBackup[]>([])
const backupLoading = ref(false)
const backupCreating = ref(false)
const backupDialog = ref(false)
const backupRestoring = ref('')

const captures = ref<CaptureEntry[]>([])
const captureLoading = ref(false)
const captureError = ref('')
const captureUser = ref('')
const captureDay = ref('')

const providerState = ref<SpaceProviderState | null>(null)
const activeEmbedding = ref('')
const activeLlm = ref('')
const allowedEmbedding = ref<string[]>([])
const allowedLlm = ref<string[]>([])
const savingProviders = ref(false)

const cronPresets = [
  { label: '每天 03:00', value: '0 3 * * *' },
  { label: '每周一 09:00', value: '0 9 * * 1' },
  { label: '每月 1 日 04:00', value: '0 4 1 * *' },
  { label: '每 6 小时', value: '0 */6 * * *' },
  { label: '每 30 分钟', value: '*/30 * * * *' },
]

const cronError = computed(() => validateCron(settingsForm.schedule))
const cronDescription = computed(() => describeCron(settingsForm.schedule))

const deleteName = ref('')
const deleting = ref(false)

const canManage = computed(() => Boolean(space.value?.canManage))

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const [detail, memberRows, ruleRows, providerRows] = await Promise.all([
      fetchSpace(spaceId.value),
      listMembers(spaceId.value),
      fetchRules(spaceId.value),
      fetchSpaceProviders(spaceId.value),
    ])
    space.value = detail.space
    providerState.value = providerRows
    activeEmbedding.value = providerRows.active.embedding
    activeLlm.value = providerRows.active.llm
    allowedEmbedding.value = [...(providerRows.policy.embedding || [])]
    allowedLlm.value = [...(providerRows.policy.llm || [])]
    members.value = memberRows.members
    rules.value = ruleRows.rules
    if (detail.space.canManage) {
      try {
        const draftResult = await fetchDistillDrafts(spaceId.value)
        drafts.value = draftResult.drafts
        autoPublishHours.value = draftResult.autoPublishHours
      } catch {
        drafts.value = []
      }
    }
    const settings = (detail.space.settings ?? {}) as {
      retrieval?: { topK?: number }
      capture?: { enabled?: boolean }
      distill?: { autoPublishHours?: number; schedule?: string; model?: string }
    }
    settingsForm.topK = Number(settings.retrieval?.topK ?? 8)
    settingsForm.captureEnabled = settings.capture?.enabled !== false
    settingsForm.autoPublishHours = Number(settings.distill?.autoPublishHours ?? 0)
    settingsForm.schedule = String(settings.distill?.schedule ?? '')
    settingsForm.distillModel = String(settings.distill?.model ?? '')
    if (tab.value === 'soul') await loadSoul()
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载失败'
  } finally {
    loading.value = false
  }
}

function validateCron(expr: string): string {
  const text = expr.trim()
  if (!text) return ''
  const fields = text.split(/\s+/)
  if (fields.length !== 5) return '需要 5 段：分 时 日 月 周，例如 0 3 * * *'
  const ranges = [[0, 59], [0, 23], [1, 31], [1, 12], [0, 7]]
  const names = ['分', '时', '日', '月', '周']
  for (let i = 0; i < 5; i += 1) {
    for (const part of fields[i].split(',')) {
      const base = part.split('/')[0]
      if (base === '*' || base === '?') continue
      const bounds = base.includes('-') ? base.split('-').map(Number) : [Number(base), Number(base)]
      if (bounds.some((value) => Number.isNaN(value))) return `${names[i]}字段取值非法：${part}`
      const [low, high] = ranges[i]
      if (bounds[0] < low || bounds[1] > high || bounds[0] > bounds[1]) {
        return `${names[i]}字段范围应为 ${low}-${high}：${part}`
      }
    }
  }
  return ''
}

function describeCron(expr: string): string {
  const text = expr.trim()
  if (!text) return '留空 = 关闭定时蒸馏'
  const known: Record<string, string> = {
    '0 3 * * *': '每天 03:00',
    '0 9 * * 1': '每周一 09:00',
    '0 4 1 * *': '每月 1 日 04:00',
    '0 */6 * * *': '每 6 小时整点',
    '*/30 * * * *': '每 30 分钟',
  }
  if (known[text]) return known[text]
  const fields = text.split(/\s+/)
  if (fields.length !== 5) return '格式不正确'
  return `分 ${fields[0]} · 时 ${fields[1]} · 日 ${fields[2]} · 月 ${fields[3]} · 周 ${fields[4]}`
}

async function saveSettings(): Promise<void> {
  if (cronError.value) {
    ElMessage.warning(cronError.value)
    return
  }
  savingSettings.value = true
  try {
    const result = await patchSpace(spaceId.value, {
      settings: {
        retrieval: { topK: settingsForm.topK },
        capture: { enabled: settingsForm.captureEnabled },
        distill: {
          autoPublishHours: settingsForm.autoPublishHours,
          schedule: settingsForm.schedule,
          model: settingsForm.distillModel.trim(),
        },
      },
    })
    space.value = result.space
    ElMessage.success('空间设置已保存并生效')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    savingSettings.value = false
  }
}

async function saveProviderActive(): Promise<void> {
  savingProviders.value = true
  try {
    const result = await saveSpaceProviderActive(spaceId.value, {
      embedding: activeEmbedding.value,
      llm: activeLlm.value,
      agent: activeLlm.value,
    })
    providerState.value = result
    ElMessage.success('空间模型服务已更新')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    savingProviders.value = false
  }
}

async function saveProviderPolicy(): Promise<void> {
  savingProviders.value = true
  try {
    const result = await saveSpaceProviderPolicy(spaceId.value, {
      embedding: allowedEmbedding.value,
      llm: allowedLlm.value,
    })
    providerState.value = result
    activeEmbedding.value = result.active.embedding
    activeLlm.value = result.active.llm
    ElMessage.success('空间可用服务商已更新')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    savingProviders.value = false
  }
}

function providerName(kind: 'embedding' | 'llm', id: string): string {
  return (providerState.value?.available[kind] || []).find((item: ModelProvider) => item.id === id)?.name || id
}

async function submitMember(): Promise<void> {
  if (!memberForm.name.trim()) {
    ElMessage.warning('请输入已有用户的账号名')
    return
  }
  memberSaving.value = true
  try {
    await addMember(spaceId.value, { name: memberForm.name.trim(), role: memberForm.role, memoryAccess: memberForm.memoryAccess })
    ElMessage.success('成员已加入')
    memberDialog.value = false
    memberForm.name = ''
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '添加失败')
  } finally {
    memberSaving.value = false
  }
}

async function updateMember(member: MemberRecord, field: 'role' | 'memoryAccess'): Promise<void> {
  try {
    await patchMember(spaceId.value, member.userId, { [field]: member[field] })
    ElMessage.success('成员权限已更新')
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '更新失败')
  }
}

async function dropMember(member: MemberRecord): Promise<void> {
  try {
    await ElMessageBox.confirm(`移除成员「${member.name}」？其在该空间的所有 key 授权会被撤销。`, '移除成员', { type: 'warning' })
    await removeMember(spaceId.value, member.userId)
    ElMessage.success('成员已移除')
    await load()
  } catch (err) {
    if (err instanceof Error) ElMessage.error(err.message)
  }
}

function formatBytes(value: number): string {
  if (value >= 1024 * 1024) return `${(value / 1024 / 1024).toFixed(1)} MB`
  if (value >= 1024) return `${(value / 1024).toFixed(1)} KB`
  return `${value} B`
}

async function loadBackups(): Promise<void> {
  backupLoading.value = true
  try {
    const result = await listSpaceBackups(spaceId.value)
    backups.value = result.backups
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '读取备份失败')
  } finally {
    backupLoading.value = false
  }
}

async function createBackup(): Promise<void> {
  backupCreating.value = true
  try {
    const result = await createSpaceBackup(spaceId.value)
    ElMessage.success(`备份完成：${result.name}`)
    await loadBackups()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '备份失败')
  } finally {
    backupCreating.value = false
  }
}

async function restoreBackup(row: SpaceBackup): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `用备份「${row.name}」覆盖当前空间？恢复前会自动再做一次安全备份。`,
      '恢复备份',
      { type: 'warning' },
    )
    backupRestoring.value = row.name
    const result = await restoreSpaceBackup(spaceId.value, row.name)
    ElMessage.success(`已恢复；安全备份：${result.safetyBackup}`)
    backupDialog.value = false
    await load()
    await loadBackups()
  } catch (err) {
    if (err instanceof Error) ElMessage.error(err.message)
  } finally {
    backupRestoring.value = ''
  }
}

async function openBackups(): Promise<void> {
  backupDialog.value = true
  await loadBackups()
}

async function loadCaptures(): Promise<void> {
  if (!spaceId.value) return
  captureLoading.value = true
  captureError.value = ''
  try {
    const result = await listCaptures(spaceId.value, {
      user: captureUser.value || undefined,
      day: captureDay.value || undefined,
      limit: 50,
    })
    captures.value = result.entries
  } catch (err) {
    captureError.value = err instanceof Error ? err.message : '加载捕获记录失败'
    captures.value = []
  } finally {
    captureLoading.value = false
  }
}

function memberLabel(userId: string): string {
  return members.value.find((member) => member.userId === userId)?.name || userId
}

async function loadSoul(): Promise<void> {
  soulLoading.value = true
  try {
    const result = await fetchSoul(spaceId.value, soulLayer.value)
    soul.value = result.soul
    soulContent.value = result.soul.content
    soulCanEdit.value = result.canEdit
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '读取人物画像失败')
  } finally {
    soulLoading.value = false
  }
}

async function saveSoulContent(mode: 'replace' | 'merge'): Promise<void> {
  if (mode === 'replace' && !soulContent.value.trim() && soul.value?.exists) {
    try {
      await ElMessageBox.confirm('清空后 recall 将不再返回画像，确定？', '清空人物画像', { type: 'warning' })
    } catch {
      return
    }
  }
  soulSaving.value = true
  try {
    const result = await saveSoul(spaceId.value, {
      content: soulContent.value,
      layer: soulLayer.value,
      mode,
      expectedUpdated: soul.value?.updated ?? null,
    })
    soul.value = result.soul
    soulContent.value = result.soul.content
    ElMessage.success(mode === 'merge' ? '已由服务器 agent 合并' : '人物画像已保存')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
    // 并发冲突（409）时刷新，避免继续拿旧版本覆盖。
    if (err instanceof Error && err.message.includes('已被更新')) await loadSoul()
  } finally {
    soulSaving.value = false
  }
}

async function openSoulHistory(): Promise<void> {
  soulHistoryLoading.value = true
  soulPreview.value = ''
  try {
    const result = await fetchSoulHistory(spaceId.value, soulLayer.value)
    soulHistory.value = result.versions
    soulHistoryDialog.value = true
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '读取历史版本失败')
  } finally {
    soulHistoryLoading.value = false
  }
}

async function previewSoulVersion(row: SoulVersion): Promise<void> {
  try {
    const result = await fetchSoulVersion(spaceId.value, row.name, soulLayer.value)
    soulPreview.value = result.version.content
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '读取版本失败')
  }
}

async function restoreSoulVersion(row: SoulVersion): Promise<void> {
  try {
    await ElMessageBox.confirm(`回滚到 ${row.updatedAt} 的版本？当前版本会进入历史。`, '回滚画像', {
      type: 'warning',
    })
    const result = await rollbackSoul(spaceId.value, {
      name: row.name,
      layer: soulLayer.value,
      expectedUpdated: soul.value?.updated ?? null,
    })
    soul.value = result.soul
    soulContent.value = result.soul.content
    soulHistoryDialog.value = false
    ElMessage.success('已回滚到历史版本')
  } catch (err) {
    if (err instanceof Error) ElMessage.error(err.message)
  }
}

async function clearSoul(): Promise<void> {
  try {
    await ElMessageBox.confirm('清空人物画像？recall 将不再返回画像。', '清空人物画像', { type: 'warning' })
  } catch {
    return
  }
  soulContent.value = ''
  await saveSoulContent('replace')
}

async function triggerDistill(): Promise<void> {
  distillRunning.value = true
  try {
    const result = await runDistill(spaceId.value)
    if (result.ok) {
      ElMessage.success(`蒸馏完成：${result.drafts.length} 条待审批`)
    } else {
      ElMessage.warning(result.note || '没有产出草稿（检查 LLM 配置或空间内容）')
    }
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '蒸馏失败')
  } finally {
    distillRunning.value = false
  }
}

async function approveDraft(draft: DistillDraft): Promise<void> {
  try {
    await approveDistillDraft(spaceId.value, draft.uri)
    ElMessage.success('已发布到公共区')
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '审批失败')
  }
}

async function rejectDraft(draft: DistillDraft): Promise<void> {
  try {
    const { value } = await ElMessageBox.prompt('驳回原因（必填）', '驳回草稿', {
      inputValidator: (value: string) => Boolean(value.trim()) || '必须填写原因',
    })
    await rejectDistillDraft(spaceId.value, draft.uri, value.trim())
    ElMessage.success('已驳回')
    await load()
  } catch (err) {
    if (err instanceof Error) ElMessage.error(err.message)
  }
}

async function editRule(rule: RuleFile): Promise<void> {
  ruleName.value = rule.name
  try {
    const detail = await fetchRule(spaceId.value, rule.name)
    ruleContent.value = detail.rule.content
    ruleDialog.value = true
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '读取规则失败')
  }
}

async function submitRule(): Promise<void> {
  ruleSaving.value = true
  try {
    await saveRule(spaceId.value, ruleName.value, ruleContent.value)
    ruleDialog.value = false
    ElMessage.success('规则已保存')
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    ruleSaving.value = false
  }
}

async function removeSpace(): Promise<void> {
  if (!space.value) return
  if (deleteName.value !== space.value.name) {
    ElMessage.warning('请输入完整空间名以确认')
    return
  }
  deleting.value = true
  try {
    await deleteSpace(spaceId.value, deleteName.value)
    ElMessage.success('空间已移入回收站')
    await spaceStore.refresh()
    await router.replace({ name: 'spaces' })
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '删除失败')
  } finally {
    deleting.value = false
  }
}

watch(
  () => route.query.tab,
  (value) => {
    const raw = String(value || 'overview')
    const next = raw === 'danger' ? 'settings' : raw
    if (next !== tab.value) tab.value = next
    if (raw === 'danger') void router.replace({ query: { ...route.query, tab: 'settings' } })
  },
)

watch(tab, (value) => {
  if (String(route.query.tab || 'overview') !== value) {
    void router.replace({ query: { ...route.query, tab: value } })
  }
  if (value === 'soul' && space.value) void loadSoul()
  if (value === 'captures' && space.value) void loadCaptures()
  if (value === 'settings' && space.value) void loadBackups()
})

watch(spaceId, async (id) => {
  if (!id) return
  if (spaceStore.currentId !== id) spaceStore.select(id)
  await load()
  if (tab.value === 'captures') void loadCaptures()
  if (tab.value === 'settings') void loadBackups()
})

onMounted(async () => {
  if (spaceId.value && spaceStore.currentId !== spaceId.value) {
    spaceStore.select(spaceId.value)
  }
  await load()
  if (tab.value === 'captures') void loadCaptures()
  if (tab.value === 'settings') void loadBackups()
})
</script>

<template>
  <div v-loading="loading" class="page">
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />

    <div v-if="space" class="page-head">
      <div>
        <h2>{{ space.name }}</h2>
        <p class="muted">
          我的角色：{{ space.role }} · 记忆范围：{{ space.memoryAccess }} ·
          存储：{{ space.storagePath }}
        </p>
      </div>
      <div>
        <el-button @click="spaceStore.select(space.id); ElMessage.success('已设为当前空间')">
          设为当前
        </el-button>
      </div>
    </div>

    <el-tabs v-if="space" v-model="tab">
      <el-tab-pane label="概览" name="overview">
        <el-descriptions :column="3" border>
          <el-descriptions-item label="条目">{{ space.stats?.entries ?? 0 }}</el-descriptions-item>
          <el-descriptions-item label="成员">{{ space.stats?.members ?? 0 }}</el-descriptions-item>
          <el-descriptions-item label="文件">{{ space.stats?.files ?? 0 }}</el-descriptions-item>
          <el-descriptions-item label="字节">{{ space.stats?.bytes ?? 0 }}</el-descriptions-item>
          <el-descriptions-item label="捕获行数">{{ space.stats?.captures?.lines ?? 0 }}</el-descriptions-item>
          <el-descriptions-item label="最近写入">{{ space.stats?.lastUpdated ?? '-' }}</el-descriptions-item>
        </el-descriptions>
        <el-alert
          class="hint"
          type="info"
          :closable="false"
          title="空间内部按 user/<成员>/（个人层）与 public/（共享层）组织；个人层默认只对本人可见。"
        />
      </el-tab-pane>

      <el-tab-pane label="人物画像" name="soul">
        <el-alert
          type="info"
          :closable="false"
          title="人物画像 = 性格/语气/价值观，不是记忆；recall 会作为独立 soul 字段返回，不参与检索。"
        />
        <div class="toolbar-row">
          <el-radio-group v-model="soulLayer" @change="loadSoul">
            <el-radio value="self">个人画像</el-radio>
            <el-radio value="space">团队画像</el-radio>
          </el-radio-group>
          <span class="muted">
            更新：{{ soul?.updated || '还没写过' }} · {{ soul?.charCount ?? 0 }} 字符
          </span>
        </div>
        <el-input
          v-model="soulContent"
          type="textarea"
          :rows="16"
          :disabled="!soulCanEdit || soulLoading"
          placeholder="例如：语气直接，先给结论；不确定时直说；不替用户做不可逆决定。"
        />
        <div class="toolbar-row">
          <el-button
            type="primary" :disabled="!soulCanEdit || soulLoading" :loading="soulSaving"
            @click="saveSoulContent('replace')"
          >
            保存（直接覆盖）
          </el-button>
          <el-button
            :disabled="!soulCanEdit || soulLoading || !soulContent.trim()" :loading="soulSaving"
            @click="saveSoulContent('merge')"
          >
            提交 agent 合并
          </el-button>
          <el-button :disabled="soulLoading" @click="openSoulHistory">历史版本</el-button>
          <el-button text type="danger" :disabled="!soulCanEdit || !soul?.exists" @click="clearSoul">
            清空
          </el-button>
          <span v-if="!soulCanEdit" class="muted">只读：团队画像仅 owner/admin 可编辑</span>
        </div>
      </el-tab-pane>

      <el-tab-pane label="成员" name="members">
        <div class="toolbar-row">
          <el-button v-if="canManage" type="primary" @click="memberDialog = true">添加成员</el-button>
        </div>
        <el-table :data="members">
          <el-table-column prop="name" label="成员" min-width="140" />
          <el-table-column label="角色" width="150">
            <template #default="{ row }">
              <el-select
                v-if="canManage && row.role !== 'owner'"
                v-model="row.role"
                size="small"
                @change="updateMember(row, 'role')"
              >
                <el-option label="admin" value="admin" />
                <el-option label="writer" value="writer" />
                <el-option label="reader" value="reader" />
              </el-select>
              <span v-else>{{ row.role }}</span>
            </template>
          </el-table-column>
          <el-table-column label="记忆范围" width="150">
            <template #default="{ row }">
              <el-select
                v-if="canManage && !['owner', 'admin'].includes(row.role)"
                v-model="row.memoryAccess"
                size="small"
                @change="updateMember(row, 'memoryAccess')"
              >
                <el-option label="self（自己 + 公共）" value="self" />
                <el-option label="all（+ 他人个人层只读）" value="all" />
              </el-select>
              <span v-else>{{ row.memoryAccess }}</span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="110">
            <template #default="{ row }">
              <el-button
                v-if="canManage && row.role !== 'owner'"
                text
                type="danger"
                @click="dropMember(row)"
              >
                移除
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane label="设置" name="settings" :disabled="!canManage">
        <el-form label-position="top" style="max-width: 520px">
          <el-form-item label="检索条数 topK">
            <el-input-number v-model="settingsForm.topK" :min="1" :max="50" />
          </el-form-item>
          <el-form-item label="对话捕获">
            <el-switch v-model="settingsForm.captureEnabled" />
          </el-form-item>
          <el-form-item label="蒸馏自动发布（小时，0=不自动）">
            <el-input-number v-model="settingsForm.autoPublishHours" :min="0" :max="720" />
          </el-form-item>
          <el-form-item label="蒸馏模型（空=跟随 LLM）">
            <el-input v-model="settingsForm.distillModel" placeholder="例如 Qwen4-35B-A3B" />
          </el-form-item>
          <el-form-item label="蒸馏定时（cron，空=关闭）">
            <el-input v-model="settingsForm.schedule" placeholder="例如 0 3 * * *" />
            <div class="cron-help">
              <p>
                5 段：<b>分 时 日 月 周</b>（周 0/7 = 周日）。支持 <code>*</code>、数字、
                <code>a-b</code> 范围、<code>*/n</code> 步进、逗号列表；留空关闭。
              </p>
              <p class="cron-desc">当前：{{ cronDescription }}</p>
              <p v-if="cronError" class="cron-error">{{ cronError }}</p>
              <div class="cron-presets">
                <el-button
                  v-for="preset in cronPresets" :key="preset.value" size="small" plain
                  @click="settingsForm.schedule = preset.value"
                >
                  {{ preset.label }}
                </el-button>
                <el-button size="small" text @click="settingsForm.schedule = ''">清空</el-button>
              </div>
            </div>
          </el-form-item>
          <el-button type="primary" :loading="savingSettings" @click="saveSettings">保存设置</el-button>
        </el-form>

        <el-divider />
        <div class="backup-zone">
          <div class="toolbar" style="justify-content: space-between">
            <h3>空间备份</h3>
            <div>
              <el-button :loading="backupCreating" @click="createBackup">立即备份</el-button>
              <el-button @click="openBackups">备份列表（{{ backups.length }}）</el-button>
            </div>
          </div>
          <p class="muted">
            备份保存在数据目录 backups/ 下，按空间设置保留最近若干份；恢复前会自动再做一次安全备份。
          </p>
        </div>

        <template v-if="space.role === 'owner'">
          <el-divider />
          <div class="danger-zone">
            <h3>删除空间</h3>
            <p class="muted">
              删除会把整个空间目录移入回收站，平台管理员可在保留期内恢复；key 授权不会自动恢复。
            </p>
            <el-form label-position="top" style="max-width: 420px">
              <el-form-item :label="`输入空间名「${space.name}」确认`">
                <el-input v-model="deleteName" />
              </el-form-item>
              <el-button type="danger" :loading="deleting" @click="removeSpace">删除空间</el-button>
            </el-form>
          </div>
        </template>
      </el-tab-pane>

      <el-tab-pane label="蒸馏审批" name="distill" :disabled="!canManage">
        <div class="toolbar-row">
          <el-button type="primary" :loading="distillRunning" @click="triggerDistill">
            立即蒸馏
          </el-button>
          <span class="muted">
            自动发布：{{ autoPublishHours > 0 ? `${autoPublishHours} 小时后自动发布` : '关闭' }}
          </span>
        </div>
        <el-alert
          type="info"
          :closable="false"
          title="草稿来自全体成员记忆，按空间规则生成；未审批不会进入公共检索。"
        />
        <el-table :data="drafts" class="table">
          <el-table-column prop="title" label="标题" min-width="200" />
          <el-table-column prop="type" label="类型" width="110" />
          <el-table-column prop="reviewStatus" label="状态" width="100" />
          <el-table-column label="来源" min-width="240">
            <template #default="{ row }">
              <div v-for="source in row.sources" :key="source" class="source">{{ source }}</div>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="160">
            <template #default="{ row }">
              <el-button text type="primary" @click="approveDraft(row)">发布</el-button>
              <el-button text type="danger" @click="rejectDraft(row)">驳回</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane label="模型服务" name="models">
        <el-alert
          type="info"
          :closable="false"
          title="向量 / LLM 服务商由平台管理员维护；空间只能从平台允许的范围内选择。"
        />
        <div v-if="providerState" class="model-grid">
          <el-card shadow="never">
            <template #header><b>向量服务（语义检索）</b></template>
            <el-radio-group v-if="canManage" v-model="activeEmbedding">
              <el-radio v-for="item in providerState.available.embedding" :key="item.id" :value="item.id">
                {{ item.name }}（{{ item.type }} · {{ item.model }}）
              </el-radio>
            </el-radio-group>
            <p v-else class="muted">当前：{{ providerName('embedding', activeEmbedding) }}</p>
            <el-empty v-if="!providerState.available.embedding.length" description="平台还没有为该空间配置可用向量服务" />
            <el-button
              v-if="canManage" type="primary" :loading="savingProviders" style="margin-top: 12px"
              @click="saveProviderActive"
            >
              保存选择
            </el-button>
          </el-card>

          <el-card shadow="never">
            <template #header><b>LLM 服务（蒸馏 / Agent）</b></template>
            <el-radio-group v-if="canManage" v-model="activeLlm">
              <el-radio v-for="item in providerState.available.llm" :key="item.id" :value="item.id">
                {{ item.name }}（{{ item.model }}）
              </el-radio>
            </el-radio-group>
            <p v-else class="muted">当前：{{ providerName('llm', activeLlm) }}</p>
            <el-empty v-if="!providerState.available.llm.length" description="平台还没有为该空间配置可用 LLM 服务" />
          </el-card>
        </div>

        <el-card v-if="providerState?.canManagePolicy" shadow="never" style="margin-top: 16px">
          <template #header><b>平台允许的服务商（系统管理员）</b></template>
          <p class="muted">不勾选 = 允许全部已启用服务商；勾选后该空间只能使用所选服务商。</p>
          <div class="policy-row">
            <div>
              <div class="policy-label">向量服务</div>
              <el-checkbox-group v-model="allowedEmbedding">
                <el-checkbox v-for="item in providerState.all.embedding" :key="item.id" :value="item.id">
                  {{ item.name }}
                </el-checkbox>
              </el-checkbox-group>
            </div>
            <div>
              <div class="policy-label">LLM 服务</div>
              <el-checkbox-group v-model="allowedLlm">
                <el-checkbox v-for="item in providerState.all.llm" :key="item.id" :value="item.id">
                  {{ item.name }}
                </el-checkbox>
              </el-checkbox-group>
            </div>
          </div>
          <el-button
            type="primary" :loading="savingProviders" style="margin-top: 12px"
            @click="saveProviderPolicy"
          >
            保存可用范围
          </el-button>
        </el-card>
      </el-tab-pane>

      <el-tab-pane label="空间规则" name="rules">
        <el-table :data="rules">
          <el-table-column prop="name" label="规则" width="160" />
          <el-table-column prop="bytes" label="字节" width="100" />
          <el-table-column prop="sha256" label="版本（sha256）" min-width="220" />
          <el-table-column prop="updatedAt" label="更新时间" min-width="180" />
          <el-table-column label="操作" width="100">
            <template #default="{ row }">
              <el-button v-if="canManage" text type="primary" @click="editRule(row)">编辑</el-button>
              <span v-else class="muted">只读</span>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane label="对话捕获" name="captures">
        <div class="toolbar" style="margin-bottom: 12px">
          <el-select
            v-model="captureUser"
            placeholder="全部成员"
            clearable
            style="width: 180px"
            @change="loadCaptures"
          >
            <el-option
              v-for="member in members"
              :key="member.userId"
              :label="member.name || member.userId"
              :value="member.userId"
            />
          </el-select>
          <el-date-picker
            v-model="captureDay"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="按日期"
            clearable
            style="width: 170px"
            @change="loadCaptures"
          />
          <el-button :loading="captureLoading" @click="loadCaptures">刷新</el-button>
          <span class="muted">共 {{ captures.length }} 条（最近 50 条）</span>
        </div>
        <el-alert v-if="captureError" type="error" :closable="false" :title="captureError" />
        <el-empty
          v-else-if="!captureLoading && captures.length === 0"
          description="没有捕获记录（客户端上报后出现在这里）"
        />
        <div v-else class="list">
          <div
            v-for="(entry, index) in captures"
            :key="`${entry.user}-${entry.day}-${entry.sessionId}-${index}`"
            class="item-card"
          >
            <h3>{{ entry.title || entry.sessionId || '未命名会话' }}</h3>
            <div class="meta">
              {{ memberLabel(entry.user) }} · {{ entry.day }} ·
              turn {{ entry.turn ?? '-' }} · {{ entry.cwd || '-' }}
            </div>
            <div class="capture-messages">
              <div v-for="(message, msgIndex) in entry.messages" :key="msgIndex">
                <span class="capture-role">{{ message.role === 'assistant' ? 'AI' : message.role }}</span>
                <pre class="block capture-content">{{ message.content }}</pre>
              </div>
            </div>
            <div v-if="entry.redacted?.length" class="muted">
              已脱敏：{{ entry.redacted.join('、') }}
            </div>
          </div>
        </div>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="backupDialog" title="空间备份" width="700px">
      <el-table v-loading="backupLoading" :data="backups">
        <el-table-column prop="name" label="备份" min-width="160" />
        <el-table-column prop="createdAt" label="时间" min-width="180" />
        <el-table-column prop="files" label="文件" width="80" />
        <el-table-column label="大小" width="100">
          <template #default="{ row }">{{ formatBytes(row.bytes) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="100">
          <template #default="{ row }">
            <el-button
              text
              type="danger"
              :loading="backupRestoring === row.name"
              @click="restoreBackup(row)"
            >
              恢复
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!backupLoading && backups.length === 0" description="还没有备份" />
    </el-dialog>

    <el-dialog v-model="soulHistoryDialog" title="人物画像历史" width="760px">
      <el-table v-loading="soulHistoryLoading" :data="soulHistory">
        <el-table-column prop="name" label="版本" min-width="220" />
        <el-table-column prop="updatedAt" label="时间" min-width="180" />
        <el-table-column prop="bytes" label="字节" width="90" />
        <el-table-column label="操作" width="150">
          <template #default="{ row }">
            <el-button text type="primary" @click="previewSoulVersion(row)">查看</el-button>
            <el-button v-if="soulCanEdit" text type="danger" @click="restoreSoulVersion(row)">
              回滚
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!soulHistoryLoading && !soulHistory.length" description="还没有历史版本" />
      <el-input
        v-if="soulPreview"
        v-model="soulPreview"
        type="textarea"
        :rows="10"
        readonly
        style="margin-top: 12px"
      />
      <template #footer>
        <el-button @click="soulHistoryDialog = false">关闭</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="memberDialog" title="添加成员" width="440px">
      <el-form label-position="top">
        <el-form-item label="账号名（已存在用户）">
          <el-input v-model="memberForm.name" />
        </el-form-item>
        <el-form-item label="角色">
          <el-select v-model="memberForm.role">
            <el-option label="writer（读写）" value="writer" />
            <el-option label="reader（只读）" value="reader" />
            <el-option label="admin（管理 + 读写）" value="admin" />
          </el-select>
        </el-form-item>
        <el-form-item label="记忆范围">
          <el-select v-model="memberForm.memoryAccess" :disabled="['owner', 'admin'].includes(memberForm.role)">
            <el-option label="self（自己 + 公共）" value="self" />
            <el-option label="all（+ 他人个人层只读）" value="all" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="memberDialog = false">取消</el-button>
        <el-button type="primary" :loading="memberSaving" @click="submitMember">添加</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="ruleDialog" :title="`编辑规则 · ${ruleName}`" width="760px">
      <el-input v-model="ruleContent" type="textarea" :rows="22" />
      <template #footer>
        <el-button @click="ruleDialog = false">取消</el-button>
        <el-button type="primary" :loading="ruleSaving" @click="submitRule">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.capture-messages {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.capture-role {
  display: inline-block;
  margin-bottom: 4px;
  font-size: 11px;
  color: var(--sgm-muted);
}

.capture-content {
  max-height: 220px;
  margin: 0;
  font-size: 12px;
}
.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 12px;
}
.page-head h2 {
  margin: 0 0 6px;
}
.hint {
  margin-top: 16px;
}
.toolbar-row {
  margin-bottom: 12px;
  display: flex;
  align-items: center;
  gap: 12px;
}
.table {
  margin-top: 12px;
}
.source {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
}
.cron-help {
  margin-top: 6px;
  padding: 10px 12px;
  background: #f8fafc;
  border: 1px solid var(--sgm-line);
  border-radius: 8px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--sgm-muted);
}
.cron-help p {
  margin: 0 0 4px;
}
.cron-help code {
  background: #eef2f7;
  padding: 0 4px;
  border-radius: 4px;
}
.cron-desc {
  color: var(--sgm-text);
}
.cron-error {
  color: #dc2626;
}
.cron-presets {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 6px;
}
.danger-zone {
  padding: 6px 0 10px;
}
.danger-zone h3 {
  margin: 0 0 6px;
  color: #b91c1c;
}
.model-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 16px;
  margin-top: 16px;
}
.model-grid :deep(.el-radio) {
  display: flex;
  margin: 6px 0;
}
.policy-row {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 16px;
}
.policy-label {
  font-weight: 600;
  margin-bottom: 6px;
}
</style>
