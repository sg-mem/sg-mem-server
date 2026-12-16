<script setup lang="ts">
import { t } from '@/i18n'

import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'

import { changeMyPassword, fetchMe, updateMyNickname } from '@/api'
import type { MeInfo } from '@/api/types'
import { useSessionStore } from '@/stores/session'

const session = useSessionStore()
const me = ref<MeInfo | null>(null)
const loading = ref(false)
const error = ref('')

const form = reactive({ oldPassword: '', password: '', confirm: '' })
const saving = ref(false)

const nicknameVisible = ref(false)
const nicknameValue = ref('')
const nicknameSaving = ref(false)

function openNickname(): void {
  nicknameValue.value = me.value?.user.nickname || me.value?.user.name || ''
  nicknameVisible.value = true
}

async function submitNickname(): Promise<void> {
  if (nicknameValue.value.trim().length > 64) {
    ElMessage.warning(t("m.cd60316823"))
    return
  }
  nicknameSaving.value = true
  try {
    await updateMyNickname(nicknameValue.value.trim())
    nicknameVisible.value = false
    ElMessage.success(t("m.7e922a45c6"))
    await load()
    await session.refresh()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.5badb3ba85"))
  } finally {
    nicknameSaving.value = false
  }
}

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    me.value = await fetchMe()
  } catch (err) {
    error.value = err instanceof Error ? err.message : t("m.866b795eae")
  } finally {
    loading.value = false
  }
}

async function submit(): Promise<void> {
  if (!form.password || form.password.length < 6) {
    ElMessage.warning(t("m.319b226a64"))
    return
  }
  if (form.password !== form.confirm) {
    ElMessage.warning(t("m.b512c27e95"))
    return
  }
  saving.value = true
  try {
    await changeMyPassword(form.oldPassword, form.password)
    form.oldPassword = ''
    form.password = ''
    form.confirm = ''
    ElMessage.success(t("m.efdc5847ab"))
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : t("m.5badb3ba85"))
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
    <h2>{{ t("m.7035c62fb0") }}</h2>
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />

    <el-descriptions v-if="me" :column="2" border class="block">
      <el-descriptions-item :label="t('m.f13299668a')">{{ me.user.name }}</el-descriptions-item>
      <el-descriptions-item :label="t('m.23eb0e6024')">
        {{ me.user.nickname || me.user.name }}
        <el-button link type="primary" style="margin-left: 8px" @click="openNickname">
          {{ t("m.ffa35d14ad") }}
        </el-button>
      </el-descriptions-item>
      <el-descriptions-item :label="t('m.464f3d4ea3')">
        {{ me.isSystemAdmin ? t("m.181f1ab4e4") : t("m.4062ba9e5b") }}
      </el-descriptions-item>
      <el-descriptions-item :label="t('m.0c62bc2620')">{{ me.spaces.length }}</el-descriptions-item>
      <el-descriptions-item :label="t('m.2f4d60d114')">{{ me.keyCount }}</el-descriptions-item>
    </el-descriptions>

    <el-card class="block" :header="t('m.6bfc44333e')">
      <el-form label-position="top" style="max-width: 420px">
        <el-form-item :label="t('m.a806ce954b')">
          <el-input v-model="form.oldPassword" type="password" show-password />
        </el-form-item>
        <el-form-item :label="t('m.78aaf61b43')">
          <el-input v-model="form.password" type="password" show-password />
        </el-form-item>
        <el-form-item :label="t('m.33372d21a0')">
          <el-input v-model="form.confirm" type="password" show-password @keyup.enter="submit" />
        </el-form-item>
        <el-button type="primary" :loading="saving" @click="submit">{{ t("m.be5fbbe34c") }}</el-button>
      </el-form>
    </el-card>

    <el-dialog v-model="nicknameVisible" :title="t('m.ffa35d14ad')" width="440px">
      <p class="muted" style="margin-top: 0">
        {{ t("m.f13299668a") }}：{{ me?.user.name }}
      </p>
      <el-input
        v-model="nicknameValue"
        maxlength="64"
        :placeholder="t('m.e68138b0bb')"
        @keyup.enter="submitNickname"
      />
      <template #footer>
        <el-button @click="nicknameVisible = false">{{ t("m.625fb26b4b") }}</el-button>
        <el-button type="primary" :loading="nicknameSaving" @click="submitNickname">{{ t("m.be5fbbe34c") }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.block {
  margin: 18px 0;
}
</style>
