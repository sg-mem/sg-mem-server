<script setup lang="ts">
import { t } from '@/i18n'

import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import { createKey, fetchKeys, renameKey, revealKey, revokeKey, rotateKey, updateKeyGrants } from '@/api'
import type { ApiKeyRecord } from '@/api/types'
import { useSpaceStore } from '@/stores/space'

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
    const result = await fetchKeys()
    keys.value = result.keys
  } catch (err) {
    error.value = err instanceof Error ? err.message : t("m.866b795eae")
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
    ElMessage.warning(t("m.a6b0dcc4be"))
    return
  }
  if (grants.value.length === 0) {
    ElMessage.warning(t("m.00bb42098e"))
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
    tokenTitle.value = t("m.da69e81198", { p0: result.key.name })
    tokenVisible.value = true
    dialogVisible.value = false
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.a889286a51"))
  } finally {
    creating.value = false
  }
}

async function doRename(key: ApiKeyRecord): Promise<void> {
  try {
    const { value } = await ElMessageBox.prompt(t("m.f12ff04f4e"), t("m.d239370e6a"), {
      inputValue: key.name,
      inputValidator: (value: string) => Boolean(value.trim()) || t("m.df09fff77b"),
    })
    await renameKey(key.id, value.trim())
    ElMessage.success(t("m.389f4f99a6"))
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
    ElMessage.warning(t("m.00bb42098e"))
    return
  }
  grantSaving.value = true
  try {
    await updateKeyGrants(grantEditingKey.value.id, editingGrants.value)
    ElMessage.success(t("m.74721f85f2"))
    grantDialogVisible.value = false
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.930442e2f4"))
  } finally {
    grantSaving.value = false
  }
}

async function doRotate(key: ApiKeyRecord): Promise<void> {
  try {
    await ElMessageBox.confirm(t("m.6c634b5456"), t("m.ca074ae1bc"), { type: 'warning' })
    const result = await rotateKey(key.id)
    token.value = result.token
    tokenTitle.value = t("m.37bf8eac79", { p0: result.key.name })
    tokenVisible.value = true
    await load()
  } catch (err) {
    if (err instanceof Error) ElMessage.error(err.message)
  }
}

async function doReveal(key: ApiKeyRecord): Promise<void> {
  try {
    const result = await revealKey(key.id)
    token.value = result.token
    tokenTitle.value = t("m.3d79a960eb", { p0: key.name })
    tokenVisible.value = true
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.78f9dcfbae"))
  }
}

async function doRevoke(key: ApiKeyRecord): Promise<void> {
  try {
    await ElMessageBox.confirm(t("m.e8a57ef665", { p0: key.name }), t("m.a903bad324"), { type: 'warning' })
    await revokeKey(key.id)
    ElMessage.success(t("m.50239f4fee"))
    await load()
  } catch (err) {
    if (err instanceof Error) ElMessage.error(err.message)
  }
}

async function copy(value: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(value)
    ElMessage.success(t("m.52e6abbe5c"))
  } catch {
    ElMessage.warning(t("m.2426a011c0"))
  }
}

