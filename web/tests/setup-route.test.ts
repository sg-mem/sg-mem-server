import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, type App as VueApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import type { Router } from 'vue-router'

const mocks = vi.hoisted(() => ({
  fetchSession: vi.fn(),
  loginRequest: vi.fn(),
  logoutRequest: vi.fn(),
  initAdminRequest: vi.fn(),
  fetchSpaces: vi.fn(),
  fetchCurrentSpace: vi.fn(),
  fetchSpace: vi.fn(),
  fetchHealth: vi.fn(),
  fetchConfigStatus: vi.fn(),
  fetchAudit: vi.fn(),
}))

vi.mock('@/api', () => ({
  fetchSession: mocks.fetchSession,
  loginRequest: mocks.loginRequest,
  logoutRequest: mocks.logoutRequest,
  initAdminRequest: mocks.initAdminRequest,
  fetchSpaces: mocks.fetchSpaces,
  fetchCurrentSpace: mocks.fetchCurrentSpace,
  fetchSpace: mocks.fetchSpace,
  fetchHealth: mocks.fetchHealth,
  fetchConfigStatus: mocks.fetchConfigStatus,
  fetchAudit: mocks.fetchAudit,
}))

const adminUser = { id: 'admin', name: 'admin', role: 'admin' }

interface Booted {
  router: Router
  app: VueApp
  text: string
}

const mounted: Array<{ app: VueApp; el: HTMLElement }> = []

/** 用真实 router + 真实视图启动一次，模拟浏览器直接打开某个 /admin 深链接。 */
async function boot(pathname: string): Promise<Booted> {
  window.history.replaceState({}, '', pathname)
  vi.resetModules()

  const { default: router } = await import('@/router')
  const { default: App } = await import('@/App.vue')

  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = createApp(App).use(createPinia()).use(ElementPlus).use(router)
  app.mount(el)
  mounted.push({ app, el })
  await router.isReady()
  await new Promise((resolve) => setTimeout(resolve, 0))

  return { router, app, text: el.textContent ?? '' }
}

function sessionOf(overrides: Record<string, unknown>) {
  return {
    ok: true,
    hasAdmin: true,
    setupCompleted: true,
    user: null,
    expiresAt: null,
    ...overrides,
  }
}

beforeEach(() => {
  mocks.fetchSpaces.mockResolvedValue({ ok: true, view: 'mine', spaces: [] })
  mocks.fetchCurrentSpace.mockRejectedValue(new Error('no space'))
  mocks.fetchSpace.mockRejectedValue(new Error('no space'))
  mocks.fetchHealth.mockRejectedValue(new Error('no health'))
  mocks.fetchConfigStatus.mockRejectedValue(new Error('no config'))
  mocks.fetchAudit.mockResolvedValue({ ok: true, events: [] })
})

afterEach(() => {
  while (mounted.length) {
    const entry = mounted.pop()
    entry?.app.unmount()
    entry?.el.remove()
  }
  vi.clearAllMocks()
})

describe('/admin/setup 深链接', () => {
  it('未初始化管理员时展示初始化表单', async () => {
    mocks.fetchSession.mockResolvedValue(sessionOf({ hasAdmin: false, setupCompleted: false }))
    const { router, text } = await boot('/admin/setup')
    expect(router.currentRoute.value.name).toBe('setup')
    expect(text).toContain('初始化管理员')
  })

  it('已初始化且未登录：停在 /setup 并提示已完成，不跳登录页', async () => {
    mocks.fetchSession.mockResolvedValue(sessionOf({}))
    const { router, text } = await boot('/admin/setup')
    expect(router.currentRoute.value.name).toBe('setup')
    expect(window.location.pathname).toBe('/admin/setup')
    expect(text).toContain('初始化已完成')
    expect(text).toContain('去登录')
    expect(text).toContain('--reset-admin-password')
  })

  it('已初始化且已登录：提供进入管理台入口', async () => {
    mocks.fetchSession.mockResolvedValue(sessionOf({ user: adminUser }))
    const { router, text } = await boot('/admin/setup')
    expect(router.currentRoute.value.name).toBe('setup')
    expect(text).toContain('初始化已完成')
    expect(text).toContain('进入管理台')
  })

  it('已初始化且未登录时访问 /admin 仍去登录页', async () => {
    mocks.fetchSession.mockResolvedValue(sessionOf({}))
    const { router } = await boot('/admin')
    expect(router.currentRoute.value.name).toBe('login')
  })

  it('系统管理员可进入平台管理', async () => {
    mocks.fetchSession.mockResolvedValue(sessionOf({ user: adminUser }))
    const { router, text } = await boot('/admin/platform')
    expect(router.currentRoute.value.name).toBe('platform-overview')
    expect(text).toContain('平台管理')
  })

  it('普通用户访问平台管理被送回空间概览', async () => {
    mocks.fetchSession.mockResolvedValue(
      sessionOf({ user: { id: 'u1', name: '普通用户', role: 'user' } }),
    )
    const { router } = await boot('/admin/platform')
    expect(router.currentRoute.value.name).toBe('space-overview')
  })

  it('已登录时访问 /admin/login 回到概览', async () => {
    mocks.fetchSession.mockResolvedValue(sessionOf({ user: adminUser }))
    const { router } = await boot('/admin/login')
    expect(router.currentRoute.value.name).toBe('space-overview')
  })
})

// 需要真实服务时：SG_MEM_LIVE_BASE=http://192.168.4.107:31799 npx vitest run tests/setup-route.test.ts
const liveBase = process.env.SG_MEM_LIVE_BASE
const live = liveBase ? it : it.skip

describe('对运行中的服务实测', () => {
  live('拿真实会话渲染 /admin/setup：显示已完成页而不是登录页', async () => {
    const response = await fetch(`${liveBase}/admin/api/auth/session`)
    expect(response.status).toBe(200)
    const session = (await response.json()) as Record<string, unknown>
    mocks.fetchSession.mockResolvedValue(session)

    const { router, text } = await boot('/admin/setup')
    expect(router.currentRoute.value.name).toBe('setup')
    expect(text).toContain('初始化已完成')
  })
})
