<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ChatDotRound,
  DataAnalysis,
  Delete,
  Key,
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

const items = computed(() => {
  const base = [
    { path: '/', label: '概览', icon: DataAnalysis },
    { path: '/search', label: '记忆检索', icon: Search },
    { path: '/bot', label: 'Agent Bot', icon: ChatDotRound },
    { path: '/decision', label: '决策', icon: Van },
    { path: '/spaces', label: '我的空间', icon: User },
    { path: '/keys', label: '我的密钥', icon: Key },
    { path: '/account', label: '账号', icon: User },
  ]
  if (session.user?.role === 'admin') {
    base.push({ path: '/users', label: '用户', icon: User })
    base.push({ path: '/trash', label: '回收站', icon: Delete })
    base.push({ path: '/settings', label: '系统设置', icon: Setting })
  }
  return base
})

function onSpaceChange(value: string): void {
  space.select(value)
  ElMessage.success('已切换空间')
  window.location.reload()
}

const activePath = computed(() => route.path)

async function logout(): Promise<void> {
  try {
    await session.signOut()
    ElMessage.success('已退出登录')
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '退出失败')
  }
  await router.replace({ name: 'login' })
}
</script>

<template>
  <el-container class="shell">
    <el-aside width="220px" class="sidebar">
      <div class="brand">sg-mem <span>管理台</span></div>
      <el-menu :default-active="activePath" router class="menu">
        <el-menu-item v-for="item in items" :key="item.path" :index="item.path">
          <el-icon><component :is="item.icon" /></el-icon>
          <span>{{ item.label }}</span>
        </el-menu-item>
      </el-menu>
      <div class="sidebar-foot muted">简单记忆 · 空间 {{ space.current?.name ?? '未选择' }}</div>
    </el-aside>

    <el-container>
      <el-header class="topbar">
        <div class="topbar-title">{{ route.meta.title ?? '概览' }}</div>
        <div class="toolbar">
          <el-select
            v-if="space.spaces.length"
            :model-value="space.currentId"
            size="small"
            style="width: 180px"
            placeholder="当前空间"
            @change="onSpaceChange"
          >
            <el-option v-for="item in space.spaces" :key="item.id" :label="item.name" :value="item.id" />
          </el-select>
          <el-tag v-if="session.user" size="small" effect="plain">
            {{ session.user.name }} · {{ session.user.role === 'admin' ? '系统管理员' : '成员' }}
          </el-tag>
          <el-button text :icon="SwitchButton" @click="logout">退出登录</el-button>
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
  padding: 16px 10px;
  gap: 14px;
}

.brand {
  font-size: 17px;
  font-weight: 700;
  padding: 0 10px;
  letter-spacing: 0.2px;
}

.brand span {
  font-weight: 500;
  color: var(--sgm-muted);
  font-size: 13px;
  margin-left: 4px;
}

.menu {
  border-right: none;
  flex: 1;
}

.menu :deep(.el-menu-item) {
  height: 42px;
  border-radius: 10px;
  margin: 2px 0;
}

.menu :deep(.el-menu-item.is-active) {
  background: var(--sgm-accent-soft);
  color: var(--sgm-accent);
}

.sidebar-foot {
  font-size: 12px;
  padding: 0 10px 4px;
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
