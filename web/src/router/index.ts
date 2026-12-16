import { watch } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'

import { useSessionStore } from '@/stores/session'
import { useSpaceStore } from '@/stores/space'
import { locale, t } from '@/i18n'

declare module 'vue-router' {
  interface RouteMeta {
    title?: string
    titleKey?: string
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
          meta: { titleKey: "m.86385379cf", shell: 'space' },
        },
        {
          path: 'contents',
          name: 'space-contents',
          component: () => import('@/views/SpaceContentsView.vue'),
          meta: { titleKey: "m.7e997eab2f", shell: 'space' },
        },
        {
          path: 'soul',
          name: 'space-soul',
          component: () => import('@/views/SpaceSoulView.vue'),
          meta: { titleKey: "m.d341ee8e02", shell: 'space' },
        },
        {
          path: 'search',
          name: 'search',
          component: () => import('@/views/SearchView.vue'),
          meta: { titleKey: "m.d5b35e0235", shell: 'space' },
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
          meta: { titleKey: "m.5fd3a15c36", shell: 'space' },
        },
        {
          path: 'spaces',
          name: 'spaces',
          component: () => import('@/views/SpacesView.vue'),
          meta: { titleKey: "m.0c62bc2620", shell: 'space' },
        },
        {
          path: 'spaces/:id',
          name: 'space-detail',
          component: () => import('@/views/SpaceDetailView.vue'),
          meta: { titleKey: "m.e876b943e0", shell: 'space' },
        },
        {
          path: 'keys',
          name: 'keys',
          component: () => import('@/views/KeysView.vue'),
          meta: { titleKey: "m.cb680da898", shell: 'space' },
        },
        {
          path: 'account',
          name: 'account',
          component: () => import('@/views/AccountView.vue'),
          meta: { titleKey: "m.7035c62fb0", shell: 'space' },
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
          meta: { titleKey: "m.36b8f9e771", requiresAdmin: true, shell: 'platform' },
        },
        {
          path: 'spaces',
          name: 'platform-spaces',
          component: () => import('@/views/SpacesView.vue'),
          props: { platform: true },
          meta: { titleKey: "m.e876b943e0", requiresAdmin: true, shell: 'platform' },
        },
        {
          path: 'users',
          name: 'platform-users',
          component: () => import('@/views/UsersView.vue'),
          meta: { titleKey: "m.7d94de1cdb", requiresAdmin: true, shell: 'platform' },
        },
        {
          path: 'trash',
          name: 'platform-trash',
          component: () => import('@/views/TrashView.vue'),
          meta: { titleKey: "m.2896bd79f2", requiresAdmin: true, shell: 'platform' },
        },
        {
          path: 'audit',
          name: 'platform-audit',
          component: () => import('@/views/AuditView.vue'),
          meta: { titleKey: "m.a722bf4356", requiresAdmin: true, shell: 'platform' },
        },
        {
          path: 'observability',
          name: 'platform-observability',
          component: () => import('@/views/ObservabilityView.vue'),
          meta: { titleKey: "m.2fa3f46e6f", requiresAdmin: true, shell: 'platform' },
        },
        {
          path: 'settings',
          name: 'platform-settings',
          component: () => import('@/views/SettingsView.vue'),
          meta: { titleKey: "m.1409769510", requiresAdmin: true, shell: 'platform' },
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

function applyDocumentTitle(to: { meta: { titleKey?: string; title?: string } }): void {
  const title = to.meta.titleKey ? t(to.meta.titleKey) : (to.meta.title ?? '')
  document.title = title ? t("m.e481266453", { p0: title }) : t("m.2ab931a6e2")
}

router.afterEach((to) => {
  applyDocumentTitle(to)
})

watch(locale, () => {
  applyDocumentTitle(router.currentRoute.value)
})

export default router
