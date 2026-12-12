<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'

import { initAdminRequest } from '@/api'
import { useSessionStore } from '@/stores/session'

const router = useRouter()
const session = useSessionStore()

const name = ref('admin')
const password = ref('')
const confirm = ref('')
const submitting = ref(false)
const error = ref('')


async function submit(): Promise<void> {
  const account = name.value.trim() || 'admin'
  if (password.value.length < 6) {
    error.value = '密码至少 6 位'
    return
  }
  if (password.value !== confirm.value) {
    error.value = '两次输入的密码不一致'
    return
  }
  submitting.value = true
  error.value = ''
  try {
    await initAdminRequest(account, password.value)
    await session.signIn(account, password.value)
    ElMessage.success('管理员已创建，已自动登录')
    await router.replace('/')
  } catch (err) {
    error.value = err instanceof Error ? err.message : '创建失败'
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="auth-wrap">
    <div class="auth-card">
      <template v-if="session.hasAdmin">
        <h1>初始化已完成</h1>
        <p class="sub">
          本服务已有管理员账号，无需再次初始化。配置项（记忆库目录、检索、LLM、管理员密码）登录后在「设置」页修改。
        </p>
        <el-button
          v-if="session.isLoggedIn"
          type="primary"
          style="width: 100%"
          @click="router.replace('/')"
        >
          进入管理台
        </el-button>
        <el-button
          v-else
          type="primary"
          style="width: 100%"
          @click="router.replace({ name: 'login' })"
        >
          去登录
        </el-button>
        <p class="sub" style="margin: 16px 0 6px">忘记密码？在服务器上执行（数据目录按实际填）：</p>
        <pre class="auth-code">python3 server/memory_server.py \
  --data-dir ~/sg-mem --reset-admin-password admin</pre>
        <div class="auth-foot">按提示输入两次新密码即可登录；只改登录密码，用户 API token 不受影响。</div>
      </template>

      <template v-else>
        <h1>初始化管理员</h1>
        <p class="sub">首次使用：创建管理员账号后即可进入管理台。密码同时用于后台登录。</p>
        <el-form label-position="top" @submit.prevent="submit">
          <el-form-item label="管理员账号">
            <el-input v-model="name" placeholder="admin" autocomplete="username" />
          </el-form-item>
          <el-form-item label="登录密码（至少 6 位）">
            <el-input
              v-model="password"
              type="password"
              show-password
              autocomplete="new-password"
              @keyup.enter="submit"
            />
          </el-form-item>
          <el-form-item label="确认密码">
            <el-input
              v-model="confirm"
              type="password"
              show-password
              autocomplete="new-password"
              @keyup.enter="submit"
            />
          </el-form-item>
          <el-button type="primary" native-type="submit" :loading="submitting" style="width: 100%">
            创建并登录
          </el-button>
          <p v-if="error" class="error-text">{{ error }}</p>
        </el-form>
        <div class="auth-foot">初始化只允许在本机或内网地址访问时进行。</div>
      </template>
    </div>
  </div>
</template>
