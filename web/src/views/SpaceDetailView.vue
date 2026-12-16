<script setup lang="ts">
import { t, SUPPORTED_LOCALES, LOCALE_LABELS } from '@/i18n'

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
  fetchSpace,
  listCaptures,
  fetchSpaceProviders,
  listMembers,
  listSpaceBackups,
  patchMember,
  patchSpace,
  removeMember,
  saveRule,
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
  SpaceBackup,
  SpaceDetail,
  SpaceProviderState,
} from '@/api/types'
import { useSpaceStore } from '@/stores/space'
import SkillsPanel from '@/components/SkillsPanel.vue'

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
if (tab.value === 'soul') void router.replace({ name: 'space-soul' })

const settingsForm = reactive({
  language: 'auto',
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
const captureServer = ref('')
const captureAgent = ref('')
const captureSession = ref('')

const providerState = ref<SpaceProviderState | null>(null)
const activeEmbedding = ref('')
const activeLlm = ref('')
const allowedEmbedding = ref<string[]>([])
const allowedLlm = ref<string[]>([])
const savingProviders = ref(false)

const cronPresets = computed(() => [
  { label: t("m.e6f7b4d2ae"), value: '0 3 * * *' },
  { label: t("m.bce3dac87e"), value: '0 9 * * 1' },
  { label: t("m.c677875192"), value: '0 4 1 * *' },
  { label: t("m.8c5b93a32d"), value: '0 */6 * * *' },
  { label: t("m.098b767d52"), value: '*/30 * * * *' },
])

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
      language?: string
      retrieval?: { topK?: number }
      capture?: { enabled?: boolean }
      distill?: { autoPublishHours?: number; schedule?: string; model?: string }
    }
    settingsForm.language = String(settings.language ?? 'auto')
    settingsForm.topK = Number(settings.retrieval?.topK ?? 8)
    settingsForm.captureEnabled = settings.capture?.enabled !== false
    settingsForm.autoPublishHours = Number(settings.distill?.autoPublishHours ?? 0)
    settingsForm.schedule = String(settings.distill?.schedule ?? '')
    settingsForm.distillModel = String(settings.distill?.model ?? '')
  } catch (err) {
    error.value = err instanceof Error ? err.message : t("m.866b795eae")
  } finally {
    loading.value = false
  }
}

function validateCron(expr: string): string {
  const text = expr.trim()
  if (!text) return ''
  const fields = text.split(/\s+/)
  if (fields.length !== 5) return t("m.8426897736")
  const ranges = [[0, 59], [0, 23], [1, 31], [1, 12], [0, 7]]
  const names = [t("m.daf783c8cd"), t("m.609b5f0a08"), t("m.3edddd85ac"), t("m.e42b99d599"), t("m.a657f46f5b")]
  for (let i = 0; i < 5; i += 1) {
    for (const part of fields[i].split(',')) {
      const base = part.split('/')[0]
      if (base === '*' || base === '?') continue
      const bounds = base.includes('-') ? base.split('-').map(Number) : [Number(base), Number(base)]
      if (bounds.some((value) => Number.isNaN(value))) return t("m.097ae5089e", { p0: names[i], p1: part })
      const [low, high] = ranges[i]
      if (bounds[0] < low || bounds[1] > high || bounds[0] > bounds[1]) {
        return t("m.f61f64cba2", { p0: names[i], p1: low, p2: high, p3: part })
      }
    }
  }
  return ''
}

function describeCron(expr: string): string {
  const text = expr.trim()
  if (!text) return t("m.db1aaa5cfb")
  const known: Record<string, string> = {
    '0 3 * * *': t("m.e6f7b4d2ae"),
    '0 9 * * 1': t("m.bce3dac87e"),
    '0 4 1 * *': t("m.c677875192"),
    '0 */6 * * *': t("m.69e1ef0d53"),
    '*/30 * * * *': t("m.098b767d52"),
  }
  if (known[text]) return known[text]
  const fields = text.split(/\s+/)
  if (fields.length !== 5) return t("m.79487138d7")
  return t("m.fd93681511", { p0: fields[0], p1: fields[1], p2: fields[2], p3: fields[3], p4: fields[4] })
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
        language: settingsForm.language,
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
    ElMessage.success(t("m.236d5a28ec"))
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.6de920b4e4"))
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
    ElMessage.success(t("m.9eafe63e89"))
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.6de920b4e4"))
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
    ElMessage.success(t("m.68cbfe1c4c"))
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.6de920b4e4"))
  } finally {
    savingProviders.value = false
  }
}

