<script setup lang="ts">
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

const creating = reactive({ name: '', role: 'user', password: '' })
const createLoading = ref(false)

const secretVisible = ref(false)
const secret = ref<Secret | null>(null)

const passwordVisible = ref(false)
const passwordTarget = ref<UserRecord | null>(null)
const newPassword = ref('')
const passwordLoading = ref(false)

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const result = await listUsers()
    users.value = result.users
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载失败'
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
    ElMessage.success('已复制')
  } catch {
    ElMessage.warning('浏览器拒绝访问剪贴板，请手动选中复制')
  }
}

async function submitCreate(): Promise<void> {
  if (!creating.name.trim()) {
    ElMessage.warning('请输入账号')
    return
  }
  if (creating.password && creating.password.length < 6) {
    ElMessage.warning('密码至少 6 位')
    return
  }
  createLoading.value = true
  try {
    const result = await createUser({
      name: creating.name.trim(),
      role: creating.role,
      password: creating.password || undefined,
    })
    const lines: { label: string; value: string }[] = []
    if (result.password) lines.push({ label: '登录密码（只显示一次）', value: result.password })
    if (result.space) lines.push({ label: '初始空间', value: `${result.space.name}（${result.space.id}）` })
    lines.push({ label: '下一步', value: '用户登录后台后，在「我的密钥」里自行新建 key' })
    showSecret(`已创建用户 ${result.user?.name ?? ''}`, lines)
    creating.name = ''
    creating.password = ''
    creating.role = 'user'
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '创建失败')
  } finally {
    createLoading.value = false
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
    ElMessage.warning('密码至少 6 位')
    return
  }
  passwordLoading.value = true
  try {
    await changeUserPassword(passwordTarget.value.id, newPassword.value)
    passwordVisible.value = false
    ElMessage.success('登录密码已修改，API key 不变')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '修改失败')
  } finally {
    passwordLoading.value = false
  }
}

async function toggleStatus(user: UserRecord): Promise<void> {
  const next = user.disabled ? 'active' : 'disabled'
  try {
    await ElMessageBox.confirm(
      next === 'disabled' ? `禁用「${user.name}」后其所有 key 立即失效，确认？` : `恢复「${user.name}」？`,
      next === 'disabled' ? '禁用用户' : '恢复用户',
      { type: 'warning' },
    )
    await patchUser(user.id, { status: next })
    ElMessage.success(next === 'disabled' ? '已禁用' : '已恢复')
    await load()
  } catch (err) {
    if (err instanceof Error) ElMessage.error(err.message)
  }
}

async function remove(user: UserRecord): Promise<void> {
  try {
    await ElMessageBox.confirm('删除后该用户不能再登录；仍是空间 owner 时会被拒绝。确认删除？', '删除用户', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  try {
    await deleteUser(user.id)
    ElMessage.success('用户已删除')
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '删除失败')
  }
}

onMounted(load)
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h1>用户</h1>
        <p class="sub">
          用户是全局账号：可登录后台、属于多个空间；client API / MCP 使用各用户自己的 key。
        </p>
      </div>
      <el-button :loading="loading" @click="load">刷新</el-button>
    </div>

    <el-card shadow="never">
      <template #header><b>新建用户</b></template>
      <el-form label-position="top" class="form-grid">
        <el-form-item label="账号">
          <el-input v-model="creating.name" placeholder="例如 alice" />
        </el-form-item>
        <el-form-item label="角色">
          <el-select v-model="creating.role">
            <el-option label="user（普通用户）" value="user" />
            <el-option label="admin（管理员）" value="admin" />
          </el-select>
        </el-form-item>
        <el-form-item label="登录密码（可选，留空自动生成）">
          <el-input v-model="creating.password" type="password" show-password />
        </el-form-item>
        <el-form-item label=" ">
          <el-button type="primary" :loading="createLoading" @click="submitCreate">创建</el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <el-alert v-if="error" type="error" :closable="false" :title="error" />

    <el-card shadow="never">
      <template #header>
        <div class="toolbar" style="justify-content: space-between">
          <b>用户列表</b>
          <span class="muted">{{ users.length }} 个账号</span>
        </div>
      </template>
      <el-table v-loading="loading" :data="users" style="width: 100%">
        <el-table-column prop="name" label="账号" min-width="120" />
        <el-table-column prop="role" label="角色" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="row.role === 'admin' ? 'warning' : 'info'">
              {{ row.role }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="spaceCount" label="空间" width="80" />
        <el-table-column prop="keyCount" label="key" width="80" />
        <el-table-column prop="createdAt" label="创建时间" min-width="170" />
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag v-if="row.disabled" size="small" type="danger">已禁用</el-tag>
            <span v-else class="muted">正常</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="230" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openPasswordDialog(row)">改密码</el-button>
            <el-button link type="primary" @click="toggleStatus(row)">
              {{ row.disabled ? '启用' : '禁用' }}
            </el-button>
            <el-button link type="danger" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog v-model="secretVisible" :title="secret?.title" width="560px">
      <el-alert
        type="warning"
        :closable="false"
        title="以下信息只显示这一次，请立即复制保存。"
        style="margin-bottom: 12px"
      />
      <div v-for="line in secret?.lines" :key="line.label" style="margin-bottom: 12px">
        <div class="muted" style="font-size: 12px">{{ line.label }}</div>
        <div class="toolbar">
          <code class="mono" style="word-break: break-all">{{ line.value }}</code>
          <el-button size="small" @click="copy(line.value)">复制</el-button>
        </div>
      </div>
      <template #footer>
        <el-button type="primary" @click="secretVisible = false">我已保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="passwordVisible" title="修改登录密码" width="440px">
      <p class="muted" style="margin-top: 0">
        {{ passwordTarget?.name }} · 只改后台登录密码，其 API key 不变。
      </p>
      <el-input
        v-model="newPassword"
        type="password"
        show-password
        placeholder="新密码（至少 6 位）"
        @keyup.enter="submitPassword"
      />
      <template #footer>
        <el-button @click="passwordVisible = false">取消</el-button>
        <el-button type="primary" :loading="passwordLoading" @click="submitPassword">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>
