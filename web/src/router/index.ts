import { createRouter, createWebHistory } from 'vue-router'

import { useSessionStore } from '@/stores/session'
import { useSpaceStore } from '@/stores/space'

declare module 'vue-router' {
  interface RouteMeta {
    title?: string
    requiresAdmin?: boolean
    shell?: 'space' | 'platform'
  }
}

const router = createRouter({
  history: createWebHistory('/admin'),
  routes: [
    { path: '/setup', name: 'setup', component: () => import('@/views/SetupView.vue') },
    { path: '/login', name: 'login', component: () => import('@/views/LoginView.vue') },
    {
      path: '/',
      component: () => import('@/layouts/AdminLayout.vue'),
      children: [
        {
          path: '',
          name: 'space-overview',
          component: () => import('@/views/OverviewView.vue'),
          meta: { title: '概览', shell: 'space' },
        },
        {
          path: 'search',
          name: 'search',
          component: () => import('@/views/SearchView.vue'),
          meta: { title: '记忆检索', shell: 'space' },
        },
        {
          path: 'bot',
          name: 'bot',
          component: () => import('@/views/BotView.vue'),
          meta: { title: 'Agent Bot', shell: 'space' },
        },
        {
          path: 'decision',
          name: 'decision',
          component: () => import('@/views/DecisionView.vue'),
          meta: { title: '决策', shell: 'space' },
        },
        {
          path: 'spaces',
          name: 'spaces',
          component: () => import('@/views/SpacesView.vue'),
          meta: { title: '我的空间', shell: 'space' },
        },
        {
          path: 'spaces/:id',
          name: 'space-detail',
          component: () => import('@/views/SpaceDetailView.vue'),
          meta: { title: '空间管理', shell: 'space' },
        },
        {
          path: 'keys',
          name: 'keys',
          component: () => import('@/views/KeysView.vue'),
          meta: { title: '我的密钥', shell: 'space' },
        },
        {
          path: 'account',
          name: 'account',
          component: () => import('@/views/AccountView.vue'),
          meta: { title: '账号', shell: 'space' },
        },
      ],
    },
    {
      path: '/platform',
      component: () => import('@/layouts/PlatformLayout.vue'),
      meta: { requiresAdmin: true, shell: 'platform' },
      children: [
        {
          path: '',
          name: 'platform-overview',
          component: () => import('@/views/PlatformOverviewView.vue'),
          meta: { title: '平台概览', requiresAdmin: true, shell: 'platform' },
        },
        {
          path: 'spaces',
          name: 'platform-spaces',
          component: () => import('@/views/SpacesView.vue'),
          props: { platform: true },
          meta: { title: '空间管理', requiresAdmin: true, shell: 'platform' },
        },
        {
          path: 'users',
          name: 'platform-users',
          component: () => import('@/views/UsersView.vue'),
          meta: { title: '用户管理', requiresAdmin: true, shell: 'platform' },
        },
        {
          path: 'trash',
          name: 'platform-trash',
          component: () => import('@/views/TrashView.vue'),
          meta: { title: '回收站', requiresAdmin: true, shell: 'platform' },
        },
        {
          path: 'audit',
          name: 'platform-audit',
          component: () => import('@/views/AuditView.vue'),
          meta: { title: '审计日志', requiresAdmin: true, shell: 'platform' },
        },
        {
          path: 'observability',
          name: 'platform-observability',
          component: () => import('@/views/ObservabilityView.vue'),
          meta: { title: '运行观测', requiresAdmin: true, shell: 'platform' },
        },
        {
          path: 'settings',
          name: 'platform-settings',
          component: () => import('@/views/SettingsView.vue'),
          meta: { title: '系统设置', requiresAdmin: true, shell: 'platform' },
        },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

router.beforeEach(async (to) => {
  const session = useSessionStore()
  if (!session.loaded) {
    try {
      await session.refresh()
    } catch {
      // 服务不可达时不阻断跳转：页面自己展示连接错误。
    }
  }

  if (!session.hasAdmin) {
    return to.name === 'setup' ? true : { name: 'setup' }
  }
  // /setup 在任何状态下都可访问：已初始化时页面自己说明「已完成」并给出登录/进入入口。
  if (!session.isLoggedIn) {
    if (to.name === 'login' || to.name === 'setup') return true
    return {
      name: 'login',
      query: to.fullPath && to.fullPath !== '/' ? { redirect: to.fullPath } : undefined,
    }
  }
  if (to.name === 'login') {
    return { name: 'space-overview' }
  }
  if (to.meta.requiresAdmin && session.user?.role !== 'admin') {
    return { name: 'space-overview' }
  }
  const space = useSpaceStore()
  if (!space.loaded) {
    try {
      await space.refresh(session.user?.role === 'admin' ? 'all' : 'mine')
    } catch {
      // 空间列表加载失败不阻断页面，页面自己提示。
    }
  }
  return true
})

router.afterEach((to) => {
  const title = to.meta.title
  document.title = title ? `${title} · sg-mem 管理台` : 'sg-mem 管理台'
})

export default router
