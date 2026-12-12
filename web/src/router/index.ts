import { createRouter, createWebHistory } from 'vue-router'

import { useSessionStore } from '@/stores/session'
import { useSpaceStore } from '@/stores/space'

declare module 'vue-router' {
  interface RouteMeta {
    title?: string
    requiresAdmin?: boolean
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
          name: 'overview',
          component: () => import('@/views/OverviewView.vue'),
          meta: { title: '概览' },
        },
        {
          path: 'search',
          name: 'search',
          component: () => import('@/views/SearchView.vue'),
          meta: { title: '记忆检索' },
        },
        {
          path: 'bot',
          name: 'bot',
          component: () => import('@/views/BotView.vue'),
          meta: { title: 'Agent Bot' },
        },
        {
          path: 'decision',
          name: 'decision',
          component: () => import('@/views/DecisionView.vue'),
          meta: { title: '决策' },
        },
        {
          path: 'spaces',
          name: 'spaces',
          component: () => import('@/views/SpacesView.vue'),
          meta: { title: '我的空间' },
        },
        {
          path: 'spaces/:id',
          name: 'space-detail',
          component: () => import('@/views/SpaceDetailView.vue'),
          meta: { title: '空间详情' },
        },
        {
          path: 'keys',
          name: 'keys',
          component: () => import('@/views/KeysView.vue'),
          meta: { title: '我的密钥' },
        },
        {
          path: 'account',
          name: 'account',
          component: () => import('@/views/AccountView.vue'),
          meta: { title: '账号' },
        },
        {
          path: 'users',
          name: 'users',
          component: () => import('@/views/UsersView.vue'),
          meta: { title: '用户', requiresAdmin: true },
        },
        {
          path: 'trash',
          name: 'trash',
          component: () => import('@/views/TrashView.vue'),
          meta: { title: '回收站', requiresAdmin: true },
        },
        {
          path: 'settings',
          name: 'settings',
          component: () => import('@/views/SettingsView.vue'),
          meta: { title: '系统设置', requiresAdmin: true },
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
    return { name: 'overview' }
  }
  if (to.meta.requiresAdmin && session.user?.role !== 'admin') {
    return { name: 'overview' }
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
