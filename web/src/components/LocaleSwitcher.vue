<script setup lang="ts">
import { updateMyLocale } from '@/api'
import { LOCALE_LABELS, SUPPORTED_LOCALES, locale, setLocale } from '@/i18n'

const props = defineProps<{ persist?: boolean }>()
const options = SUPPORTED_LOCALES.map((code) => ({ value: code, label: LOCALE_LABELS[code] }))

async function onChange(value: unknown): Promise<void> {
  const code = setLocale(value)
  if (!props.persist) return
  try {
    await updateMyLocale(code)
  } catch {
    // 服务不可用时只保留本地偏好
  }
}
</script>

<template>
  <el-select
    class="locale-switcher"
    :model-value="locale"
    size="small"
    aria-label="Language"
    @update:model-value="onChange"
  >
    <el-option v-for="item in options" :key="item.value" :label="item.label" :value="item.value" />
  </el-select>
</template>

<style scoped>
.locale-switcher {
  width: 118px;
}
</style>
