<script setup lang="ts">
import { t } from '@/i18n'

import { computed, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import {
  fetchSoul,
  fetchSoulHistory,
  fetchSoulVersion,
  rollbackSoul,
  saveSoul,
} from '@/api'
import type { SoulInfo, SoulVersion } from '@/api/types'
import { useSpaceStore } from '@/stores/space'

const spaceStore = useSpaceStore()
const spaceId = computed(() => spaceStore.currentId)
const spaceName = computed(() => spaceStore.current?.name || spaceId.value)

const soulLayer = ref<'self' | 'space'>('self')
const soul = ref<SoulInfo | null>(null)
const soulContent = ref('')
const soulLoading = ref(false)
const soulSaving = ref(false)
const soulCanEdit = ref(false)
const soulTargetUserId = ref('')
const soulHistoryDialog = ref(false)
const soulHistory = ref<SoulVersion[]>([])
const soulHistoryLoading = ref(false)
const soulPreview = ref('')
const soulFile = computed(() => (soulLayer.value === 'space'
  ? 'public/SOUL.md'
  : `user/${soulTargetUserId.value || '<uid>'}/SOUL.md`))

async function loadSoul(): Promise<void> {
  const id = spaceId.value
  if (!id) {
    soul.value = null
    soulContent.value = ''
    soulCanEdit.value = false
    return
  }
  soulLoading.value = true
  try {
    const result = await fetchSoul(id, soulLayer.value)
    soul.value = result.soul
    soulContent.value = result.soul.content
    soulCanEdit.value = result.canEdit
    soulTargetUserId.value = result.targetUserId
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : t('m.93313f2892'))
  } finally {
    soulLoading.value = false
  }
}

async function saveSoulContent(mode: 'replace' | 'merge', skipConfirm = false): Promise<void> {
  if (!spaceId.value) return
  if (!skipConfirm && mode === 'replace' && !soulContent.value.trim() && soul.value?.exists) {
    try {
      await ElMessageBox.confirm(t('m.3dc00163c8'), t('m.36b270ed13'), { type: 'warning' })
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
    soulTargetUserId.value = result.targetUserId || soulTargetUserId.value
    ElMessage.success(mode === 'merge' ? t('m.b2c92b7c45') : t('m.70d6bb9a46'))
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : t('m.6de920b4e4'))
    if (error instanceof Error && error.message.includes(t('m.d04f52aab1'))) await loadSoul()
  } finally {
    soulSaving.value = false
  }
}

async function openSoulHistory(): Promise<void> {
  if (!spaceId.value) return
  soulHistoryLoading.value = true
  soulPreview.value = ''
  try {
    const result = await fetchSoulHistory(spaceId.value, soulLayer.value)
    soulHistory.value = result.versions
    soulHistoryDialog.value = true
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : t('m.b91f985ff8'))
  } finally {
    soulHistoryLoading.value = false
  }
}

async function previewSoulVersion(row: SoulVersion): Promise<void> {
  if (!spaceId.value) return
  try {
    const result = await fetchSoulVersion(spaceId.value, row.name, soulLayer.value)
    soulPreview.value = result.version.content
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : t('m.ad4c0d319e'))
  }
}

