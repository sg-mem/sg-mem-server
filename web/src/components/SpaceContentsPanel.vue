<script setup lang="ts">
import { t } from '@/i18n'

import { computed, ref, watch } from 'vue'

import {
  fetchSpaceDatabase,
  fetchSpaceRealFile,
  fetchSpaceRealFiles,
  fetchSpaceVirtualFile,
  fetchSpaceVirtualTree,
} from '@/api'
import type {
  MemberRecord,
  SpaceDatabaseTable,
  SpaceFileContent,
  SpaceFileEntry,
  SpaceRealFilesResult,
  SpaceVirtualTreeResult,
} from '@/api/types'

interface TreeNode {
  label: string
  path: string
  isFile: boolean
  children: TreeNode[]
  size?: number
  mtime?: string
  kind?: string
}

const props = defineProps<{
  spaceId: string
  canManage: boolean
  members: MemberRecord[]
}>()

const mode = ref<'real' | 'virtual' | 'database'>(props.canManage ? 'real' : 'virtual')
const treeProps = { label: 'label', children: 'children' }

const SPLIT_STORAGE_KEY = 'sg-mem.contents.tree-width'
const SPLIT_DEFAULT_WIDTH = 320
const SPLIT_MIN_TREE_WIDTH = 220
const SPLIT_MIN_PREVIEW_WIDTH = 320
const SPLIT_HANDLE_WIDTH = 10

function clampSplitWidth(value: number, containerWidth: number): number {
  const max = Math.max(
    SPLIT_MIN_TREE_WIDTH,
    containerWidth - SPLIT_MIN_PREVIEW_WIDTH - SPLIT_HANDLE_WIDTH,
  )
  return Math.round(Math.min(max, Math.max(SPLIT_MIN_TREE_WIDTH, value)))
}

function readSplitWidth(): number {
  try {
    const stored = Number(window.localStorage.getItem(SPLIT_STORAGE_KEY))
    if (Number.isFinite(stored) && stored >= SPLIT_MIN_TREE_WIDTH) return stored
  } catch {
    // localStorage 不可用时用默认宽度
  }
  return SPLIT_DEFAULT_WIDTH
}

const splitWidth = ref(readSplitWidth())
const splitStyle = computed(() => ({
  '--contents-tree-width': `${splitWidth.value}px`,
}))

function persistSplitWidth(): void {
  try {
    window.localStorage.setItem(SPLIT_STORAGE_KEY, String(splitWidth.value))
  } catch {
    // 忽略持久化失败
  }
}

function splitContainerOf(handle: HTMLElement): HTMLElement | null {
  return handle.parentElement instanceof HTMLElement ? handle.parentElement : null
}

function startSplitDrag(event: PointerEvent): void {
  if (event.pointerType === 'mouse' && event.button !== 0) return
  const handle = event.currentTarget as HTMLElement
  const container = splitContainerOf(handle)
  if (!container) return
  event.preventDefault()
  const containerWidth = container.getBoundingClientRect().width
  const startX = event.clientX
  const startWidth = splitWidth.value
  const previousCursor = document.body.style.cursor
  const previousUserSelect = document.body.style.userSelect
  document.body.style.cursor = 'col-resize'
  document.body.style.userSelect = 'none'
  handle.setPointerCapture(event.pointerId)

  const onMove = (moveEvent: PointerEvent): void => {
    splitWidth.value = clampSplitWidth(startWidth + moveEvent.clientX - startX, containerWidth)
  }
  const onEnd = (): void => {
    window.removeEventListener('pointermove', onMove)
    window.removeEventListener('pointerup', onEnd)
    window.removeEventListener('pointercancel', onEnd)
    document.body.style.cursor = previousCursor
    document.body.style.userSelect = previousUserSelect
    persistSplitWidth()
  }

  window.addEventListener('pointermove', onMove)
  window.addEventListener('pointerup', onEnd)
  window.addEventListener('pointercancel', onEnd)
}

function onSplitKeydown(event: KeyboardEvent): void {
  const step = event.shiftKey ? 64 : 16
  let delta = 0
  if (event.key === 'ArrowLeft') delta = -step
  else if (event.key === 'ArrowRight') delta = step
  else return
  event.preventDefault()
  const handle = event.currentTarget as HTMLElement
  const container = splitContainerOf(handle)
  if (!container) return
  splitWidth.value = clampSplitWidth(
    splitWidth.value + delta,
    container.getBoundingClientRect().width,
  )
  persistSplitWidth()
}

