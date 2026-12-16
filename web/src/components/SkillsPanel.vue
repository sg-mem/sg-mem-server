<script setup lang="ts">
import { t } from '@/i18n'

import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import {
  archiveSkill,
  crystallizeSkills,
  editSkillVersion,
  exportSkill,
  fetchSkillDetail,
  fetchSkillSettings,
  fetchSkills,
  mergeSkills,
  publishSkillVersion,
  rejectSkillVersion,
  rollbackSkill,
  saveSkillSettings,
  splitSkill,
  submitSkillVersion,
} from '@/api'
import type {
  SkillDetailResult,
  SkillSettings,
  SkillSummary,
  SkillVersion,
} from '@/api/types'
import { useSessionStore } from '@/stores/session'

const props = defineProps<{ spaceId: string; canManage: boolean }>()

const session = useSessionStore()
const currentUserId = computed(() => session.user?.id || '')

const activeLayer = ref<'space' | 'self'>('space')
const loading = ref(false)
const rows = ref<SkillSummary[]>([])
const query = ref('')
const status = ref('')
const selected = ref<SkillSummary[]>([])

const detailVisible = ref(false)
const detail = ref<SkillDetailResult | null>(null)
const detailLoading = ref(false)

const editVisible = ref(false)
const editForm = reactive({ title: '', description: '', tags: '', content: '' })

const mergeVisible = ref(false)
const mergeForm = reactive({ name: '', title: '', description: '', tags: '', content: '' })

const splitVisible = ref(false)
const splitParts = ref<Array<{ name: string; title: string; description: string; content: string }>>([])

const settingsVisible = ref(false)
const settings = ref<SkillSettings | null>(null)
const settingsSaving = ref(false)

const layerLabel = computed(() => (activeLayer.value === 'space' ? t("m.1f74f33ed9") : t("m.92f14383a2")))
const isTeam = computed(() => activeLayer.value === 'space')
const canAct = computed(() => {
  const item = detail.value?.skill
  if (!item) return false
  if (item.layer === 'self') return item.ownerUserId === currentUserId.value
  return props.canManage
})
const openVersion = computed<SkillVersion | null>(() => {
  const item = detail.value?.skill
  if (!item) return null
  const version = item.draftVersion || 0
  if (!version) return null
  return detail.value?.versions.find((row) => row.version === version) || null
})
const currentVersion = computed<SkillVersion | null>(() => {
  const item = detail.value?.skill
  if (!item) return null
  return detail.value?.versions.find((row) => row.version === item.currentVersion) || null
})

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : t("m.5fa802bef5")
}

async function load(): Promise<void> {
  if (!props.spaceId) return
  loading.value = true
  try {
    const result = await fetchSkills(props.spaceId, {
      layer: activeLayer.value,
      q: query.value.trim() || undefined,
      status: status.value || undefined,
      limit: 200,
    })
    rows.value = result.skills
  } catch (error) {
    ElMessage.error(errorText(error))
  } finally {
    loading.value = false
  }
}

function statusTagType(value: string): 'success' | 'warning' | 'info' | 'danger' | 'primary' {
  if (value === 'published') return 'success'
  if (value === 'in_review') return 'warning'
  if (value === 'rejected') return 'danger'
  if (value === 'draft') return 'primary'
  return 'info'
}

async function openDetail(row: SkillSummary): Promise<void> {
  detailLoading.value = true
  detailVisible.value = true
  detail.value = null
  try {
    detail.value = await fetchSkillDetail(props.spaceId, row.layer, row.name,
      row.layer === 'self' ? row.ownerUserId || currentUserId.value : undefined)
  } catch (error) {
    ElMessage.error(errorText(error))
    detailVisible.value = false
  } finally {
    detailLoading.value = false
  }
}

async function refreshDetail(): Promise<void> {
  const item = detail.value?.skill
  if (!item) return
  detail.value = await fetchSkillDetail(props.spaceId, item.layer, item.name,
    item.layer === 'self' ? item.ownerUserId || currentUserId.value : undefined)
}

