<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ChatDotRound,
  DataAnalysis,
  Delete,
  Menu as MenuIcon,
  Setting,
  Search,
  SwitchButton,
  User,
  Van,
} from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'

import { useSessionStore } from '@/stores/session'
import { useSpaceStore } from '@/stores/space'

const route = useRoute()
const router = useRouter()
const session = useSessionStore()
const space = useSpaceStore()

const workItems = [
  { path: '/', label: '概览', icon: DataAnalysis },
  { path: '/search', label: '记忆检索', icon: Search },
  { path: '/bot', label: 'Agent Bot', icon: ChatDotRound },
  { path: '/decision', label: '决策', icon: Van },
]

const manageItems = computed(() => {
  if (!space.currentId) return []
  const base = `/spaces/${space.currentId}`
  return [
    { path: `${base}?tab=overview`, label: '空间信息', icon: DataAnalysis },
    { path: `${base}?tab=members`, label: '成员与权限', icon: User },
    { path: `${base}?tab=settings`, label: '空间设置', icon: Setting },
    { path: `${base}?tab=models`, label: '模型服务', icon: Setting },
    { path: `${base}?tab=rules`, label: '空间规则', icon: MenuIcon },
    { path: `${base}?tab=distill`, label: '蒸馏审批', icon: DataAnalysis },
    { path: `${base}?tab=danger`, label: '危险区', icon: Delete },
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
  ElMessage.success('已切换空间')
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
      ElMessage.success('已退出登录')
    } catch (error) {
      ElMessage.error(error instanceof Error ? error.message : '退出失败')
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
        <div class="space-label">当前空间</div>
        <el-select
          v-if="space.spaces.length"
          :model-value="space.currentId"
          class="space-select"
          placeholder="选择空间"
          @change="onSpaceChange"
        >
          <el-option v-for="item in space.spaces" :key="item.id" :label="item.name" :value="item.id" />
        </el-select>
        <el-button v-else text type="primary" @click="go('/spaces')">还没有空间，去创建</el-button>
        <div class="space-meta">
          {{ space.current?.role ?? '' }}
          <template v-if="space.current?.memoryAccess"> · 记忆范围 {{ space.current.memoryAccess }}</template>
        </div>
      </div>

      <el-menu :default-active="activePath" router class="menu">
        <div class="menu-group">工作台</div>
        <el-menu-item v-for="item in workItems" :key="item.path" :index="item.path">
          <el-icon><component :is="item.icon" /></el-icon>
          <span>{{ item.label }}</span>
        </el-menu-item>

        <template v-if="manageItems.length">
          <div class="menu-group">当前空间管理</div>
          <el-menu-item v-for="item in manageItems" :key="item.path" :index="item.path">
            <el-icon><component :is="item.icon" /></el-icon>
            <span>{{ item.label }}</span>
          </el-menu-item>
        </template>
      </el-menu>

      <div class="sidebar-foot muted">
        <router-link to="/spaces">空间列表</router-link>
        <router-link to="/keys">我的密钥</router-link>
      </div>
    </el-aside>

    <el-container>
      <el-header class="topbar">
        <div class="topbar-title">{{ route.meta.title ?? '概览' }}</div>
        <div class="toolbar">
          <el-button v-if="isAdmin" type="primary" plain @click="go('/platform')">
            平台管理
          </el-button>
          <el-dropdown trigger="click" @command="handleUserCommand">
            <span class="user-trigger">
              <el-icon><User /></el-icon>
              {{ session.user?.name }}
              <el-tag v-if="isAdmin" size="small" effect="plain" type="warning">管理员</el-tag>
            </span>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="/spaces">我的空间</el-dropdown-item>
                <el-dropdown-item command="/keys">我的密钥</el-dropdown-item>
                <el-dropdown-item command="/account">账号与密码</el-dropdown-item>
                <el-dropdown-item divided command="logout">
                  <el-icon><SwitchButton /></el-icon> 退出登录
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

.sidebar-foot {
  display: flex;
  gap: 18px;
  font-size: 15px;
  padding: 10px 12px 6px;
  border-top: 1px solid var(--sgm-line);
}

.sidebar-foot a {
  color: var(--sgm-text);
  text-decoration: none;
  font-weight: 500;
}

.sidebar-foot a:hover {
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