function resetSplitWidth(event: MouseEvent): void {
  const handle = event.currentTarget as HTMLElement
  const container = splitContainerOf(handle)
  splitWidth.value = container
    ? clampSplitWidth(SPLIT_DEFAULT_WIDTH, container.getBoundingClientRect().width)
    : SPLIT_DEFAULT_WIDTH
  persistSplitWidth()
}

const real = ref<SpaceRealFilesResult | null>(null)
const realLoading = ref(false)
const realError = ref('')
const realQuery = ref('')
const realPreview = ref<SpaceFileContent | null>(null)
const realPreviewLoading = ref(false)
const realPreviewError = ref('')

const virtual = ref<SpaceVirtualTreeResult | null>(null)
const virtualUserId = ref('')
const virtualLoading = ref(false)
const virtualError = ref('')
const virtualQuery = ref('')
const virtualPreview = ref<SpaceFileContent | null>(null)
const virtualPreviewLoading = ref(false)
const virtualPreviewError = ref('')

const database = ref<{ tables: SpaceDatabaseTable[]; limit: number } | null>(null)
const databaseLoading = ref(false)
const databaseError = ref('')
const databaseTableName = ref('')

function buildTree(files: SpaceFileEntry[], dirs: Array<{ path: string }> = []): TreeNode[] {
  const root: TreeNode = { label: '', path: '', isFile: false, children: [] }
  const map = new Map<string, TreeNode>([['', root]])
  const ensureDir = (path: string): TreeNode => {
    if (map.has(path)) return map.get(path) as TreeNode
    const index = path.lastIndexOf('/')
    const parentPath = index < 0 ? '' : path.slice(0, index)
    const parent = ensureDir(parentPath)
    const node: TreeNode = { label: path.slice(index + 1), path, isFile: false, children: [] }
    map.set(path, node)
    parent.children.push(node)
    return node
  }
  for (const dir of dirs) ensureDir(dir.path)
  for (const file of files) {
    const index = file.path.lastIndexOf('/')
    const parentPath = index < 0 ? '' : file.path.slice(0, index)
    const parent = ensureDir(parentPath)
    const node: TreeNode = {
      label: file.path.slice(index + 1) || file.path,
      path: file.path,
      isFile: true,
      children: [],
      size: file.size,
      mtime: file.mtime,
      kind: file.kind,
    }
    map.set(file.path, node)
    parent.children.push(node)
  }
  const sortNodes = (nodes: TreeNode[]): void => {
    nodes.sort((left, right) => Number(left.isFile) - Number(right.isFile)
      || left.label.localeCompare(right.label))
    nodes.forEach((node) => sortNodes(node.children))
  }
  sortNodes(root.children)
  return root.children
}

const filteredRealFiles = computed(() => {
  const query = realQuery.value.trim().toLowerCase()
  const files = real.value?.files ?? []
  return query === '' ? files : files.filter((file) => file.path.toLowerCase().includes(query))
})

function displayName(userId: string): string {
  const member = props.members.find((item) => item.userId === userId)
  return member?.nickname || member?.name || userId
}

/** 把 user/<uid> 节点显示成昵称（读文件仍用真实 path），原始 ID 放在 title。 */
function decorateUserNodes(nodes: TreeNode[]): TreeNode[] {
  return nodes.map((node) => {
    const children = decorateUserNodes(node.children)
    if (!node.isFile && node.path.startsWith('user/')) {
      const userId = node.path.slice('user/'.length)
      if (userId !== '' && !userId.includes('/')) {
        return { ...node, label: displayName(userId), children }
      }
    }
    return { ...node, children }
  })
}

const realTree = computed(() => decorateUserNodes(buildTree(
  filteredRealFiles.value,
  realQuery.value.trim() === '' ? (real.value?.dirs ?? []) : [],
)))

const filteredVirtualFiles = computed(() => {
  const query = virtualQuery.value.trim().toLowerCase()
  const files = virtual.value?.files ?? []
  return query === '' ? files : files.filter((file) => file.path.toLowerCase().includes(query))
})