async function submit(): Promise<void> {
  const item = openVersion.value
  if (!detail.value || !item) return
  try {
    const result = await submitSkillVersion(props.spaceId, detail.value.skill.layer,
      detail.value.skill.name, item.version)
    if (result.ok) {
      ElMessage.success(t("m.792e1c4f3f"))
      await refreshDetail()
      await load()
    } else {
      ElMessage.warning((result.blocked || [result.message || t("m.9cb2a7512c")]).join('；'))
    }
  } catch (error) {
    ElMessage.error(errorText(error))
  }
}

async function publish(): Promise<void> {
  const item = openVersion.value
  if (!detail.value || !item) return
  try {
    await ElMessageBox.confirm(t("m.0b9b9e2aa0", { p0: item.version }), t("m.d0b36b073b"))
    await publishSkillVersion(props.spaceId, detail.value.skill.layer,
      detail.value.skill.name, item.version)
    ElMessage.success(t("m.dca0c13b83"))
    await refreshDetail()
    await load()
  } catch (error) {
    if (error !== 'cancel') ElMessage.error(errorText(error))
  }
}

async function reject(): Promise<void> {
  const item = openVersion.value
  if (!detail.value || !item) return
  try {
    const { value } = await ElMessageBox.prompt(t("m.6d5f184a5a"), t("m.f63061366d"), {
      inputValidator: (text: string) => (text && text.trim() ? true : t("m.56e5358cdd")),
    })
    await rejectSkillVersion(props.spaceId, detail.value.skill.layer,
      detail.value.skill.name, item.version, value)
    ElMessage.success(t("m.dbf36ddc55"))
    await refreshDetail()
    await load()
  } catch (error) {
    if (error !== 'cancel') ElMessage.error(errorText(error))
  }
}

async function archive(): Promise<void> {
  if (!detail.value || !detail.value.skill.currentVersion) return
  try {
    const { value } = await ElMessageBox.prompt(t("m.fba5a6b7a6"), t("m.9f89820185"), {
      inputValidator: (text: string) => (text && text.trim() ? true : t("m.56e5358cdd")),
    })
    await archiveSkill(props.spaceId, detail.value.skill.layer,
      detail.value.skill.name, value,
      detail.value.skill.layer === 'self'
        ? detail.value.skill.ownerUserId || currentUserId.value : undefined)
    ElMessage.success(t("m.c3ba167c87"))
    detailVisible.value = false
    await load()
  } catch (error) {
    if (error !== 'cancel') ElMessage.error(errorText(error))
  }
}

async function rollback(): Promise<void> {
  if (!detail.value) return
  try {
    const { value } = await ElMessageBox.prompt(t("m.d9c33a0ca6"), t("m.6fb8a1fc27"), {
      inputPattern: /^\d+$/,
      inputErrorMessage: t("m.7fcea10ae5"),
    })
    await rollbackSkill(props.spaceId, detail.value.skill.layer, detail.value.skill.name, {
      toVersion: Number(value), reason: t("m.41f5523053"),
    }, detail.value.skill.layer === 'self'
      ? detail.value.skill.ownerUserId || currentUserId.value : undefined)
    ElMessage.success(t("m.ef6db9e136"))
    await refreshDetail()
    await load()
  } catch (error) {
    if (error !== 'cancel') ElMessage.error(errorText(error))
  }
}

function openEdit(): void {
  if (!detail.value) return
  editForm.title = detail.value.skill.title
  editForm.description = detail.value.skill.description
  editForm.tags = (detail.value.skill.tags || []).join(', ')
  editForm.content = detail.value.draftContent || detail.value.currentContent || ''
  editVisible.value = true
}