async function restoreSoulVersion(row: SoulVersion): Promise<void> {
  if (!spaceId.value) return
  try {
    await ElMessageBox.confirm(t('m.cabd26f73c', { p0: row.updatedAt }), t('m.4b79ce3bcd'), {
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    const result = await rollbackSoul(spaceId.value, {
      name: row.name,
      layer: soulLayer.value,
      expectedUpdated: soul.value?.updated ?? null,
    })
    soul.value = result.soul
    soulContent.value = result.soul.content
    soulTargetUserId.value = result.targetUserId || soulTargetUserId.value
    soulHistoryDialog.value = false
    ElMessage.success(t('m.390003370b'))
  } catch (error) {
    if (error instanceof Error) ElMessage.error(error.message)
  }
}

async function clearSoul(): Promise<void> {
  try {
    await ElMessageBox.confirm(t('m.1598989978'), t('m.36b270ed13'), { type: 'warning' })
  } catch {
    return
  }
  soulContent.value = ''
  await saveSoulContent('replace', true)
}

watch(spaceId, () => {
  soul.value = null
  soulHistory.value = []
  soulPreview.value = ''
  void loadSoul()
})

void loadSoul()
</script>

<template>
  <div class="soul-page">
    <div class="page-head">
      <div>
        <h2>{{ t('m.d341ee8e02') }}</h2>
        <p class="muted">{{ spaceName }}</p>
      </div>
    </div>

    <el-empty v-if="!spaceId" :description="t('m.17f46d4194')" />
    <template v-else>
      <el-alert type="info" :closable="false" :title="t('m.54b79479c1')" />
      <p class="soul-file muted">{{ t('m.6f4bf52eea', { p0: soulFile }) }}</p>
      <div class="toolbar-row">
        <el-radio-group v-model="soulLayer" @change="loadSoul">
          <el-radio value="self">{{ t('m.450ee18c75') }}</el-radio>
          <el-radio value="space">{{ t('m.ea04fe14b4') }}</el-radio>
        </el-radio-group>
        <span class="muted">
          {{ t('m.3f34303045', {
            p0: soul?.updated || t('m.6dd2955903'),
            p1: soul?.charCount ?? 0,
          }) }}
        </span>
      </div>
      <el-input
        v-model="soulContent"
        type="textarea"
        :rows="18"
        :disabled="!soulCanEdit || soulLoading"
        :placeholder="t('m.c245e1f675')"
      />
      <div class="toolbar-row">
        <el-button
          type="primary"
          :disabled="!soulCanEdit || soulLoading"
          :loading="soulSaving"
          @click="saveSoulContent('replace')"
        >
          {{ t('m.976109931e') }}
        </el-button>
        <el-button
          :disabled="!soulCanEdit || soulLoading || !soulContent.trim()"
          :loading="soulSaving"
          @click="saveSoulContent('merge')"
        >
          {{ t('m.4b53b118a0') }}
        </el-button>
        <el-button :disabled="soulLoading" @click="openSoulHistory">{{ t('m.a1c90d3995') }}</el-button>
        <el-button
          text
          type="danger"
          :disabled="!soulCanEdit || !soul?.exists"
          @click="clearSoul"
        >
          {{ t('m.288f0c404c') }}
        </el-button>
        <span v-if="!soulCanEdit" class="muted">{{ t('m.d0bfebb80f') }}</span>
      </div>
    </template>

    <el-dialog v-model="soulHistoryDialog" :title="t('m.f7e7d1eb52')" width="760px">
      <el-table v-loading="soulHistoryLoading" :data="soulHistory">
        <el-table-column prop="name" :label="t('m.fe2df04a16')" min-width="220" />
        <el-table-column prop="updatedAt" :label="t('m.19fcb9eb25')" min-width="180" />
        <el-table-column prop="bytes" :label="t('m.55a8e98da9')" width="90" />
        <el-table-column :label="t('m.2b6bc0f293')" width="150">
          <template #default="{ row }">
            <el-button text type="primary" @click="previewSoulVersion(row)">
              {{ t('m.607e7a4f37') }}
            </el-button>
            <el-button v-if="soulCanEdit" text type="danger" @click="restoreSoulVersion(row)">
              {{ t('m.d00b485b26') }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!soulHistoryLoading && !soulHistory.length" :description="t('m.3d3271dc27')" />
      <el-input
        v-if="soulPreview"
        v-model="soulPreview"
        type="textarea"
        :rows="10"
        readonly
        style="margin-top: 12px"
      />
      <template #footer>
        <el-button @click="soulHistoryDialog = false">{{ t('m.b15d91274e') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.soul-page {
  min-height: 100%;
}

.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 14px;
}

.page-head h2 {
  margin: 0 0 4px;
}

.muted {
  color: var(--el-text-color-secondary);
  margin: 0;
}

.soul-file {
  margin: 10px 0 0;
  font-size: 12px;
}

.toolbar-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin: 12px 0;
}
</style>
