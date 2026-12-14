<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import { createKey, fetchKeys, renameKey, revokeKey, rotateKey, updateKeyGrants } from '@/api'
import type { ApiKeyRecord } from '@/api/types'
import { useSessionStore } from '@/stores/session'
import { useSpaceStore } from '@/stores/space'

const session = useSessionStore()
const spaceStore = useSpaceStore()

const keys = ref<ApiKeyRecord[]>([])
const showRevoked = ref(false)
const loading = ref(false)
const error = ref('')
const dialogVisible = ref(false)
const creating = ref(false)
const form = reactive({ name: '', expiresAt: '', permissions: {} as Record<string, 'read' | 'write' | ''> })

const grantDialogVisible = ref(false)
const grantEditingKey = ref<ApiKeyRecord | null>(null)
const grantSaving = ref(false)
const grantForm = reactive({ permissions: {} as Record<string, 'read' | 'write' | ''> })

const tokenVisible = ref(false)
const token = ref('')
const tokenTitle = ref('')

const isAdmin = computed(() => session.user?.role === 'admin')
const visibleKeys = computed(() =>
  showRevoked.value ? keys.value : keys.value.filter((key) => key.status === 'active'),
)
const grants = computed(() =>
  Object.entries(form.permissions)
    .filter(([, permission]) => permission)
    .map(([spaceId, permission]) => ({ spaceId, permission: permission as 'read' | 'write' })),
)
const editingGrants = computed(() =>
  Object.entries(grantForm.permissions)
    .filter(([, permission]) => permission)
    .map(([spaceId, permission]) => ({ spaceId, permission: permission as 'read' | 'write' })),
)

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const result = await fetchKeys(isAdmin.value ? 'all' : 'mine')
    keys.value = result.keys
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载失败'
  } finally {
    loading.value = false
  }
}

function openCreate(): void {
  form.name = ''
  form.expiresAt = ''
  form.permissions = {}
  for (const space of spaceStore.spaces) form.permissions[space.id] = ''
  dialogVisible.value = true
}

async function submitCreate(): Promise<void> {
  if (!form.name.trim()) {
    ElMessage.warning('请输入 key 名称')
    return
  }
  if (grants.value.length === 0) {
    ElMessage.warning('至少选择一个空间授权')
    return
  }
  creating.value = true
  try {
    const result = await createKey({
      name: form.name.trim(),
      grants: grants.value,
      expiresAt: form.expiresAt ? new Date(form.expiresAt).toISOString() : undefined,
    })
    token.value = result.token
    tokenTitle.value = `已创建 key：${result.key.name}`
    tokenVisible.value = true
    dialogVisible.value = false
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '创建失败')
  } finally {
    creating.value = false
  }
}

async function doRename(key: ApiKeyRecord): Promise<void> {
  try {
    const { value } = await ElMessageBox.prompt('新的 key 名称', '改名', {
      inputValue: key.name,
      inputValidator: (value: string) => Boolean(value.trim()) || '名称不能为空',
    })
    await renameKey(key.id, value.trim())
    ElMessage.success('已改名')
    await load()
  } catch (err) {
    if (err instanceof Error) ElMessage.error(err.message)
  }
}

function openEditGrants(key: ApiKeyRecord): void {
  grantEditingKey.value = key
  grantForm.permissions = {}
  for (const space of spaceStore.spaces) grantForm.permissions[space.id] = ''
  for (const grant of key.grants || []) {
    if (grant.permission === 'read' || grant.permission === 'write') {
      grantForm.permissions[grant.spaceId] = grant.permission
    }
  }
  grantDialogVisible.value = true
}

async function submitEditGrants(): Promise<void> {
  if (!grantEditingKey.value) return
  if (editingGrants.value.length === 0) {
    ElMessage.warning('至少选择一个空间授权')
    return
  }
  grantSaving.value = true
  try {
    await updateKeyGrants(grantEditingKey.value.id, editingGrants.value)
    ElMessage.success('授权已更新')
    grantDialogVisible.value = false
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '更新失败')
  } finally {
    grantSaving.value = false
  }
}

async function doRotate(key: ApiKeyRecord): Promise<void> {
  try {
    await ElMessageBox.confirm('轮换后旧 secret 立即失效，空间授权与过期时间保持不变。', '轮换 key', { type: 'warning' })
    const result = await rotateKey(key.id)
    token.value = result.token
    tokenTitle.value = `已轮换 key：${result.key.name}`
    tokenVisible.value = true
    await load()
  } catch (err) {
    if (err instanceof Error) ElMessage.error(err.message)
  }
}

async function doRevoke(key: ApiKeyRecord): Promise<void> {
  try {
    await ElMessageBox.confirm(`撤销后「${key.name}」立即失效且不可恢复。`, '撤销 key', { type: 'warning' })
    await revokeKey(key.id)
    ElMessage.success('已撤销')
    await load()
  } catch (err) {
    if (err instanceof Error) ElMessage.error(err.message)
  }
}

