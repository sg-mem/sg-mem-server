import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick, type App as VueApp } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus, { ElMessageBox } from 'element-plus'
import { flushPromises } from '@vue/test-utils'

const mocks = vi.hoisted(() => ({
  fetchKeys: vi.fn(),
  revokeKey: vi.fn(),
  createKey: vi.fn(),
  renameKey: vi.fn(),
  rotateKey: vi.fn(),
  revealKey: vi.fn(),
  updateKeyGrants: vi.fn(),
  fetchSpaces: vi.fn(),
  fetchSession: vi.fn(),
  loginRequest: vi.fn(),
  logoutRequest: vi.fn(),
}))

vi.mock('@/api', () => ({
  fetchKeys: mocks.fetchKeys,
  revokeKey: mocks.revokeKey,
  createKey: mocks.createKey,
  renameKey: mocks.renameKey,
  rotateKey: mocks.rotateKey,
  revealKey: mocks.revealKey,
  updateKeyGrants: mocks.updateKeyGrants,
  fetchSpaces: mocks.fetchSpaces,
  fetchSession: mocks.fetchSession,
  loginRequest: mocks.loginRequest,
  logoutRequest: mocks.logoutRequest,
}))

import KeysView from '@/views/KeysView.vue'
import { useSessionStore } from '@/stores/session'
import { useSpaceStore } from '@/stores/space'

const activeKey = {
  id: 'key_1',
  name: '生产 key',
  ownerUserId: 'u1',
  ownerName: 'demo',
  hint: 'sgm_key_1_xxx',
  status: 'active',
  createdAt: '2026-12-12T10:00:00+08:00',
  lastUsedAt: null,
  expiresAt: null,
  revokedAt: null,
  grants: [{ spaceId: 'sp_1', spaceName: 'demo 的空间', permission: 'write' }],
  canReveal: true,
}

const revokedKey = { ...activeKey, status: 'revoked', revokedAt: '2026-12-12T20:00:00+08:00' }

describe('我的密钥：撤销', () => {
  let app: VueApp | null = null
  let el: HTMLElement | null = null

  beforeEach(() => {
    vi.clearAllMocks()
    mocks.fetchSpaces.mockResolvedValue({ ok: true, view: 'mine', spaces: [] })
    mocks.fetchKeys.mockResolvedValue({ ok: true, view: 'mine', keys: [activeKey] })
    mocks.revokeKey.mockResolvedValue({ ok: true })
    mocks.updateKeyGrants.mockResolvedValue({ ok: true })
  })

  async function mountView(): Promise<HTMLElement> {
    const pinia = createPinia()
    setActivePinia(pinia)
    const session = useSessionStore()
    session.user = { id: 'u1', name: 'demo', role: 'admin' }
    const space = useSpaceStore()
    space.loaded = true
    space.spaces = [{ id: 'sp_1', name: 'demo 的空间', role: 'owner', memoryAccess: 'all' } as never]
    el = document.createElement('div')
    document.body.appendChild(el)
    app = createApp({ render: () => h(KeysView) }).use(pinia).use(ElementPlus)
    app.mount(el)
    await flushPromises()
    return el
  }

  it('管理员也只加载自己的密钥，不展示「所属用户」列', async () => {
    const root = await mountView()
    expect(mocks.fetchKeys).toHaveBeenCalledWith()
    expect(root.textContent).not.toContain('所属用户')
  })

  it('编辑授权后调用服务端并提交新权限', async () => {
    const root = await mountView()
    const grant = Array.from(root.querySelectorAll('button')).find(
      (node) => node.textContent?.trim() === '授权',
    ) as HTMLButtonElement | undefined
    expect(grant).toBeTruthy()
    grant?.click()
    await flushPromises()
    await nextTick()
    expect(document.body.textContent).toContain('修改授权：生产 key')

    const wrapper = document.querySelector('.el-dialog .el-select__wrapper') as HTMLElement
    expect(wrapper).toBeTruthy()
    wrapper.click()
    await nextTick()
    const option = Array.from(document.querySelectorAll('.el-select-dropdown__item')).find(
      (node) => node.textContent?.includes('只读 read'),
    ) as HTMLElement | undefined
    expect(option).toBeTruthy()
    option?.click()
    await flushPromises()

    const save = Array.from(document.querySelectorAll('.el-dialog button')).find(
      (node) => node.textContent?.trim() === '保存',
    ) as HTMLButtonElement | undefined
    expect(save).toBeTruthy()
    save?.click()
    await flushPromises()

    expect(mocks.updateKeyGrants).toHaveBeenCalledWith('key_1', [
      { spaceId: 'sp_1', permission: 'read' },
    ])
  })

  it('撤销后列表立即隐藏旧 key，勾选「显示已撤销」可看到并标记已撤销', async () => {
    const confirm = vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm' as never)
    mocks.fetchKeys
      .mockResolvedValueOnce({ ok: true, view: 'mine', keys: [activeKey] })
      .mockResolvedValue({ ok: true, view: 'mine', keys: [revokedKey] })

    const root = await mountView()
    expect(root.textContent).toContain('生产 key')

    const revoke = Array.from(root.querySelectorAll('button')).find(
      (node) => node.textContent?.trim() === '撤销',
    ) as HTMLButtonElement | undefined
    expect(revoke).toBeTruthy()
    revoke?.click()
    await flushPromises()
    await nextTick()

    expect(mocks.revokeKey).toHaveBeenCalledWith('key_1')
    expect(root.textContent).not.toContain('生产 key')

    const toggle = root.querySelector('.el-checkbox') as HTMLElement | null
    toggle?.click()
    await flushPromises()
    expect(root.textContent).toContain('生产 key')
    expect(root.textContent).toContain('已撤销')
    confirm.mockRestore()
  })

  it('查看密钥时从服务端取回明文并展示，可再次复制', async () => {
    mocks.revealKey.mockResolvedValue({ ok: true, token: 'sgm_key_1_secret' })
    const root = await mountView()
    const view = Array.from(root.querySelectorAll('button')).find(
      (node) => node.textContent?.trim() === '查看密钥',
    ) as HTMLButtonElement | undefined
    expect(view).toBeTruthy()
    view?.click()
    await flushPromises()
    await nextTick()

    expect(mocks.revealKey).toHaveBeenCalledWith('key_1')
    expect(document.body.textContent).toContain('sgm_key_1_secret')
    expect(document.body.textContent).toContain('密钥：生产 key')
  })

  afterEach(() => {
    app?.unmount()
    el?.remove()
    app = null
    el = null
  })
})
