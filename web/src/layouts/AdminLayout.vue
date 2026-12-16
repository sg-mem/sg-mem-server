<script setup lang="ts">
import { t } from '@/i18n'

import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ChatDotRound,
  DataAnalysis,
  FolderOpened,
  UserFilled,
  Key,
  Menu as MenuIcon,
  Setting,
  Search,
  SwitchButton,
  User,
  Van,
} from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import LocaleSwitcher from '@/components/LocaleSwitcher.vue'

import { useSessionStore } from '@/stores/session'
import { useSpaceStore } from '@/stores/space'

const route = useRoute()
const router = useRouter()
const session = useSessionStore()
const space = useSpaceStore()

const workItems = computed(() => [
  { path: '/', label: t("m.86385379cf"), icon: DataAnalysis },
  { path: '/contents', label: t("m.7e997eab2f"), icon: FolderOpened },
  { path: '/soul', label: t("m.d341ee8e02"), icon: UserFilled },
  { path: '/search', label: t("m.d5b35e0235"), icon: Search },
  { path: '/bot', label: 'Agent Bot', icon: ChatDotRound },
  { path: '/decision', label: t("m.5fd3a15c36"), icon: Van },
])

const manageItems = computed(() => {
  if (!space.currentId) return []
  const base = `/spaces/${space.currentId}`
  return [
    { path: `${base}?tab=overview`, label: t("m.29a3759428"), icon: DataAnalysis },
    { path: `${base}?tab=members`, label: t("m.cfe4e50896"), icon: User },
    { path: `${base}?tab=settings`, label: t("m.2c491fe958"), icon: Setting },
    { path: `${base}?tab=models`, label: t("m.36e1a22ae3"), icon: Setting },
    { path: `${base}?tab=rules`, label: t("m.054fb09083"), icon: MenuIcon },
    { path: `${base}?tab=distill`, label: t("m.f2b2cd4805"), icon: DataAnalysis },
  ]
})

const activePath = computed(() => {
  if (route.name === 'space-detail') {
    return `${route.path}?tab=${String(route.query.tab || 'overview')}`
  }
  return route.path
})

const isAdmin = computed(() => session.user?.role === 'admin')

function onSpaceChange(value: string): void {
  space.select(value)
  ElMessage.success(t("m.428c41b7b4"))
  if (route.name === 'space-detail') {
    void router.replace({ name: 'space-detail', params: { id: value }, query: route.query })
    return
  }
  window.location.reload()
}

function go(path: string): void {
  void router.push(path)
}

async function handleUserCommand(command: string): Promise<void> {
  if (command === 'logout') {
    try {
      await session.signOut()
      ElMessage.success(t("m.4113d391c3"))
    } catch (error) {
      ElMessage.error(error instanceof Error ? error.message : t("m.e31ebb65cf"))
    }
    await router.replace({ name: 'login' })
    return
  }
  await router.push(command)
}
</script>

<template>
  <el-container class="shell">
    <el-aside width="228px" class="sidebar">
      <div class="space-box">
        <div class="space-label">{{ t("m.418beac7e4") }}</div>
        <el-select
          v-if="space.spaces.length"
          :model-value="space.currentId"
          class="space-select"
          :placeholder="t('m.bd5f3d189b')"
          @change="onSpaceChange"
        >
          <el-option v-for="item in space.spaces" :key="item.id" :label="item.name" :value="item.id" />
        </el-select>
        <el-button v-else text type="primary" @click="go('/spaces')">{{ t("m.4fdf8fdf0a") }}</el-button>
        <div class="space-meta">
          {{ space.current?.role ?? '' }}
          <template v-if="space.current?.memoryAccess"> {{ t("m.4fbdade5c6", { p0: space.current.memoryAccess }) }}</template>
        </div>
      </div>

      <el-menu :default-active="activePath" router class="menu">
        <div class="menu-group">{{ t("m.1bb3393452") }}</div>
        <el-menu-item v-for="item in workItems" :key="item.path" :index="item.path">
          <el-icon><component :is="item.icon" /></el-icon>
          <span>{{ item.label }}</span>
        </el-menu-item>

        <template v-if="manageItems.length">
          <div class="menu-group">{{ t("m.7f6b69a7c1") }}</div>
          <el-menu-item v-for="item in manageItems" :key="item.path" :index="item.path">
            <el-icon><component :is="item.icon" /></el-icon>
            <span>{{ item.label }}</span>
          </el-menu-item>
        </template>

        <div class="menu-group">{{ t("m.accc25662a") }}</div>
        <el-menu-item index="/spaces">
          <el-icon><Van /></el-icon>
          <span>{{ t("m.73b96f861d") }}</span>
        </el-menu-item>
        <el-menu-item index="/keys">
          <el-icon><Key /></el-icon>
          <span>{{ t("m.cb680da898") }}</span>
        </el-menu-item>
      </el-menu>
    </el-aside>

    <el-container>
      <el-header class="topbar">
        <div class="topbar-title">{{ route.meta.titleKey ? t(route.meta.titleKey) : t("m.86385379cf") }}</div>
        <div class="toolbar">
          <LocaleSwitcher persist />
          <el-button v-if="isAdmin" type="primary" plain @click="go('/platform')"> {{ t("m.06778dbf05") }} </el-button>
          <el-dropdown trigger="click" @command="handleUserCommand">
            <span class="user-trigger">
              <el-icon><User /></el-icon>
              {{ session.user?.nickname || session.user?.name }}
              <el-tag v-if="isAdmin" size="small" effect="plain" type="warning">{{ t("m.b1dae9bc5c") }}</el-tag>
            </span>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="/spaces">{{ t("m.0c62bc2620") }}</el-dropdown-item>
                <el-dropdown-item command="/keys">{{ t("m.cb680da898") }}</el-dropdown-item>
                <el-dropdown-item command="/account">{{ t("m.2695018e1c") }}</el-dropdown-item>
                <el-dropdown-item divided command="logout">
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

.space-box {
  padding: 10px 12px;
  border: 1px solid var(--sgm-line);
  border-radius: 12px;
  background: #f8fafc;
}

.space-label {
  font-size: 11px;
  color: var(--sgm-muted);
  letter-spacing: 0.04em;
  margin-bottom: 6px;
}

.space-select {
  width: 100%;
}

.space-meta {
  margin-top: 6px;
  font-size: 12px;
  color: var(--sgm-muted);
  min-height: 16px;
}

.menu {
  border-right: none;
  flex: 1;
  overflow: auto;
}

.menu-group {
  padding: 12px 12px 4px;
  font-size: 11px;
  color: var(--sgm-muted);
  letter-spacing: 0.04em;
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
  color: var(--sgm-text);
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