async function saveEdit(): Promise<void> {
  const item = openVersion.value || currentVersion.value
  if (!detail.value || !item) return
  try {
    await editSkillVersion(props.spaceId, detail.value.skill.layer, detail.value.skill.name,
      item.version, {
        title: editForm.title,
        description: editForm.description,
        tags: editForm.tags.split(',').map((tag) => tag.trim()).filter(Boolean),
        content: editForm.content,
        expectedUpdated: detail.value.skill.updatedAt,
      })
    ElMessage.success(t("m.d134138b44"))
    editVisible.value = false
    await refreshDetail()
    await load()
  } catch (error) {
    ElMessage.error(errorText(error))
  }
}

function onSelectionChange(value: SkillSummary[]): void {
  selected.value = value
}

function openMerge(): void {
  if (selected.value.length < 2) {
    ElMessage.warning(t("m.99270aefcf"))
    return
  }
  mergeForm.name = ''
  mergeForm.title = t("m.efd4bddc76")
  mergeForm.description = t("m.473a90ef96")
  mergeForm.tags = ''
  mergeForm.content = ''
  mergeVisible.value = true
}

async function submitMerge(): Promise<void> {
  if (!mergeForm.name.trim() || !mergeForm.content.trim()) {
    ElMessage.warning(t("m.dfe758e316"))
    return
  }
  try {
    await mergeSkills(props.spaceId, {
      source: selected.value.map((row) => ({ layer: row.layer, name: row.name })),
      target: {
        layer: activeLayer.value,
        name: mergeForm.name.trim(),
        title: mergeForm.title,
        description: mergeForm.description,
        tags: mergeForm.tags.split(',').map((tag) => tag.trim()).filter(Boolean),
      },
      content: mergeForm.content,
      reason: t("m.1f2390c91c"),
    })
    ElMessage.success(t("m.b92c1ecf7e"))
    mergeVisible.value = false
    await load()
  } catch (error) {
    ElMessage.error(errorText(error))
  }
}

