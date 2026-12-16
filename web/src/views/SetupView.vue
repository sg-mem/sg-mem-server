<script setup lang="ts">
import { t } from '@/i18n'
import LocaleSwitcher from '@/components/LocaleSwitcher.vue'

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
    error.value = t("m.441ea65131")
    return
  }
  if (password.value !== confirm.value) {
    error.value = t("m.6046d6429b")
    return
  }
  submitting.value = true
  error.value = ''
  try {
    await initAdminRequest(account, password.value)
    await session.signIn(account, password.value)
    ElMessage.success(t("m.d8b16fb74d"))
    await router.replace('/')
  } catch (err) {
    error.value = err instanceof Error ? err.message : t("m.a889286a51")
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="auth-wrap">
    <div class="auth-locale"><LocaleSwitcher /></div>
    <div class="auth-card">
      <template v-if="session.hasAdmin">
        <h1>{{ t("m.edff3e7233") }}</h1>
        <p class="sub"> {{ t("m.e8e9186f3b") }} </p>
        <el-button
          v-if="session.isLoggedIn"
          type="primary"
          style="width: 100%"
          @click="router.replace('/')"
        >
          {{ t("m.2f64e30f5c") }}
        </el-button>
        <el-button
          v-else
          type="primary"
          style="width: 100%"
          @click="router.replace({ name: 'login' })"
        >
          {{ t("m.b4b851b1ce") }}
        </el-button>
        <p class="sub" style="margin: 16px 0 6px">{{ t("m.d7c2c5a001") }}</p>
        <pre class="auth-code">python3 server/memory_server.py \
  --data-dir ~/sg-mem --reset-admin-password admin</pre>
        <div class="auth-foot">{{ t("m.0486d116ef") }}</div>
      </template>

      <template v-else>
        <h1>{{ t("m.c97f62c39d") }}</h1>
        <p class="sub">{{ t("m.c36a0397d6") }}</p>
        <el-form label-position="top" @submit.prevent="submit">
          <el-form-item :label="t('m.dcd916442d')">
            <el-input v-model="name" placeholder="admin" autocomplete="username" />
          </el-form-item>
          <el-form-item :label="t('m.5f2e62b617')">
            <el-input
              v-model="password"
              type="password"
              show-password
              autocomplete="new-password"
              @keyup.enter="submit"
            />
          </el-form-item>
          <el-form-item :label="t('m.3fbdde139c')">
            <el-input
              v-model="confirm"
              type="password"
              show-password
              autocomplete="new-password"
              @keyup.enter="submit"
            />
          </el-form-item>
          <el-button type="primary" native-type="submit" :loading="submitting" style="width: 100%"> {{ t("m.aeb8e8aaf9") }} </el-button>
          <p v-if="error" class="error-text">{{ error }}</p>
        </el-form>
        <div class="auth-foot">{{ t("m.986de9c06b") }}</div>
      </template>
    </div>
  </div>
</template>
