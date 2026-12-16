<script setup lang="ts">
import { t } from '@/i18n'

import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import {
  changeUserPassword,
  createUser,
  deleteUser,
  listUsers,
  patchUser,
} from '@/api'
import type { UserRecord } from '@/api/types'

interface Secret {
  title: string
  lines: { label: string; value: string }[]
}

const users = ref<UserRecord[]>([])
const loading = ref(false)
const error = ref('')

const creating = reactive({ name: '', nickname: '', role: 'user', password: '' })
const createLoading = ref(false)

const secretVisible = ref(false)
const secret = ref<Secret | null>(null)

const passwordVisible = ref(false)
const passwordTarget = ref<UserRecord | null>(null)
const newPassword = ref('')
const passwordLoading = ref(false)

const nicknameVisible = ref(false)
const nicknameTarget = ref<UserRecord | null>(null)
const nicknameValue = ref('')
const nicknameLoading = ref(false)

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const result = await listUsers()
    users.value = result.users
  } catch (err) {
    error.value = err instanceof Error ? err.message : t("m.866b795eae")
  } finally {
    loading.value = false
  }
}

function showSecret(title: string, lines: { label: string; value: string }[]): void {
  secret.value = { title, lines }
  secretVisible.value = true
}

async function copy(value: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(value)
    ElMessage.success(t("m.52e6abbe5c"))
  } catch {
    ElMessage.warning(t("m.3637201754"))
  }
}

async function submitCreate(): Promise<void> {
  if (!creating.name.trim()) {
    ElMessage.warning(t("m.f821a75d86"))
    return
  }
  if (creating.password && creating.password.length < 6) {
    ElMessage.warning(t("m.441ea65131"))
    return
  }
  createLoading.value = true
  try {
    const result = await createUser({
      name: creating.name.trim(),
      nickname: creating.nickname.trim() || undefined,
      role: creating.role,
      password: creating.password || undefined,
    })
    const lines: { label: string; value: string }[] = []
    if (result.password) lines.push({ label: t("m.88cb83d38a"), value: result.password })
    if (result.space) lines.push({ label: t("m.90b4dda2e7"), value: `${result.space.name}（${result.space.id}）` })
    lines.push({ label: t("m.38ce27d846"), value: t("m.e98e231062") })
    showSecret(t("m.e56cdf18f4", { p0: result.user?.name ?? '' }), lines)
    creating.name = ''
    creating.nickname = ''
    creating.password = ''
    creating.role = 'user'
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.a889286a51"))
  } finally {
    createLoading.value = false
  }
}

function openNicknameDialog(user: UserRecord): void {
  nicknameTarget.value = user
  nicknameValue.value = user.nickname || user.name
  nicknameVisible.value = true
}

async function submitNickname(): Promise<void> {
  if (!nicknameTarget.value) return
  if (nicknameValue.value.trim().length > 64) {
    ElMessage.warning(t("m.cd60316823"))
    return
  }
  nicknameLoading.value = true
  try {
    await patchUser(nicknameTarget.value.id, { nickname: nicknameValue.value.trim() })
    nicknameVisible.value = false
    ElMessage.success(t("m.7e922a45c6"))
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.5badb3ba85"))
  } finally {
    nicknameLoading.value = false
  }
}

function openPasswordDialog(user: UserRecord): void {
  passwordTarget.value = user
  newPassword.value = ''
  passwordVisible.value = true
}

async function submitPassword(): Promise<void> {
  if (!passwordTarget.value) return
  if (newPassword.value.length < 6) {
    ElMessage.warning(t("m.441ea65131"))
    return
  }
  passwordLoading.value = true
  try {
    await changeUserPassword(passwordTarget.value.id, newPassword.value)
    passwordVisible.value = false
    ElMessage.success(t("m.bfad289945"))
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.5badb3ba85"))
  } finally {
    passwordLoading.value = false
  }
}

async function toggleStatus(user: UserRecord): Promise<void> {
  const next = user.disabled ? 'active' : 'disabled'
  try {
    await ElMessageBox.confirm(
      next === 'disabled' ? t("m.578ff7bd8f", { p0: user.name }) : t("m.003b89d79a", { p0: user.name }),
      next === 'disabled' ? t("m.97f02e1635") : t("m.024998c7fa"),
      { type: 'warning' },
    )
    await patchUser(user.id, { status: next })
    ElMessage.success(next === 'disabled' ? t("m.1c1ed981a1") : t("m.b70e8e43e3"))
    await load()
  } catch (err) {
    if (err instanceof Error) ElMessage.error(err.message)
  }
}

async function remove(user: UserRecord): Promise<void> {
  try {
    await ElMessageBox.confirm(t("m.ed5eb262c5"), t("m.10991ce420"), {
      type: 'warning',
      confirmButtonText: t("m.2f4aaddde3"),
      cancelButtonText: t("m.625fb26b4b"),
    })
  } catch {
    return
  }
  try {
    await deleteUser(user.id)
    ElMessage.success(t("m.7f2b4b51c3"))
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.acf0664a54"))
  }
}