function providerName(kind: 'embedding' | 'llm', id: string): string {
  return (providerState.value?.available[kind] || []).find((item: ModelProvider) => item.id === id)?.name || id
}

async function submitMember(): Promise<void> {
  if (!memberForm.name.trim()) {
    ElMessage.warning(t("m.35f1a574ba"))
    return
  }
  memberSaving.value = true
  try {
    await addMember(spaceId.value, { name: memberForm.name.trim(), role: memberForm.role, memoryAccess: memberForm.memoryAccess })
    ElMessage.success(t("m.76559d664f"))
    memberDialog.value = false
    memberForm.name = ''
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.6452a05591"))
  } finally {
    memberSaving.value = false
  }
}

async function updateMember(member: MemberRecord, field: 'role' | 'memoryAccess'): Promise<void> {
  try {
    await patchMember(spaceId.value, member.userId, { [field]: member[field] })
    ElMessage.success(t("m.9478ac5458"))
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.930442e2f4"))
  }
}

async function dropMember(member: MemberRecord): Promise<void> {
  try {
    await ElMessageBox.confirm(t("m.012987a9d4", { p0: member.nickname || member.name }), t("m.876984970a"), { type: 'warning' })
    await removeMember(spaceId.value, member.userId)
    ElMessage.success(t("m.0b702c05ac"))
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
    ElMessage.error(err instanceof Error ? err.message : t("m.163be48bea"))
  } finally {
    backupLoading.value = false
  }
}

async function createBackup(): Promise<void> {
  backupCreating.value = true
  try {
    const result = await createSpaceBackup(spaceId.value)
    ElMessage.success(t("m.3b36c5a3d8", { p0: result.name }))
    await loadBackups()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.6af9178435"))
  } finally {
    backupCreating.value = false
  }
}

async function restoreBackup(row: SpaceBackup): Promise<void> {
  try {
    await ElMessageBox.confirm(
      t("m.e0fd22c32c", { p0: row.name }),
      t("m.554d4999a7"),
      { type: 'warning' },
    )
    backupRestoring.value = row.name
    const result = await restoreSpaceBackup(spaceId.value, row.name)
    ElMessage.success(t("m.933e3b58ff", { p0: result.safetyBackup }))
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
      server: captureServer.value || undefined,
      agent: captureAgent.value || undefined,
      sessionId: captureSession.value || undefined,
      limit: 50,
    })
    captures.value = result.entries
  } catch (err) {
    captureError.value = err instanceof Error ? err.message : t("m.08b535421b")
    captures.value = []
  } finally {
    captureLoading.value = false
  }
}

function memberLabel(userId: string): string {
  return members.value.find((member) => member.userId === userId)?.name || userId
}

async function triggerDistill(): Promise<void> {
  distillRunning.value = true
  try {
    const result = await runDistill(spaceId.value)
    if (result.ok) {
      ElMessage.success(t("m.7c25948064", { p0: result.drafts.length }))
    } else {
      ElMessage.warning(result.note || t("m.ce73f8196d"))
    }
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.baec20c1f2"))
  } finally {
    distillRunning.value = false
  }
}

async function approveDraft(draft: DistillDraft): Promise<void> {
  try {
    await approveDistillDraft(spaceId.value, draft.uri)
    ElMessage.success(t("m.798af4d189"))
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.9a27ff11a6"))
  }
}

async function rejectDraft(draft: DistillDraft): Promise<void> {
  try {
    const { value } = await ElMessageBox.prompt(t("m.00a1905f53"), t("m.b5e2574ccf"), {
      inputValidator: (value: string) => Boolean(value.trim()) || t("m.2ae2b0ad08"),
    })
    await rejectDistillDraft(spaceId.value, draft.uri, value.trim())
    ElMessage.success(t("m.dbf36ddc55"))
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
    ElMessage.error(err instanceof Error ? err.message : t("m.cad35831c0"))
  }
}

async function submitRule(): Promise<void> {
  ruleSaving.value = true
  try {
    await saveRule(spaceId.value, ruleName.value, ruleContent.value)
    ruleDialog.value = false
    ElMessage.success(t("m.199f2806a2"))
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.6de920b4e4"))
  } finally {
    ruleSaving.value = false
  }
}

