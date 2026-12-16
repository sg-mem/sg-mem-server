<script setup lang="ts">
import { t } from '@/i18n'

import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  DataAnalysis,
  Delete,
  Document,
  Monitor,
  Setting,
  SwitchButton,
  User,
  Van,
} from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import LocaleSwitcher from '@/components/LocaleSwitcher.vue'

import { useSessionStore } from '@/stores/session'

const route = useRoute()
const router = useRouter()
const session = useSessionStore()

const items = computed(() => [
  { path: '/platform', label: t("m.36b8f9e771"), icon: DataAnalysis },
  { path: '/platform/spaces', label: t("m.e876b943e0"), icon: Van },
  { path: '/platform/users', label: t("m.7d94de1cdb"), icon: User },
  { path: '/platform/trash', label: t("m.2896bd79f2"), icon: Delete },
  { path: '/platform/audit', label: t("m.a722bf4356"), icon: Document },
  { path: '/platform/observability', label: t("m.2fa3f46e6f"), icon: Monitor },
  { path: '/platform/settings', label: t("m.1409769510"), icon: Setting },
])

const activePath = computed(() => (route.path === '/platform/' ? '/platform' : route.path))

async function backToSpace(): Promise<void> {
  await router.push({ name: 'space-overview' })
}

async function logout(): Promise<void> {
  try {
    await session.signOut()
    ElMessage.success(t("m.4113d391c3"))
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : t("m.e31ebb65cf"))
  }
  await router.replace({ name: 'login' })
}
</script>

<template>
  <el-container class="shell">
    <el-aside width="228px" class="sidebar">
      <div class="brand">
        <div class="brand-title">{{ t("m.06778dbf05") }}</div>
        <el-tag size="small" type="warning" effect="plain">{{ t("m.181f1ab4e4") }}</el-tag>
      </div>
      <el-menu :default-active="activePath" router class="menu">
        <el-menu-item v-for="item in items" :key="item.path" :index="item.path">
          <el-icon><component :is="item.icon" /></el-icon>
          <span>{{ item.label }}</span>
        </el-menu-item>
      </el-menu>
      <div class="sidebar-foot muted">{{ t("m.48bd56dbf1") }}</div>
    </el-aside>

    <el-container>
      <el-header class="topbar">
        <div class="topbar-title">{{ route.meta.titleKey ? t(route.meta.titleKey) : t("m.06778dbf05") }}</div>
        <div class="toolbar">
          <LocaleSwitcher persist />
          <el-button @click="backToSpace">{{ t("m.76fa59f442") }}</el-button>
          <el-dropdown trigger="click" @command="logout">
            <span class="user-trigger">
              <el-icon><User /></el-icon>
              {{ session.user?.nickname || session.user?.name }}
            </span>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="logout">
                  <el-icon><SwitchButton /></el-icon> {{ t("m.44efd179aa") }}
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </el-header>
      <el-main class="main">
        <RouterView />
      </el-main>
    </el-container>
  </el-container>
</template>

<style scoped>
.shell {
  height: 100%;
}

.sidebar {
  display: flex;
  flex-direction: column;
  background: #fff;
  border-right: 1px solid var(--sgm-line);
  padding: 14px 10px;
  gap: 10px;
}

.brand {
  padding: 10px 12px;
  border: 1px solid var(--sgm-line);
  border-radius: 12px;
  background: #fffbeb;
}

.brand-title {
  font-size: 15px;
  font-weight: 700;
  margin-bottom: 6px;
}

.menu {
  border-right: none;
  flex: 1;
}

.menu :deep(.el-menu-item) {
  height: 40px;
  border-radius: 10px;
  margin: 2px 0;
}

.menu :deep(.el-menu-item.is-active) {
  background: var(--sgm-accent-soft);
  color: var(--sgm-accent);
}

.sidebar-foot {
  font-size: 12px;
  padding: 4px 10px;
}

.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 58px;
  background: #fff;
  border-bottom: 1px solid var(--sgm-line);
  padding: 0 22px;
}

.topbar-title {
  font-size: 15px;
  font-weight: 600;
}

.toolbar {
  display: flex;
  align-items: center;
  gap: 14px;
}

.user-trigger {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
  outline: none;
}

.main {
  padding: 22px;
  overflow: auto;
}

@media (max-width: 860px) {
  .sidebar {
    display: none;
  }
  .main {
    padding: 16px 12px;
  }
}
</style>