onMounted(load)
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h1>{{ t("m.1fd02a90c3") }}</h1>
        <p class="sub"> {{ t("m.169905a92d") }} </p>
      </div>
      <el-button :loading="loading" @click="load">{{ t("m.694fc5efa9") }}</el-button>
    </div>

    <el-card shadow="never">
      <template #header><b>{{ t("m.92d6102974") }}</b></template>
      <el-form label-position="top" class="form-grid">
        <el-form-item :label="t('m.819767ada1')">
          <el-input v-model="creating.name" :placeholder="t('m.c8cc43d4bc')" />
          <div class="field-hint">{{ t("m.9e60b30fc2") }}</div>
        </el-form-item>
        <el-form-item :label="t('m.23eb0e6024')">
          <el-input v-model="creating.nickname" maxlength="64" :placeholder="t('m.e68138b0bb')" />
        </el-form-item>
        <el-form-item :label="t('m.464f3d4ea3')">
          <el-select v-model="creating.role">
            <el-option :label="t('m.c4b266aea4')" value="user" />
            <el-option :label="t('m.69e07784f9')" value="admin" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('m.615660b87b')">
          <el-input v-model="creating.password" type="password" show-password />
        </el-form-item>
        <el-form-item label=" ">
          <el-button type="primary" :loading="createLoading" @click="submitCreate">{{ t("m.d9ac9228e8") }}</el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <el-alert v-if="error" type="error" :closable="false" :title="error" />

    <el-card shadow="never">
      <template #header>
        <div class="toolbar" style="justify-content: space-between">
          <b>{{ t("m.6b045a518d") }}</b>
          <span class="muted">{{ t("m.448e21169f", { p0: users.length }) }}</span>
        </div>
      </template>
      <el-table v-loading="loading" :data="users" style="width: 100%">
        <el-table-column prop="name" :label="t('m.819767ada1')" min-width="120" />
        <el-table-column prop="nickname" :label="t('m.23eb0e6024')" min-width="120" />
        <el-table-column prop="role" :label="t('m.464f3d4ea3')" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="row.role === 'admin' ? 'warning' : 'info'">
              {{ row.role }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="spaceCount" :label="t('m.1a1d03f3dc')" width="80" />
        <el-table-column prop="keyCount" label="key" width="80" />
        <el-table-column prop="createdAt" :label="t('m.eca37cb072')" min-width="170" />
        <el-table-column :label="t('m.3fea7ca76c')" width="90">
          <template #default="{ row }">
            <el-tag v-if="row.disabled" size="small" type="danger">{{ t("m.1c1ed981a1") }}</el-tag>
            <span v-else class="muted">{{ t("m.fd6e80f1e0") }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('m.2b6bc0f293')" width="300" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openNicknameDialog(row)">{{ t("m.ffa35d14ad") }}</el-button>
            <el-button link type="primary" @click="openPasswordDialog(row)">{{ t("m.4907c999f5") }}</el-button>
            <el-button link type="primary" @click="toggleStatus(row)">
              {{ row.disabled ? t("m.7854b52a88") : t("m.710ad08b11") }}
            </el-button>
            <el-button link type="danger" @click="remove(row)">{{ t("m.2f4aaddde3") }}</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog v-model="secretVisible" :title="secret?.title" width="560px">
      <el-alert
        type="warning"
        :closable="false"
        :title="t('m.4302133347')"
        style="margin-bottom: 12px"
      />
      <div v-for="line in secret?.lines" :key="line.label" style="margin-bottom: 12px">
        <div class="muted" style="font-size: 12px">{{ line.label }}</div>
        <div class="toolbar">
          <code class="mono" style="word-break: break-all">{{ line.value }}</code>
          <el-button size="small" @click="copy(line.value)">{{ t("m.79d3abe929") }}</el-button>
        </div>
      </div>
      <template #footer>
        <el-button type="primary" @click="secretVisible = false">{{ t("m.877070985a") }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="nicknameVisible" :title="t('m.ffa35d14ad')" width="440px">
      <p class="muted" style="margin-top: 0">
        {{ t("m.819767ada1") }}：{{ nicknameTarget?.name }}（{{ t("m.9e60b30fc2") }}）
      </p>
      <el-input
        v-model="nicknameValue"
        maxlength="64"
        :placeholder="t('m.e68138b0bb')"
        @keyup.enter="submitNickname"
      />
      <template #footer>
        <el-button @click="nicknameVisible = false">{{ t("m.625fb26b4b") }}</el-button>
        <el-button type="primary" :loading="nicknameLoading" @click="submitNickname">{{ t("m.be5fbbe34c") }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="passwordVisible" :title="t('m.6bfc44333e')" width="440px">
      <p class="muted" style="margin-top: 0"> {{ t("m.84d9490c25", { p0: passwordTarget?.name }) }} </p>
      <el-input
        v-model="newPassword"
        type="password"
        show-password
        :placeholder="t('m.78aaf61b43')"
        @keyup.enter="submitPassword"
      />
      <template #footer>
        <el-button @click="passwordVisible = false">{{ t("m.625fb26b4b") }}</el-button>
        <el-button type="primary" :loading="passwordLoading" @click="submitPassword">{{ t("m.be5fbbe34c") }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.field-hint {
  margin-top: 4px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.4;
}
</style>
