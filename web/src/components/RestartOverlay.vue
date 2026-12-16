<script setup lang="ts">
import { t } from '@/i18n'


import { Loading } from '@element-plus/icons-vue'

defineProps<{
  visible: boolean
  message?: string
}>()
</script>

<template>
  <Teleport to="body">
    <div v-if="visible" class="restart-mask">
      <div class="restart-card">
        <el-icon class="is-loading" :size="26"><Loading /></el-icon>
        <b>{{ t("m.de80f75b0f") }}</b>
        <p class="muted">{{ message || t("m.c702aabae8") }}</p>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.restart-mask {
  position: fixed;
  inset: 0;
  z-index: 3000;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(15, 23, 42, 0.42);
  backdrop-filter: blur(2px);
}

.restart-card {
  width: 340px;
  padding: 22px 24px;
  background: #fff;
  border-radius: 14px;
  box-shadow: 0 18px 50px rgba(15, 23, 42, 0.18);
  text-align: center;
  display: flex;
  flex-direction: column;
  gap: 8px;
  align-items: center;
}

.restart-card p {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
}
</style>
