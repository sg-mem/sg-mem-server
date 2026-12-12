import { beforeEach, describe, expect, it } from 'vitest'
import { createApp } from 'vue'
import { createRouter, createWebHistory, type RouteRecordRaw, type Router } from 'vue-router'

const routes: RouteRecordRaw[] = [
  { path: '/', name: 'home', component: { render: () => null } },
  { path: '/users', name: 'users', component: { render: () => null } },
]

/** 初始导航由 app.use(router) 触发，所以在 jsdom 里必须挂一个空 app 才能 isReady。 */
async function mountedRouter(): Promise<Router> {
  const router = createRouter({ history: createWebHistory('/admin'), routes })
  createApp({ render: () => null }).use(router)
  await router.isReady()
  return router
}

describe('router base /admin', () => {
  beforeEach(() => {
    window.history.replaceState({}, '', '/admin/users')
  })

  it('深链接 /admin/users 解析为 /users', async () => {
    const router = await mountedRouter()
    expect(router.currentRoute.value.path).toBe('/users')
  })

  it('不带尾斜杠的 /admin 解析为 /', async () => {
    window.history.replaceState({}, '', '/admin')
    const router = await mountedRouter()
    expect(router.currentRoute.value.path).toBe('/')
  })

  it('导航结果保留 base 前缀', async () => {
    const router = await mountedRouter()
    await router.push({ name: 'users' })
    expect(window.location.pathname).toBe('/admin/users')
  })
})
