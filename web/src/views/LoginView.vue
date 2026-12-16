<script setup lang="ts">
import { t } from '@/i18n'
import LocaleSwitcher from '@/components/LocaleSwitcher.vue'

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
    error.value = t("m.221ebccf8d")
    return
  }
  submitting.value = true
  error.value = ''
  try {
    await session.signIn(name.value.trim(), password.value)
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/'
    await router.replace(redirect)
  } catch (err) {
    error.value = err instanceof Error ? err.message : t("m.b6076a055f")
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="auth-wrap">
    <div class="auth-locale"><LocaleSwitcher /></div>
    <div class="auth-card">
      <h1>{{ t("m.2ab931a6e2") }}</h1>
      <p class="sub">{{ t("m.d4f3fc55f0") }}</p>
      <el-form label-position="top" @submit.prevent="submit">
        <el-form-item :label="t('m.dcd916442d')">
          <el-input v-model="name" autocomplete="username" @keyup.enter="submit" />
        </el-form-item>
        <el-form-item :label="t('m.a810520460')">
          <el-input
            v-model="password"
            type="password"
            show-password
            autocomplete="current-password"
            @keyup.enter="submit"
          />
        </el-form-item>
        <el-button type="primary" native-type="submit" :loading="submitting" style="width: 100%"> {{ t("m.402d19e50f") }} </el-button>
        <p v-if="error" class="error-text">{{ error }}</p>
      </el-form>
      <div class="auth-foot">
        {{ t("m.fbc190de96") }}<router-link :to="{ name: 'setup' }">{{ t("m.ddad258329") }}</router-link>
      </div>
    </div>
  </div>
</template>