async function downloadExport(): Promise<void> {
  if (!detail.value) return
  try {
    const result = await exportSkill(props.spaceId, detail.value.skill.layer,
      detail.value.skill.name)
    const blob = new Blob([result.content], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = result.filename || `${detail.value.skill.name}-SKILL.md`
    anchor.click()
    URL.revokeObjectURL(url)
  } catch (error) {
    ElMessage.error(errorText(error))
  }
}

function openSplit(): void {
  if (!detail.value) return
  const source = detail.value.skill
  splitParts.value = [1, 2].map((index) => ({
    name: `${source.name}-${index}`,
    title: `${source.title} ${index}`,
    description: source.description,
    content: detail.value?.currentContent || detail.value?.draftContent || '',
  }))
  splitVisible.value = true
}

function addPart(): void {
  if (!detail.value) return
  const index = splitParts.value.length + 1
  splitParts.value.push({
    name: `${detail.value.skill.name}-${index}`,
    title: `${detail.value.skill.title} ${index}`,
    description: detail.value.skill.description,
    content: detail.value.currentContent || detail.value.draftContent || '',
  })
}

async function submitSplit(): Promise<void> {
  if (!detail.value) return
  try {
    await splitSkill(props.spaceId, {
      source: { layer: detail.value.skill.layer, name: detail.value.skill.name },
      parts: splitParts.value.map((part) => ({
        name: part.name.trim(),
        title: part.title,
        description: part.description,
        tags: [],
        content: part.content,
      })),
      reason: t("m.017d580fe4"),
    })
    ElMessage.success(t("m.fedee5cae2"))
    splitVisible.value = false
    detailVisible.value = false
    await load()
  } catch (error) {
    ElMessage.error(errorText(error))
  }
}

async function runCrystallize(): Promise<void> {
  const layer = activeLayer.value
  try {
    const preview = await crystallizeSkills(props.spaceId, { layer, dryRun: true })
    const proposed = preview.proposed || []
    if (proposed.length === 0) {
      ElMessage.info(preview.note || t("m.dbdf442fa0"))
      return
    }
    await ElMessageBox.confirm(
      t("m.bf4c01331b", { p0: proposed.length }) +
      proposed.map((item) => String(item.name || item.title || '')).join('、'),
      t("m.406bcc2b7b"),
    )
    const result = await crystallizeSkills(props.spaceId, { layer })
    ElMessage.success(t("m.6a80c309e6", { p0: result.created?.length || 0, p1: result.updated?.length || 0 }) +
      t("m.4aa4f09cb1", { p0: result.submitted?.length || 0 }))
    await load()
  } catch (error) {
    if (error !== 'cancel') ElMessage.error(errorText(error))
  }
}

async function openSettings(): Promise<void> {
  try {
    const result = await fetchSkillSettings(props.spaceId)
    settings.value = result.settings
    settingsVisible.value = true
  } catch (error) {
    ElMessage.error(errorText(error))
  }
}

async function saveSettings(): Promise<void> {
  if (!settings.value) return
  settingsSaving.value = true
  try {
    await saveSkillSettings(props.spaceId, { ...settings.value })
    ElMessage.success(t("m.669e3a20e8"))
    settingsVisible.value = false
  } catch (error) {
    ElMessage.error(errorText(error))
  } finally {
    settingsSaving.value = false
  }
}

watch(activeLayer, () => {
  selected.value = []
  void load()
})
watch(() => props.spaceId, () => void load())

onMounted(() => {
  void load()
})
</script>

<template>
  <div class="skills-panel">
    <el-tabs v-model="activeLayer" class="skill-layers">
      <el-tab-pane :label="t('m.1f74f33ed9')" name="space" />
      <el-tab-pane :label="t('m.92f14383a2')" name="self" />
    </el-tabs>

    <div class="toolbar">
      <el-input
        v-model="query" :placeholder="t('m.5490bdec50')" clearable style="width: 220px"
        @keyup.enter="load" @clear="load"
      />
      <el-select v-model="status" :placeholder="t('m.443483c912')" clearable style="width: 140px">
        <el-option :label="t('m.22b4334f91')" value="draft" />
        <el-option :label="t('m.5cb424765c')" value="in_review" />
        <el-option :label="t('m.dca0c13b83')" value="published" />
        <el-option :label="t('m.dbf36ddc55')" value="rejected" />
        <el-option :label="t('m.c3ba167c87')" value="archived" />
      </el-select>
      <el-button @click="load">{{ t("m.694fc5efa9") }}</el-button>
      <el-button type="primary" plain @click="runCrystallize">{{ t("m.4e6692ac3e") }}</el-button>
      <el-button v-if="canManage" @click="openSettings">{{ t("m.c91003a526") }}</el-button>
      <el-button v-if="isTeam && canManage" :disabled="selected.length < 2" @click="openMerge"> {{ t("m.a5d69adc39", { p0: selected.length }) }} </el-button>
    </div>

    <el-table
      v-loading="loading" :data="rows" border stripe style="width: 100%"
      @selection-change="onSelectionChange" @row-click="openDetail"
    >
      <el-table-column v-if="isTeam && canManage" type="selection" width="44" />
      <el-table-column prop="name" :label="t('m.d7ec2d3fea')" min-width="150" />
      <el-table-column prop="title" :label="t('m.32c65d8d74')" min-width="160" />
      <el-table-column prop="status" :label="t('m.3fea7ca76c')" width="100">
        <template #default="{ row }">
          <el-tag :type="statusTagType(row.status)">{{ row.status }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="t('m.fe2df04a16')" width="90">
        <template #default="{ row }">
          v{{ row.currentVersion || row.latestVersion }}
        </template>
      </el-table-column>
      <el-table-column prop="evidenceCount" :label="t('m.a1619f59fe')" width="70" />
      <el-table-column :label="t('m.8f3599b6a5')" width="90">
        <template #default="{ row }">
          {{ row.confidence == null ? '-' : row.confidence.toFixed(2) }}
        </template>
      </el-table-column>
      <el-table-column :label="t('m.a001a226fd')" min-width="160">
        <template #default="{ row }">{{ (row.updatedAt || '').slice(0, 19) }}</template>
      </el-table-column>
      <el-table-column :label="t('m.2b6bc0f293')" width="110" fixed="right">
        <template #default="{ row }">
          <el-button text type="primary" @click.stop="openDetail(row)">{{ t("m.f26225bde6") }}</el-button>
        </template>
      </el-table-column>
    </el-table>
    <div class="hint"> {{ t("m.a03cdbcbb6", { p0: rows.length, p1: layerLabel }) }} </div>

    <el-drawer
      v-model="detailVisible" :title="detail ? `${detail.skill.title}（${detail.skill.layer}/${detail.skill.name}）` : t('m.f6edfe555d')"
      size="720px"
    >
      <div v-loading="detailLoading">
        <template v-if="detail">
          <el-descriptions :column="3" border size="small">
            <el-descriptions-item :label="t('m.3fea7ca76c')">
              <el-tag :type="statusTagType(detail.skill.status)">{{ detail.skill.status }}</el-tag>
            </el-descriptions-item>
            <el-descriptions-item :label="t('m.6c300f0af9')">v{{ detail.skill.currentVersion || '-' }}</el-descriptions-item>
            <el-descriptions-item :label="t('m.df0421c0ed')">v{{ detail.skill.draftVersion || '-' }}</el-descriptions-item>
            <el-descriptions-item :label="t('m.a1619f59fe')">{{ detail.skill.evidenceCount }}</el-descriptions-item>
            <el-descriptions-item :label="t('m.9a834e9a3e')">{{ detail.skill.sessionCount }}</el-descriptions-item>
            <el-descriptions-item :label="t('m.8f3599b6a5')">{{ detail.skill.confidence ?? '-' }}</el-descriptions-item>
            <el-descriptions-item :label="t('m.2b70c65f1c')">{{ detail.usage.recalls }}</el-descriptions-item>
            <el-descriptions-item :label="t('m.3053718cb4')">{{ detail.usage.reads }}</el-descriptions-item>
            <el-descriptions-item :label="t('m.4e02c4ea2f')">{{ detail.usage.lastReadAt || '-' }}</el-descriptions-item>
            <el-descriptions-item :label="t('m.4457266820')">
              <el-tag v-if="detail.stale" type="warning">{{ t("m.82e76eb46e") }}</el-tag>
              <span v-else>{{ t("m.fd6e80f1e0") }}</span>
            </el-descriptions-item>
          </el-descriptions>

          <div v-if="canAct" class="actions">
            <el-button v-if="openVersion && openVersion.status === 'draft'" type="primary" @click="submit"> {{ t("m.646db08406") }} </el-button>
            <el-button v-if="openVersion && openVersion.status === 'in_review'" type="success" @click="publish"> {{ t("m.83611abd5f") }} </el-button>
            <el-button v-if="openVersion && openVersion.status === 'in_review'" type="danger" plain @click="reject"> {{ t("m.32525478cd") }} </el-button>
            <el-button v-if="openVersion" @click="openEdit">{{ t("m.e53cd8aa36") }}</el-button>
            <el-button v-if="detail.skill.currentVersion" type="warning" plain @click="archive">{{ t("m.2f51c18f49") }}</el-button>
            <el-button v-if="detail.versions.length > 1" @click="rollback">{{ t("m.d00b485b26") }}</el-button>
            <el-button @click="openSplit">{{ t("m.4de9175fb8") }}</el-button>
            <el-button @click="downloadExport">{{ t("m.02a40fc932") }}</el-button>
          </div>

          <el-tabs>
            <el-tab-pane :label="t('m.6c300f0af9')">
              <pre class="content">{{ detail.currentContent || t("m.a69dee0579") }}</pre>
            </el-tab-pane>
            <el-tab-pane :label="t('m.d6090e0ff9')">
              <pre class="content">{{ detail.draftContent || t("m.8eba0df806") }}</pre>
            </el-tab-pane>
            <el-tab-pane :label="t('m.6fdd859065')">
              <el-timeline>
                <el-timeline-item
                  v-for="item in detail.versions" :key="item.version"
                  :timestamp="item.publishedAt || item.createdAt || ''"
                  placement="top"
                >
                  <div>
                    v{{ item.version }} · <el-tag size="small" :type="statusTagType(item.status)">{{ item.status }}</el-tag> {{ t("m.f7b6bfc2f9", { p0: item.evidenceCount, p1: item.confidence ?? '-' }) }}
                  </div>
                  <div class="muted">{{ item.reviewNote || '' }}</div>
                </el-timeline-item>
              </el-timeline>
            </el-tab-pane>
            <el-tab-pane :label="t('m.a1619f59fe')">
              <el-empty v-if="detail.evidence.length === 0" :description="t('m.281568bc78')" />
              <ul v-else class="evidence">
                <li v-for="item in detail.evidence" :key="`${item.uri}-${item.sessionId || ''}`">
                  <code>{{ item.uri }}</code>
                  <span class="muted">{{ item.summary || '' }}</span>
                </li>
              </ul>
            </el-tab-pane>
            <el-tab-pane :label="t('m.ec3141f1fe')">
              <el-empty v-if="detail.reviews.length === 0" :description="t('m.2cbdef41e2')" />
              <el-timeline v-else>
                <el-timeline-item v-for="(item, index) in detail.reviews" :key="index" :timestamp="item.ts || ''">
                  {{ item.action }} · {{ item.actor || 'system' }}
                </el-timeline-item>
              </el-timeline>
            </el-tab-pane>
          </el-tabs>
        </template>
      </div>
    </el-drawer>

    <el-dialog v-model="editVisible" :title="t('m.e53cd8aa36')" width="760px">
      <el-form label-width="90px">
        <el-form-item :label="t('m.32c65d8d74')"><el-input v-model="editForm.title" /></el-form-item>
        <el-form-item :label="t('m.380c8eae2b')"><el-input v-model="editForm.description" type="textarea" :rows="2" /></el-form-item>
        <el-form-item :label="t('m.14d342362f')"><el-input v-model="editForm.tags" :placeholder="t('m.b7d0015ffa')" /></el-form-item>
        <el-form-item :label="t('m.58378f0dca')"><el-input v-model="editForm.content" type="textarea" :rows="16" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editVisible = false">{{ t("m.625fb26b4b") }}</el-button>
        <el-button type="primary" @click="saveEdit">{{ t("m.be5fbbe34c") }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="mergeVisible" :title="t('m.baad420407')" width="760px">
      <el-form label-width="90px">
        <el-form-item :label="t('m.0ae830fcef')"><el-input v-model="mergeForm.name" placeholder="release-deploy-check" /></el-form-item>
        <el-form-item :label="t('m.32c65d8d74')"><el-input v-model="mergeForm.title" /></el-form-item>
        <el-form-item :label="t('m.380c8eae2b')"><el-input v-model="mergeForm.description" type="textarea" :rows="2" /></el-form-item>
        <el-form-item :label="t('m.14d342362f')"><el-input v-model="mergeForm.tags" :placeholder="t('m.b7d0015ffa')" /></el-form-item>
        <el-form-item :label="t('m.58378f0dca')">
          <el-input
            v-model="mergeForm.content" type="textarea" :rows="14"
            :placeholder="t('m.7f2dc71f20')"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="mergeVisible = false">{{ t("m.625fb26b4b") }}</el-button>
        <el-button type="primary" @click="submitMerge">{{ t("m.add939956a") }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="splitVisible" :title="t('m.c372852465')" width="760px">
      <div v-for="(part, index) in splitParts" :key="index" class="split-part">
        <el-divider content-position="left">Part {{ index + 1 }}</el-divider>
        <el-form label-width="90px">
          <el-form-item :label="t('m.d7ec2d3fea')"><el-input v-model="part.name" /></el-form-item>
          <el-form-item :label="t('m.32c65d8d74')"><el-input v-model="part.title" /></el-form-item>
          <el-form-item :label="t('m.380c8eae2b')"><el-input v-model="part.description" type="textarea" :rows="2" /></el-form-item>
          <el-form-item :label="t('m.58378f0dca')"><el-input v-model="part.content" type="textarea" :rows="8" /></el-form-item>
        </el-form>
      </div>
      <el-button plain @click="addPart">{{ t("m.c00c698e12") }}</el-button>
      <template #footer>
        <el-button @click="splitVisible = false">{{ t("m.625fb26b4b") }}</el-button>
        <el-button type="primary" @click="submitSplit">{{ t("m.add939956a") }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="settingsVisible" :title="t('m.3d1cb8858f')" width="640px">
      <el-form v-if="settings" label-width="170px">
        <el-form-item :label="t('m.32b3c5509f')"><el-switch v-model="settings.enabled" /></el-form-item>
        <el-form-item :label="t('m.f4e12c3335')"><el-switch v-model="settings.auto" /></el-form-item>
        <el-form-item :label="t('m.27b16e1566')"><el-switch v-model="settings.selfEnabled" /></el-form-item>
        <el-form-item :label="t('m.703b42b486')"><el-input v-model="settings.schedule" /></el-form-item>
        <el-form-item :label="t('m.949a301c1c')"><el-input-number v-model="settings.minIntervalHours" :min="1" :max="720" /></el-form-item>
        <el-form-item :label="t('m.46d4b848f6')"><el-input-number v-model="settings.selfMinIntervalHours" :min="1" :max="720" /></el-form-item>
        <el-form-item :label="t('m.fb6b5cc233')"><el-input-number v-model="settings.selfMaxUsersPerRun" :min="1" :max="50" /></el-form-item>
        <el-form-item :label="t('m.9d4fe157e8')"><el-input-number v-model="settings.minEvidence" :min="1" :max="20" /></el-form-item>
        <el-form-item :label="t('m.4ba41258db')"><el-input-number v-model="settings.minDistinctSessions" :min="1" :max="20" /></el-form-item>
        <el-form-item :label="t('m.23d4eb1bbe')"><el-input-number v-model="settings.minConfidence" :min="0" :max="1" :step="0.05" /></el-form-item>
        <el-form-item :label="t('m.43afa763e2')"><el-input-number v-model="settings.maxDraftsPerRun" :min="1" :max="50" /></el-form-item>
        <el-form-item :label="t('m.5ec8fba975')"><el-input v-model="settings.model" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="settingsVisible = false">{{ t("m.625fb26b4b") }}</el-button>
        <el-button type="primary" :loading="settingsSaving" @click="saveSettings">{{ t("m.be5fbbe34c") }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.skills-panel { padding: 4px 0 16px; }
.skill-layers { margin-bottom: 4px; }
.toolbar { display: flex; gap: 10px; flex-wrap: wrap; margin-bottom: 12px; }
.hint { color: var(--el-text-color-secondary); font-size: 12px; margin-top: 8px; }
.actions { display: flex; gap: 8px; flex-wrap: wrap; margin: 14px 0; }
.content { white-space: pre-wrap; background: var(--el-fill-color-light); padding: 12px; border-radius: 6px; max-height: 420px; overflow: auto; }
.muted { color: var(--el-text-color-secondary); font-size: 12px; margin-left: 8px; }
.evidence { padding-left: 18px; }
.evidence li { margin-bottom: 6px; }
.split-part { border-bottom: 1px dashed var(--el-border-color); margin-bottom: 8px; }
</style>
