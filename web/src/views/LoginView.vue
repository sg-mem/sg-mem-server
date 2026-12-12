<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { useSessionStore } from '@/stores/session'

const route = useRoute()
const router = useRouter()
const session = useSessionStore()

const name = ref('admin')
const password = ref('')
const submitting = ref(false)
const error = ref('')

async function submit(): Promise<void> {
  if (!name.value.trim() || !password.value) {
    error.value = '请输入管理员账号和密码'
    return
  }
  submitting.value = true
  error.value = ''
  try {
    await session.signIn(name.value.trim(), password.value)
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/'
    await router.replace(redirect)
  } catch (err) {
    error.value = err instanceof Error ? err.message : '登录失败'
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="auth-wrap">
    <div class="auth-card">
      <h1>sg-mem 管理台</h1>
      <p class="sub">使用管理员账号登录。会话保存在 HttpOnly Cookie，8 小时后或服务重启后需重新登录。</p>
      <el-form label-position="top" @submit.prevent="submit">
        <el-form-item label="管理员账号">
          <el-input v-model="name" autocomplete="username" @keyup.enter="submit" />
        </el-form-item>
        <el-form-item label="密码">
          <el-input
            v-model="password"
            type="password"
            show-password
            autocomplete="current-password"
            @keyup.enter="submit"
          />
        </el-form-item>
        <el-button type="primary" native-type="submit" :loading="submitting" style="width: 100%">
          登录
        </el-button>
        <p v-if="error" class="error-text">{{ error }}</p>
      </el-form>
      <div class="auth-foot">
        还没初始化管理员？<router-link :to="{ name: 'setup' }">打开初始化</router-link>
      </div>
    </div>
  </div>
</template>