async function copy(value: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(value)
    ElMessage.success('已复制')
  } catch {
    ElMessage.warning('浏览器拒绝访问剪贴板，请手动复制')
  }
}

onMounted(async () => {
  if (!spaceStore.loaded) await spaceStore.refresh(isAdmin.value ? 'all' : 'mine')
  await load()
})
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>我的密钥</h2>
        <p class="muted">
          key 是 client API / MCP 的唯一凭证；撤销后立即失效且不可恢复。默认只显示有效 key。
        </p>
      </div>
      <div class="toolbar">
        <el-checkbox v-model="showRevoked">显示已撤销</el-checkbox>
        <el-button type="primary" @click="openCreate">新建 key</el-button>
      </div>
    </div>

    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />

    <el-table v-loading="loading" :data="visibleKeys" class="table">
      <el-table-column prop="name" label="名称" min-width="140" />
      <el-table-column v-if="isAdmin" prop="ownerName" label="所属用户" width="120" />
      <el-table-column prop="hint" label="前缀" min-width="200" />
      <el-table-column label="空间授权" min-width="260">
        <template #default="{ row }">
          <el-tag
            v-for="grant in row.grants"
            :key="grant.spaceId"
            size="small"
            class="grant"
            :type="grant.permission === 'write' ? 'success' : 'info'"
          >
            {{ grant.spaceName || grant.spaceId }} · {{ grant.permission }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="状态" width="100">
        <template #default="{ row }">
          <el-tag v-if="row.status === 'active'" size="small" type="success">有效</el-tag>
          <el-tag v-else-if="row.status === 'revoked'" size="small" type="danger">已撤销</el-tag>
          <span v-else class="muted">{{ row.status }}</span>
        </template>
      </el-table-column>
      <el-table-column prop="expiresAt" label="过期" min-width="160" />
      <el-table-column prop="revokedAt" label="撤销时间" min-width="170" />
      <el-table-column label="操作" width="280" fixed="right">
        <template #default="{ row }">
          <el-button text @click="doRename(row)">改名</el-button>
          <el-button v-if="row.status === 'active'" text @click="openEditGrants(row)">授权</el-button>
          <el-button v-if="row.status === 'active'" text type="primary" @click="doRotate(row)">轮换</el-button>
          <el-button v-if="row.status === 'active'" text type="danger" @click="doRevoke(row)">撤销</el-button>
          <span v-else class="muted">已撤销</span>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog v-model="dialogVisible" title="新建 key" width="560px">
      <el-form label-position="top">
        <el-form-item label="名称">
          <el-input v-model="form.name" placeholder="例如：DSH-Windows" />
        </el-form-item>
        <el-form-item label="空间授权（至少一个）">
          <el-table :data="spaceStore.spaces" size="small">
            <el-table-column prop="name" label="空间" />
            <el-table-column label="权限" width="180">
              <template #default="{ row }">
                <el-select v-model="form.permissions[row.id]" size="small" placeholder="不授权">
                  <el-option label="不授权" value="" />
                  <el-option label="只读 read" value="read" />
                  <el-option label="读写 write" value="write" />
                </el-select>
              </template>
            </el-table-column>
          </el-table>
        </el-form-item>
        <el-form-item label="过期时间（可选）">
          <el-date-picker v-model="form.expiresAt" type="datetime" placeholder="留空=不过期" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="submitCreate">创建</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="grantDialogVisible" :title="`修改授权：${grantEditingKey?.name || ''}`" width="560px">
      <el-form label-position="top">
        <el-form-item label="空间授权（至少一个）">
          <el-table :data="spaceStore.spaces" size="small">
            <el-table-column prop="name" label="空间" />
            <el-table-column label="权限" width="180">
              <template #default="{ row }">
                <el-select v-model="grantForm.permissions[row.id]" size="small" placeholder="不授权">
                  <el-option label="不授权" value="" />
                  <el-option label="只读 read" value="read" />
                  <el-option label="读写 write" value="write" />
                </el-select>
              </template>
            </el-table-column>
          </el-table>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="grantDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="grantSaving" @click="submitEditGrants">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="tokenVisible" :title="tokenTitle" width="560px">
      <el-alert type="warning" :closable="false" title="secret 只显示这一次，请立即复制保存。" />
      <div class="token-box">
        <code>{{ token }}</code>
      </div>
      <template #footer>
        <el-button type="primary" @click="copy(token)">复制</el-button>
        <el-button @click="tokenVisible = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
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
.table {
  margin-top: 16px;
}
.grant {
  margin: 2px 6px 2px 0;
}
.toolbar {
  display: flex;
  align-items: center;
  gap: 14px;
}
.token-box {
  margin-top: 14px;
  padding: 12px;
  background: #f8fafc;
  border: 1px solid var(--sgm-line);
  border-radius: 8px;
  word-break: break-all;
}
</style>
