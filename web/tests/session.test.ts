import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'

vi.mock('@/api', () => ({
  fetchSession: vi.fn(),
  loginRequest: vi.fn(),
  logoutRequest: vi.fn(),
}))

import { fetchSession, loginRequest, logoutRequest } from '@/api'
import { useSessionStore } from '@/stores/session'

const mockedFetchSession = vi.mocked(fetchSession)
const mockedLogin = vi.mocked(loginRequest)
const mockedLogout = vi.mocked(logoutRequest)

const anonymous = {
  ok: true,
  hasAdmin: true,
  setupCompleted: true,
  user: null,
  expiresAt: null,
}

describe('session store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('refresh 读取会话并标记已加载', async () => {
    mockedFetchSession.mockResolvedValue(anonymous)
    const store = useSessionStore()
    await store.refresh()
    expect(store.loaded).toBe(true)
    expect(store.hasAdmin).toBe(true)
    expect(store.isLoggedIn).toBe(false)
  })

  it('signIn 登录后写入用户', async () => {
    mockedLogin.mockResolvedValue({
      ok: true,
      user: { id: 'u1', name: 'admin', role: 'admin' },
      token: 't',
    })
    mockedFetchSession.mockResolvedValue({
      ...anonymous,
      user: { id: 'u1', name: 'admin', role: 'admin' },
      expiresAt: 123,
    })
    const store = useSessionStore()
    await store.signIn('admin', 'pass')
    expect(store.user?.name).toBe('admin')
    expect(store.isLoggedIn).toBe(true)
    expect(mockedLogin).toHaveBeenCalledWith('admin', 'pass')
  })

  it('登出即使请求失败也会清空本地登录态', async () => {
    mockedFetchSession.mockResolvedValue({
      ...anonymous,
      user: { id: 'u1', name: 'admin', role: 'admin' },
    })
    mockedLogout.mockRejectedValue(new Error('网络错误'))
    const store = useSessionStore()
    await store.refresh()
    expect(store.isLoggedIn).toBe(true)
    await expect(store.signOut()).rejects.toThrow('网络错误')
    expect(store.isLoggedIn).toBe(false)
  })
})