async function removeSpace(): Promise<void> {
  if (!space.value) return
  if (deleteName.value !== space.value.name) {
    ElMessage.warning(t("m.c3a9cc9245"))
    return
  }
  deleting.value = true
  try {
    await deleteSpace(spaceId.value, deleteName.value)
    ElMessage.success(t("m.9613ae8e2a"))
    await spaceStore.refresh()
    await router.replace({ name: 'spaces' })
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.acf0664a54"))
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
        <p class="muted"> {{ t("m.6f09e97be8", { p0: space.role, p1: space.memoryAccess, p2: space.storagePath }) }} </p>
      </div>
      <div>
        <el-button @click="spaceStore.select(space.id); ElMessage.success(t('m.577865bc2b'))"> {{ t("m.6b7f7569ac") }} </el-button>
      </div>
    </div>

    <el-tabs v-if="space" v-model="tab">
      <el-tab-pane :label="t('m.86385379cf')" name="overview">
        <el-descriptions :column="3" border>
          <el-descriptions-item :label="t('m.8fd578b58a')">{{ space.stats?.entries ?? 0 }}</el-descriptions-item>
          <el-descriptions-item :label="t('m.ab5dea2979')">{{ space.stats?.members ?? 0 }}</el-descriptions-item>
          <el-descriptions-item :label="t('m.2a0c4740f1')">{{ space.stats?.files ?? 0 }}</el-descriptions-item>
          <el-descriptions-item :label="t('m.55a8e98da9')">{{ space.stats?.bytes ?? 0 }}</el-descriptions-item>
          <el-descriptions-item :label="t('m.4499b4634a')">{{ space.stats?.captures?.lines ?? 0 }}</el-descriptions-item>
          <el-descriptions-item :label="t('m.3716c4eb56')">{{ space.stats?.lastUpdated ?? '-' }}</el-descriptions-item>
        </el-descriptions>
        <el-alert
          class="hint"
          type="info"
          :closable="false"
          :title="t('m.0d7ba3273e')"
        />
      </el-tab-pane>

      <el-tab-pane :label="t('m.ab5dea2979')" name="members">
        <div class="toolbar-row">
          <el-button v-if="canManage" type="primary" @click="memberDialog = true">{{ t("m.c3514e94cf") }}</el-button>
        </div>
        <el-table :data="members">
          <el-table-column :label="t('m.ab5dea2979')" min-width="160">
            <template #default="{ row }">
              <div>{{ row.nickname || row.name }}</div>
              <div class="muted" style="font-size: 12px">{{ row.name }}</div>
            </template>
          </el-table-column>
          <el-table-column :label="t('m.464f3d4ea3')" width="150">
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
          <el-table-column :label="t('m.995950d68d')" width="150">
            <template #default="{ row }">
              <el-select
                v-if="canManage && !['owner', 'admin'].includes(row.role)"
                v-model="row.memoryAccess"
                size="small"
                @change="updateMember(row, 'memoryAccess')"
              >
                <el-option :label="t('m.17b8dffbd8')" value="self" />
                <el-option :label="t('m.e02756ccb0')" value="all" />
              </el-select>
              <span v-else>{{ row.memoryAccess }}</span>
            </template>
          </el-table-column>
          <el-table-column :label="t('m.2b6bc0f293')" width="110">
            <template #default="{ row }">
              <el-button
                v-if="canManage && row.role !== 'owner'"
                text
                type="danger"
                @click="dropMember(row)"
              >
                {{ t("m.86048b4fea") }}
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane :label="t('m.e366ccf155')" name="settings" :disabled="!canManage">
        <el-form label-position="top" style="max-width: 520px">
          <el-form-item :label="t('m.b45d5281f9')">
            <el-select v-model="settingsForm.language" style="width: 220px">
              <el-option :label="t('m.b7dfc6aad6')" value="auto" />
              <el-option
                v-for="code in SUPPORTED_LOCALES"
                :key="code"
                :label="LOCALE_LABELS[code]"
                :value="code"
              />
            </el-select>
            <div class="cron-help">{{ t('m.74df9b2e28') }}</div>
          </el-form-item>
          <el-form-item :label="t('m.123b033f86')">
            <el-input-number v-model="settingsForm.topK" :min="1" :max="50" />
          </el-form-item>
          <el-form-item :label="t('m.ab200b13c0')">
            <el-switch v-model="settingsForm.captureEnabled" />
          </el-form-item>
          <el-form-item :label="t('m.31aeaa184a')">
            <el-input-number v-model="settingsForm.autoPublishHours" :min="0" :max="720" />
          </el-form-item>
          <el-form-item :label="t('m.2839ef161b')">
            <el-input v-model="settingsForm.distillModel" :placeholder="t('m.fae2fa35ab')" />
          </el-form-item>
          <el-form-item :label="t('m.ae48242b2b')">
            <el-input v-model="settingsForm.schedule" :placeholder="t('m.89ac6496dc')" />
            <div class="cron-help">
              <p> {{ t("m.79e3ff20d7") }}<b>{{ t("m.ae08db21ef") }}</b>{{ t("m.0c3ec989f5") }} <code>*</code>{{ t("m.a234adb951") }} <code>a-b</code> {{ t("m.fad60fb550") }}<code>*/n</code> {{ t("m.68b76c711c") }} </p>
              <p class="cron-desc">{{ t("m.5a79b10033", { p0: cronDescription }) }}</p>
              <p v-if="cronError" class="cron-error">{{ cronError }}</p>
              <div class="cron-presets">
                <el-button
                  v-for="preset in cronPresets" :key="preset.value" size="small" plain
                  @click="settingsForm.schedule = preset.value"
                >
                  {{ preset.label }}
                </el-button>
                <el-button size="small" text @click="settingsForm.schedule = ''">{{ t("m.288f0c404c") }}</el-button>
              </div>
            </div>
          </el-form-item>
          <el-button type="primary" :loading="savingSettings" @click="saveSettings">{{ t("m.4323be7239") }}</el-button>
        </el-form>

        <el-divider />
        <div class="backup-zone">
          <div class="toolbar" style="justify-content: space-between">
            <h3>{{ t("m.353e825334") }}</h3>
            <div>
              <el-button :loading="backupCreating" @click="createBackup">{{ t("m.68c4a94dc7") }}</el-button>
              <el-button @click="openBackups">{{ t("m.91dc8ddc4a", { p0: backups.length }) }}</el-button>
            </div>
          </div>
          <p class="muted"> {{ t("m.1e4f91dcaf") }} </p>
        </div>

        <template v-if="space.role === 'owner'">
          <el-divider />
          <div class="danger-zone">
            <h3>{{ t("m.999ee591e6") }}</h3>
            <p class="muted"> {{ t("m.9f313a0646") }} </p>
            <el-form label-position="top" style="max-width: 420px">
              <el-form-item :label="t('m.4c26883218', { p0: space.name })">
                <el-input v-model="deleteName" />
              </el-form-item>
              <el-button type="danger" :loading="deleting" @click="removeSpace">{{ t("m.999ee591e6") }}</el-button>
            </el-form>
          </div>
        </template>
      </el-tab-pane>

      <el-tab-pane :label="t('m.f2b2cd4805')" name="distill" :disabled="!canManage">
        <div class="toolbar-row">
          <el-button type="primary" :loading="distillRunning" @click="triggerDistill"> {{ t("m.d94f776773") }} </el-button>
          <span class="muted"> {{ t("m.86a88db0b5", { p0: autoPublishHours > 0 ? t("m.60a3b88682", { p0: autoPublishHours }) : t("m.b15d91274e") }) }} </span>
        </div>
        <el-alert
          type="info"
          :closable="false"
          :title="t('m.4475b3dd2f')"
        />
        <el-table :data="drafts" class="table">
          <el-table-column prop="title" :label="t('m.32c65d8d74')" min-width="200" />
          <el-table-column prop="type" :label="t('m.226b091218')" width="110" />
          <el-table-column prop="reviewStatus" :label="t('m.3fea7ca76c')" width="100" />
          <el-table-column :label="t('m.26ca20b161')" min-width="240">
            <template #default="{ row }">
              <div v-for="source in row.sources" :key="source" class="source">{{ source }}</div>
            </template>
          </el-table-column>
          <el-table-column :label="t('m.2b6bc0f293')" width="160">
            <template #default="{ row }">
              <el-button text type="primary" @click="approveDraft(row)">{{ t("m.83611abd5f") }}</el-button>
              <el-button text type="danger" @click="rejectDraft(row)">{{ t("m.32525478cd") }}</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane :label="t('m.699143b15a')" name="skills">
        <SkillsPanel v-if="space" :space-id="space.id" :can-manage="canManage" />
      </el-tab-pane>

      <el-tab-pane :label="t('m.36e1a22ae3')" name="models">
        <el-alert
          type="info"
          :closable="false"
          :title="t('m.b6f5e94650')"
        />
        <div v-if="providerState" class="model-grid">
          <el-card shadow="never">
            <template #header><b>{{ t("m.d88a4f8937") }}</b></template>
            <el-radio-group v-if="canManage" v-model="activeEmbedding">
              <el-radio v-for="item in providerState.available.embedding" :key="item.id" :value="item.id">
                {{ item.name }}（{{ item.type }} · {{ item.model }}）
              </el-radio>
            </el-radio-group>
            <p v-else class="muted">{{ t("m.5a79b10033", { p0: providerName('embedding', activeEmbedding) }) }}</p>
            <el-empty v-if="!providerState.available.embedding.length" :description="t('m.3304c3025d')" />
            <el-button
              v-if="canManage" type="primary" :loading="savingProviders" style="margin-top: 12px"
              @click="saveProviderActive"
            >
              {{ t("m.de5fc15024") }}
            </el-button>
          </el-card>

          <el-card shadow="never">
            <template #header><b>{{ t("m.536c02843e") }}</b></template>
            <el-radio-group v-if="canManage" v-model="activeLlm">
              <el-radio v-for="item in providerState.available.llm" :key="item.id" :value="item.id">
                {{ item.name }}（{{ item.model }}）
              </el-radio>
            </el-radio-group>
            <p v-else class="muted">{{ t("m.5a79b10033", { p0: providerName('llm', activeLlm) }) }}</p>
            <el-empty v-if="!providerState.available.llm.length" :description="t('m.3d9f139c28')" />
          </el-card>
        </div>

        <el-card v-if="providerState?.canManagePolicy" shadow="never" style="margin-top: 16px">
          <template #header><b>{{ t("m.f4b8601957") }}</b></template>
          <p class="muted">{{ t("m.645739ff53") }}</p>
          <div class="policy-row">
            <div>
              <div class="policy-label">{{ t("m.5d26e68815") }}</div>
              <el-checkbox-group v-model="allowedEmbedding">
                <el-checkbox v-for="item in providerState.all.embedding" :key="item.id" :value="item.id">
                  {{ item.name }}
                </el-checkbox>
              </el-checkbox-group>
            </div>
            <div>
              <div class="policy-label">{{ t("m.9f4dee5d11") }}</div>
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
            {{ t("m.d2547b4942") }}
          </el-button>
        </el-card>
      </el-tab-pane>

      <el-tab-pane :label="t('m.054fb09083')" name="rules">
        <el-table :data="rules">
          <el-table-column prop="name" :label="t('m.b0fae0434b')" width="160" />
          <el-table-column prop="bytes" :label="t('m.55a8e98da9')" width="100" />
          <el-table-column prop="sha256" :label="t('m.3e33415ee9')" min-width="220" />
          <el-table-column prop="updatedAt" :label="t('m.a001a226fd')" min-width="180" />
          <el-table-column :label="t('m.2b6bc0f293')" width="100">
            <template #default="{ row }">
              <el-button v-if="canManage" text type="primary" @click="editRule(row)">{{ t("m.95b351c862") }}</el-button>
              <span v-else class="muted">{{ t("m.85541bd9f7") }}</span>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane :label="t('m.ab200b13c0')" name="captures">
        <div class="toolbar" style="margin-bottom: 12px">
          <el-select
            v-model="captureUser"
            :placeholder="t('m.7c5e966708')"
            clearable
            style="width: 180px"
            @change="loadCaptures"
          >
            <el-option
              v-for="member in members"
              :key="member.userId"
              :label="member.nickname || member.name || member.userId"
              :value="member.userId"
            />
          </el-select>
          <el-date-picker
            v-model="captureDay"
            type="date"
            value-format="YYYY-MM-DD"
            :placeholder="t('m.bc74b5a8c3')"
            clearable
            style="width: 170px"
            @change="loadCaptures"
          />
          <el-input
            v-model="captureServer"
            :placeholder="t('m.7a1c2e3f4b')"
            clearable
            style="width: 150px"
            @change="loadCaptures"
          />
          <el-input
            v-model="captureAgent"
            :placeholder="t('m.7a1c2e3f4d')"
            clearable
            style="width: 150px"
            @change="loadCaptures"
          />
          <el-input
            v-model="captureSession"
            :placeholder="t('m.7a1c2e3f4e')"
            clearable
            style="width: 190px"
            @change="loadCaptures"
          />
          <el-button :loading="captureLoading" @click="loadCaptures">{{ t("m.694fc5efa9") }}</el-button>
          <span class="muted">{{ t("m.783008f0bf", { p0: captures.length }) }}</span>
        </div>
        <el-alert v-if="captureError" type="error" :closable="false" :title="captureError" />
        <el-empty
          v-else-if="!captureLoading && captures.length === 0"
          :description="t('m.79c8b5072b')"
        />
        <div v-else class="list">
          <div
            v-for="(entry, index) in captures"
            :key="`${entry.user}-${entry.day}-${entry.sessionId}-${index}`"
            class="item-card"
          >
            <h3>{{ entry.title || entry.sessionId || t("m.c33f00dc4d") }}</h3>
            <div class="meta">
              {{ memberLabel(entry.user) }} · {{ entry.day }} ·
              {{ entry.serverId || '-' }} ·
              {{ entry.agent?.name || entry.source || '-' }}
              <template v-if="entry.agent?.kind">（{{ entry.agent.kind }}）</template> ·
              turn {{ entry.turn ?? '-' }} · {{ entry.cwd || '-' }}
            </div>
            <div v-if="entry.path || entry.turnMeta?.reason || entry.stats?.estimatedTokens" class="muted">
              <template v-if="entry.turnMeta?.reason">{{ entry.turnMeta.reason }} · </template>
              <template v-if="entry.turnMeta?.durationMs !== undefined">
                {{ entry.turnMeta.durationMs }} ms ·
              </template>
              <template v-if="entry.stats?.estimatedTokens !== undefined">
                ~{{ entry.stats.estimatedTokens }} tokens ·
              </template>
              <template v-if="entry.path">{{ entry.path }}</template>
            </div>
            <div class="capture-messages">
              <div v-for="(message, msgIndex) in entry.messages" :key="msgIndex">
                <span class="capture-role">{{ message.role === 'assistant' ? 'AI' : message.role }}</span>
                <pre class="block capture-content">{{ message.content }}</pre>
              </div>
            </div>
            <div v-if="entry.redacted?.length" class="muted"> {{ t("m.ca8be7aa07", { p0: entry.redacted.join('、') }) }} </div>
          </div>
        </div>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="backupDialog" :title="t('m.353e825334')" width="700px">
      <el-table v-loading="backupLoading" :data="backups">
        <el-table-column prop="name" :label="t('m.664b37da22')" min-width="160" />
        <el-table-column prop="createdAt" :label="t('m.19fcb9eb25')" min-width="180" />
        <el-table-column prop="files" :label="t('m.2a0c4740f1')" width="80" />
        <el-table-column :label="t('m.58f9666705')" width="100">
          <template #default="{ row }">{{ formatBytes(row.bytes) }}</template>
        </el-table-column>
        <el-table-column :label="t('m.2b6bc0f293')" width="100">
          <template #default="{ row }">
            <el-button
              text
              type="danger"
              :loading="backupRestoring === row.name"
              @click="restoreBackup(row)"
            >
              {{ t("m.c7db6d4f1a") }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!backupLoading && backups.length === 0" :description="t('m.6f92fd8674')" />
    </el-dialog>

    <el-dialog v-model="memberDialog" :title="t('m.c3514e94cf')" width="440px">
      <el-form label-position="top">
        <el-form-item :label="t('m.534ca001c3')">
          <el-input v-model="memberForm.name" />
        </el-form-item>
        <el-form-item :label="t('m.464f3d4ea3')">
          <el-select v-model="memberForm.role">
            <el-option :label="t('m.ddeb3b871a')" value="writer" />
            <el-option :label="t('m.974571358a')" value="reader" />
            <el-option :label="t('m.6f5d7d9917')" value="admin" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('m.995950d68d')">
          <el-select v-model="memberForm.memoryAccess" :disabled="['owner', 'admin'].includes(memberForm.role)">
            <el-option :label="t('m.17b8dffbd8')" value="self" />
            <el-option :label="t('m.e02756ccb0')" value="all" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="memberDialog = false">{{ t("m.625fb26b4b") }}</el-button>
        <el-button type="primary" :loading="memberSaving" @click="submitMember">{{ t("m.b58c7549c0") }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="ruleDialog" :title="t('m.38a395b66e', { p0: ruleName })" width="760px">
      <el-input v-model="ruleContent" type="textarea" :rows="22" />
      <template #footer>
        <el-button @click="ruleDialog = false">{{ t("m.625fb26b4b") }}</el-button>
        <el-button type="primary" :loading="ruleSaving" @click="submitRule">{{ t("m.be5fbbe34c") }}</el-button>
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