onMounted(async () => {
  if (!spaceStore.loaded) await spaceStore.refresh('mine')
  await load()
})
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>{{ t("m.cb680da898") }}</h2>
        <p class="muted"> {{ t("m.320eba041f") }} </p>
      </div>
      <div class="toolbar">
        <el-checkbox v-model="showRevoked">{{ t("m.c167b72b94") }}</el-checkbox>
        <el-button type="primary" @click="openCreate">{{ t("m.ae5dea416a") }}</el-button>
      </div>
    </div>

    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />

    <el-table v-loading="loading" :data="visibleKeys" class="table">
      <el-table-column prop="name" :label="t('m.d7ec2d3fea')" min-width="140" />
      <el-table-column prop="hint" :label="t('m.4c9bb42608')" min-width="200" />
      <el-table-column :label="t('m.500a6aa93b')" min-width="260">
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
      <el-table-column :label="t('m.3fea7ca76c')" width="100">
        <template #default="{ row }">
          <el-tag v-if="row.status === 'active'" size="small" type="success">{{ t("m.c6cc397661") }}</el-tag>
          <el-tag v-else-if="row.status === 'revoked'" size="small" type="danger">{{ t("m.50239f4fee") }}</el-tag>
          <span v-else class="muted">{{ row.status }}</span>
        </template>
      </el-table-column>
      <el-table-column prop="expiresAt" :label="t('m.584cd19544')" min-width="160" />
      <el-table-column prop="revokedAt" :label="t('m.ac132defeb')" min-width="170" />
      <el-table-column :label="t('m.2b6bc0f293')" width="400" fixed="right">
        <template #default="{ row }">
          <el-button text @click="doRename(row)">{{ t("m.d239370e6a") }}</el-button>
          <el-button v-if="row.status === 'active'" text @click="openEditGrants(row)">{{ t("m.98a315c0fc") }}</el-button>
          <el-button
            v-if="row.status === 'active'"
            text
            :disabled="!row.canReveal"
            :title="row.canReveal ? '' : t('m.8e9d2c08d5')"
            @click="doReveal(row)"
          >
            {{ t("m.c3369e9998") }}
          </el-button>
          <el-button v-if="row.status === 'active'" text type="primary" @click="doRotate(row)">{{ t("m.509e5ffb01") }}</el-button>
          <el-button v-if="row.status === 'active'" text type="danger" @click="doRevoke(row)">{{ t("m.bd9fcf46b4") }}</el-button>
          <span v-else class="muted">{{ t("m.50239f4fee") }}</span>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog v-model="dialogVisible" :title="t('m.ae5dea416a')" width="560px">
      <el-form label-position="top">
        <el-form-item :label="t('m.d7ec2d3fea')">
          <el-input v-model="form.name" :placeholder="t('m.bf42d1c4b2')" />
        </el-form-item>
        <el-form-item :label="t('m.6063fc67f5')">
          <el-table :data="spaceStore.spaces" size="small">
            <el-table-column prop="name" :label="t('m.1a1d03f3dc')" />
            <el-table-column :label="t('m.ba6e91fa9e')" width="180">
              <template #default="{ row }">
                <el-select v-model="form.permissions[row.id]" size="small" :placeholder="t('m.1e4d291537')">
                  <el-option :label="t('m.1e4d291537')" value="" />
                  <el-option :label="t('m.2b6dd202a4')" value="read" />
                  <el-option :label="t('m.fd267196ea')" value="write" />
                </el-select>
              </template>
            </el-table-column>
          </el-table>
        </el-form-item>
        <el-form-item :label="t('m.2116a1b53c')">
          <el-date-picker v-model="form.expiresAt" type="datetime" :placeholder="t('m.661c72629e')" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">{{ t("m.625fb26b4b") }}</el-button>
        <el-button type="primary" :loading="creating" @click="submitCreate">{{ t("m.d9ac9228e8") }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="grantDialogVisible" :title="t('m.4e5b6b0741', { p0: grantEditingKey?.name || '' })" width="560px">
      <el-form label-position="top">
        <el-form-item :label="t('m.6063fc67f5')">
          <el-table :data="spaceStore.spaces" size="small">
            <el-table-column prop="name" :label="t('m.1a1d03f3dc')" />
            <el-table-column :label="t('m.ba6e91fa9e')" width="180">
              <template #default="{ row }">
                <el-select v-model="grantForm.permissions[row.id]" size="small" :placeholder="t('m.1e4d291537')">
                  <el-option :label="t('m.1e4d291537')" value="" />
                  <el-option :label="t('m.2b6dd202a4')" value="read" />
                  <el-option :label="t('m.fd267196ea')" value="write" />
                </el-select>
              </template>
            </el-table-column>
          </el-table>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="grantDialogVisible = false">{{ t("m.625fb26b4b") }}</el-button>
        <el-button type="primary" :loading="grantSaving" @click="submitEditGrants">{{ t("m.be5fbbe34c") }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="tokenVisible" :title="tokenTitle" width="560px">
      <el-alert type="warning" :closable="false" :title="t('m.f7e4fa157f')" />
      <div class="token-box">
        <code>{{ token }}</code>
      </div>
      <template #footer>
        <el-button type="primary" @click="copy(token)">{{ t("m.79d3abe929") }}</el-button>
        <el-button @click="tokenVisible = false">{{ t("m.b15d91274e") }}</el-button>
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
