<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'

import { changeMyPassword, fetchMe } from '@/api'
import type { MeInfo } from '@/api/types'
import { useSessionStore } from '@/stores/session'

const session = useSessionStore()
const me = ref<MeInfo | null>(null)
const loading = ref(false)
const error = ref('')

const form = reactive({ oldPassword: '', password: '', confirm: '' })
const saving = ref(false)

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    me.value = await fetchMe()
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载失败'
  } finally {
    loading.value = false
  }
}

async function submit(): Promise<void> {
  if (!form.password || form.password.length < 6) {
    ElMessage.warning('新密码至少 6 位')
    return
  }
  if (form.password !== form.confirm) {
    ElMessage.warning('两次输入的新密码不一致')
    return
  }
  saving.value = true
  try {
    await changeMyPassword(form.oldPassword, form.password)
    form.oldPassword = ''
    form.password = ''
    form.confirm = ''
    ElMessage.success('密码已更新；API key 不受影响')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '修改失败')
  } finally {
    saving.value = false
  }
}

onMounted(async () => {
  await load()
  await session.refresh()
})
</script>

<template>
  <div v-loading="loading" class="page">
    <h2>账号</h2>
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />

    <el-descriptions v-if="me" :column="2" border class="block">
      <el-descriptions-item label="账号">{{ me.user.name }}</el-descriptions-item>
      <el-descriptions-item label="角色">
        {{ me.isSystemAdmin ? '系统管理员' : '普通成员' }}
      </el-descriptions-item>
      <el-descriptions-item label="我的空间">{{ me.spaces.length }}</el-descriptions-item>
      <el-descriptions-item label="有效 key">{{ me.keyCount }}</el-descriptions-item>
    </el-descriptions>

    <el-card class="block" header="修改登录密码">
      <el-form label-position="top" style="max-width: 420px">
        <el-form-item label="当前密码">
          <el-input v-model="form.oldPassword" type="password" show-password />
        </el-form-item>
        <el-form-item label="新密码（至少 6 位）">
          <el-input v-model="form.password" type="password" show-password />
        </el-form-item>
        <el-form-item label="再输一次">
          <el-input v-model="form.confirm" type="password" show-password @keyup.enter="submit" />
        </el-form-item>
        <el-button type="primary" :loading="saving" @click="submit">保存</el-button>
      </el-form>
    </el-card>
  </div>
</template>

<style scoped>
.block {
  margin: 18px 0;
}
</style>