const virtualTree = computed(() => decorateUserNodes(buildTree(filteredVirtualFiles.value)))

const currentTable = computed<SpaceDatabaseTable | null>(() => {
  const tables = database.value?.tables ?? []
  return tables.find((table) => table.name === databaseTableName.value) ?? tables[0] ?? null
})

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`
}

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

async function loadReal(): Promise<void> {
  if (!props.canManage) return
  realLoading.value = true
  realError.value = ''
  try {
    real.value = await fetchSpaceRealFiles(props.spaceId)
  } catch (error) {
    realError.value = errorText(error)
  } finally {
    realLoading.value = false
  }
}

async function loadRealFile(node: TreeNode): Promise<void> {
  if (!node.isFile) return
  realPreviewLoading.value = true
  realPreviewError.value = ''
  try {
    realPreview.value = await fetchSpaceRealFile(props.spaceId, node.path)
  } catch (error) {
    realPreviewError.value = errorText(error)
    realPreview.value = null
  } finally {
    realPreviewLoading.value = false
  }
}

async function loadVirtual(): Promise<void> {
  virtualLoading.value = true
  virtualError.value = ''
  virtualPreview.value = null
  try {
    virtual.value = await fetchSpaceVirtualTree(props.spaceId, virtualUserId.value)
  } catch (error) {
    virtualError.value = errorText(error)
    virtual.value = null
  } finally {
    virtualLoading.value = false
  }
}

async function loadVirtualFile(node: TreeNode): Promise<void> {
  if (!node.isFile) return
  virtualPreviewLoading.value = true
  virtualPreviewError.value = ''
  try {
    virtualPreview.value = await fetchSpaceVirtualFile(
      props.spaceId, node.path, virtualUserId.value,
    )
  } catch (error) {
    virtualPreviewError.value = errorText(error)
    virtualPreview.value = null
  } finally {
    virtualPreviewLoading.value = false
  }
}

async function loadDatabase(): Promise<void> {
  if (!props.canManage) return
  databaseLoading.value = true
  databaseError.value = ''
  try {
    const result = await fetchSpaceDatabase(props.spaceId)
    database.value = { tables: result.tables, limit: result.limit }
    if (!result.tables.some((table) => table.name === databaseTableName.value)) {
      databaseTableName.value = result.tables[0]?.name ?? ''
    }
  } catch (error) {
    databaseError.value = errorText(error)
  } finally {
    databaseLoading.value = false
  }
}

watch(mode, (next) => {
  if (next === 'real' && props.canManage && real.value === null) void loadReal()
  if (next === 'virtual' && virtual.value === null) void loadVirtual()
  if (next === 'database' && props.canManage && database.value === null) void loadDatabase()
}, { immediate: true })

watch(() => props.spaceId, () => {
  real.value = null
  virtual.value = null
  database.value = null
  realPreview.value = null
  virtualPreview.value = null
  virtualUserId.value = ''
  realQuery.value = ''
  virtualQuery.value = ''
  databaseTableName.value = ''
})
</script>

<template>
  <el-tabs v-model="mode" class="contents-tabs">
    <el-tab-pane :label="t('m.b1a201570e')" name="real">
      <el-alert v-if="!canManage" type="warning" :closable="false" :title="t('m.bc0248ca30')" />
      <template v-else>
        <el-alert type="info" :closable="false" :title="t('m.4495be0f94')" />
        <div class="contents-toolbar">
          <el-input
            v-model="realQuery"
            clearable
            :placeholder="t('m.833037ee08')"
            style="width: 240px"
          />
          <el-button :loading="realLoading" @click="loadReal">{{ t('m.38108eaa1d') }}</el-button>
          <span class="muted">{{ t('m.84c153d9c7', { p0: real?.count ?? 0 }) }}</span>
        </div>
        <el-alert
          v-if="real?.truncated"
          type="warning"
          :closable="false"
          :title="t('m.cf5b8caa38')"
        />
        <el-alert v-if="realError" type="error" :closable="false" :title="`${t('m.e6d921116c')}${realError}`" />
        <div class="contents-split" :style="splitStyle">
          <div v-loading="realLoading" class="contents-tree">
            <el-tree
              v-if="realTree.length > 0"
              :data="realTree"
              node-key="path"
              :props="treeProps"
              highlight-current
              @node-click="loadRealFile"
            >
              <template #default="{ data }">
                <span :title="data.path">{{ data.label }}</span>
              </template>
            </el-tree>
            <el-empty v-else :description="t('m.2462abbbd3')" />
          </div>
          <div
            class="contents-resizer"
            role="separator"
            aria-orientation="vertical"
            :aria-label="t('m.5d856ebcad')"
            :title="t('m.5d856ebcad')"
            tabindex="0"
            @pointerdown="startSplitDrag"
            @keydown="onSplitKeydown"
            @dblclick="resetSplitWidth"
          >
            <span class="contents-resizer-line" aria-hidden="true" />
          </div>
          <div v-loading="realPreviewLoading" class="contents-preview">
            <el-alert v-if="realPreviewError" type="error" :closable="false" :title="`${t('m.e6d921116c')}${realPreviewError}`" />
            <template v-else-if="realPreview">
              <div class="preview-head">
                <span class="preview-path">{{ realPreview.path }}</span>
                <span class="muted">{{ formatSize(realPreview.size) }} · {{ realPreview.mtime }}</span>
              </div>
              <el-alert v-if="realPreview.truncated" type="warning" :closable="false" :title="t('m.9ff76127ad')" />
              <pre v-if="!realPreview.binary" class="content-pre">{{ realPreview.content }}</pre>
              <el-alert v-else type="info" :closable="false" :title="t('m.815b07fcc4')" />
            </template>
            <el-empty v-else :description="t('m.516766d648')" />
          </div>
        </div>
      </template>
    </el-tab-pane>

    <el-tab-pane :label="t('m.a29daef25a')" name="virtual">
      <el-alert type="info" :closable="false" :title="t('m.e86817b38d')" />
      <div class="contents-toolbar">
        <el-select
          v-model="virtualUserId"
          :disabled="!canManage"
          :aria-label="t('m.e577f6068b')"
          style="width: 220px"
          @change="loadVirtual"
        >
          <el-option :label="t('m.838021ec98')" value="" />
          <el-option
            v-for="member in members"
            :key="member.userId"
            :label="`${member.nickname || member.name || member.userId}（${member.role}）`"
            :value="member.userId"
          />
        </el-select>
        <el-input
          v-model="virtualQuery"
          clearable
          :placeholder="t('m.833037ee08')"
          style="width: 220px"
        />
        <el-button :loading="virtualLoading" @click="loadVirtual">{{ t('m.38108eaa1d') }}</el-button>
        <span v-if="virtual?.targetUser" class="muted">
          {{ t('m.3ddc71411c', {
            p0: virtual.targetUser.nickname || virtual.targetUser.name || virtual.targetUser.userId,
            p1: virtual.targetUser.role || '-',
            p2: virtual.targetUser.memoryAccess || '-',
          }) }}
        </span>
        <span class="muted">{{ t('m.84c153d9c7', { p0: virtual?.count ?? 0 }) }}</span>
      </div>
      <el-alert
        v-if="virtual?.truncated"
        type="warning"
        :closable="false"
        :title="t('m.cf5b8caa38')"
      />
      <el-alert v-if="virtualError" type="error" :closable="false" :title="`${t('m.e6d921116c')}${virtualError}`" />
      <div class="contents-split" :style="splitStyle">
        <div v-loading="virtualLoading" class="contents-tree">
          <el-tree
            v-if="virtualTree.length > 0"
            :data="virtualTree"
            node-key="path"
            :props="treeProps"
            highlight-current
            @node-click="loadVirtualFile"
          >
            <template #default="{ data }">
              <span :title="data.path">{{ data.label }}</span>
            </template>
          </el-tree>
          <el-empty v-else :description="t('m.46a00b2433')" />
        </div>
        <div
          class="contents-resizer"
          role="separator"
          aria-orientation="vertical"
          :aria-label="t('m.5d856ebcad')"
          :title="t('m.5d856ebcad')"
          tabindex="0"
          @pointerdown="startSplitDrag"
          @keydown="onSplitKeydown"
          @dblclick="resetSplitWidth"
        >
          <span class="contents-resizer-line" aria-hidden="true" />
        </div>
        <div v-loading="virtualPreviewLoading" class="contents-preview">
          <el-alert v-if="virtualPreviewError" type="error" :closable="false" :title="`${t('m.e6d921116c')}${virtualPreviewError}`" />
          <template v-else-if="virtualPreview">
            <div class="preview-head">
              <span class="preview-path">{{ virtualPreview.path }}</span>
              <span class="muted">{{ formatSize(virtualPreview.size) }} · {{ virtualPreview.mtime }}</span>
            </div>
            <el-alert v-if="virtualPreview.truncated" type="warning" :closable="false" :title="t('m.9ff76127ad')" />
            <pre v-if="!virtualPreview.binary" class="content-pre">{{ virtualPreview.content }}</pre>
            <el-alert v-else type="info" :closable="false" :title="t('m.815b07fcc4')" />
          </template>
          <el-empty v-else :description="t('m.516766d648')" />
        </div>
      </div>
    </el-tab-pane>

    <el-tab-pane :label="t('m.54f237f40f')" name="database">
      <el-alert v-if="!canManage" type="warning" :closable="false" :title="t('m.bc0248ca30')" />
      <template v-else>
        <el-alert type="info" :closable="false" :title="t('m.06f3a4e21c')" />
        <div class="contents-toolbar">
          <el-select
            v-model="databaseTableName"
            :aria-label="t('m.61abbaa1c0')"
            style="width: 260px"
          >
            <el-option
              v-for="table in database?.tables ?? []"
              :key="table.name"
              :label="`${table.name}（${table.total}）`"
              :value="table.name"
            />
          </el-select>
          <el-button :loading="databaseLoading" @click="loadDatabase">{{ t('m.38108eaa1d') }}</el-button>
          <span v-if="currentTable" class="muted">
            {{ t('m.8df768de8a', { p0: currentTable.rows.length, p1: currentTable.total }) }}
          </span>
        </div>
        <el-alert
          v-if="currentTable?.truncated"
          type="warning"
          :closable="false"
          :title="t('m.248be3e862', { p0: database?.limit ?? currentTable.rows.length })"
        />
        <el-alert v-if="databaseError" type="error" :closable="false" :title="`${t('m.e6d921116c')}${databaseError}`" />
        <el-table
          v-if="currentTable"
          v-loading="databaseLoading"
          :data="currentTable.rows"
          border
          max-height="560"
        >
          <el-table-column
            v-for="column in currentTable.columns"
            :key="column"
            :prop="column"
            :label="column"
            min-width="140"
            show-overflow-tooltip
          />
        </el-table>
        <el-empty
          v-else-if="!databaseLoading && database?.tables.length === 0"
          :description="t('m.71f9c5a1c3')"
        />
      </template>
    </el-tab-pane>
  </el-tabs>
</template>

<style scoped>
.contents-toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin: 10px 0;
}

.contents-toolbar .muted {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.contents-split {
  display: grid;
  grid-template-columns: var(--contents-tree-width, 320px) 10px minmax(0, 1fr);
  align-items: stretch;
  margin-top: 10px;
}

.contents-resizer {
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: col-resize;
  touch-action: none;
  outline: none;
}

.contents-resizer-line {
  width: 2px;
  height: 100%;
  border-radius: 2px;
  background: var(--el-border-color);
  transition: background-color 0.15s ease, width 0.15s ease;
}

.contents-resizer:hover .contents-resizer-line,
.contents-resizer:focus-visible .contents-resizer-line,
.contents-resizer:active .contents-resizer-line {
  width: 4px;
  background: var(--el-color-primary);
}

.contents-tree {
  min-height: 320px;
  max-height: 620px;
  overflow: auto;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  padding: 8px;
}

.contents-preview {
  min-height: 320px;
  max-height: 620px;
  overflow: auto;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  padding: 12px;
}

.preview-head {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}

.preview-path {
  font-weight: 600;
  word-break: break-all;
}

.content-pre {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12.5px;
  line-height: 1.6;
}

@media (max-width: 900px) {
  .contents-split {
    grid-template-columns: 1fr;
  }

  .contents-resizer {
    display: none;
  }
}
</style>
