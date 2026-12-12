import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, type App as VueApp } from 'vue'
import { RouterView, createRouter, createWebHistory, type Router } from 'vue-router'
import { flushPromises } from '@vue/test-utils'
import ElementPlus from 'element-plus'

const mocks = vi.hoisted(() => ({
  fetchConfigStatus: vi.fn(),
  fetchHealth: vi.fn(),
  fetchEmbeddingStatus: vi.fn(),
  downloadEmbeddingModel: vi.fn(),
  removeEmbeddingModel: vi.fn(),
  probeConfig: vi.fn(),
  requestRestart: vi.fn(),
  saveConfig: vi.fn(),
  probeHealth: vi.fn(),
}))

vi.mock('@/api', () => ({
  fetchConfigStatus: mocks.fetchConfigStatus,
  fetchHealth: mocks.fetchHealth,
  fetchEmbeddingStatus: mocks.fetchEmbeddingStatus,
  downloadEmbeddingModel: mocks.downloadEmbeddingModel,
  removeEmbeddingModel: mocks.removeEmbeddingModel,
  probeConfig: mocks.probeConfig,
  requestRestart: mocks.requestRestart,
  saveConfig: mocks.saveConfig,
}))

vi.mock('@/api/client', () => ({
  probeHealth: mocks.probeHealth,
}))

vi.mock('@/components/RestartOverlay.vue', () => ({
  default: { name: 'RestartOverlay', render: () => null },
}))

import SettingsView from '@/views/SettingsView.vue'

const config = {
  ok: true,
  completed: true,
  dataDir: '/home/dongasai/sg-mem',
  usersExist: 2,
  agent: { enabled: false, reason: '未启用服务器 agent' },
  embedding: { enabled: false, reason: '向量检索未开启', provider: 'local', baseURL: null, model: 'bge-m3' },
  llm: { baseURL: '', model: '' },
  capture: { enabled: true, autoDistill: false },
  restartRequired: false,
}

const embedding = {
  ok: true,
  enabled: false,
  provider: 'local',
  model: 'bge-small-zh-v1.5',
  dims: 512,
  ready: false,
  reason: '向量检索未开启',
  modelDir: '/home/dongasai/sg-mem/.models',
  mirror: 'https://hf-mirror.com',
  models: [
    {
      id: 'bge-small-zh-v1.5',
      name: 'BGE small 中文',
      dims: 512,
      contextTokens: 512,
      pooling: 'cls',
      tags: ['中文', '轻量'],
      description: '中文专用小模型',
      bytes: 24452170,
      installed: true,
      active: false,
      download: { state: 'idle', done: 0, total: 0 },
    },
    {
      id: 'bge-m3',
      name: 'BGE-M3 大杯',
      dims: 1024,
      contextTokens: 8192,
      pooling: 'cls',
      tags: ['中文', '长上下文'],
      description: '中文质量最强',
      bytes: 586778000,
      installed: false,
      active: false,
      download: { state: 'idle', done: 0, total: 0 },
    },
  ],
}

const health = {
  ok: true,
  version: '0.5.0',
  dataDir: '/home/dongasai/sg-mem',
  configPath: '/home/dongasai/.sg-mem/service.json',
  counts: { memory: 3 },
  capture: { lines: 12, files: 2 },
  error: null,
}

interface Booted {
  router: Router
  el: HTMLElement
  app: VueApp
}

const mounted: Array<{ app: VueApp; el: HTMLElement }> = []

async function boot(path: string): Promise<Booted> {
  window.history.replaceState({}, '', path)
  const router = createRouter({
    history: createWebHistory('/admin'),
    routes: [
      { path: '/', name: 'home', component: { render: () => null } },
      { path: '/settings', name: 'settings', component: SettingsView },
    ],
  })
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = createApp({ render: () => h(RouterView) })
    .use(ElementPlus)
    .use(router)
  app.mount(el)
  mounted.push({ app, el })
  await router.isReady()
  await flushPromises()
  return { router, el, app }
}

function tabLabels(el: HTMLElement): string[] {
  return Array.from(el.querySelectorAll('.el-tabs__item')).map((node) => node.textContent?.trim() ?? '')
}

function activeTab(el: HTMLElement): string {
  return el.querySelector('.el-tabs__item.is-active')?.textContent?.trim() ?? ''
}

beforeEach(() => {
  mocks.fetchConfigStatus.mockResolvedValue(config)
  mocks.fetchHealth.mockResolvedValue(health)
  mocks.fetchEmbeddingStatus.mockResolvedValue(embedding)
  mocks.saveConfig.mockResolvedValue({ ok: true })
  mocks.requestRestart.mockResolvedValue({ ok: true })
  mocks.probeHealth.mockResolvedValue(true)
  vi.clearAllMocks()
})

afterEach(() => {
  while (mounted.length) {
    const entry = mounted.pop()
    entry?.app.unmount()
    entry?.el.remove()
  }
})

describe('系统设置分页', () => {
  it('默认打开「存储」，六个分类页签齐全', async () => {
    const { el } = await boot('/admin/settings')
    expect(tabLabels(el)).toEqual(['存储', '语义检索', 'LLM 与 Agent', '采集', '管理员', '服务'])
    expect(activeTab(el)).toBe('存储')
    expect(el.textContent).toContain('/home/dongasai/sg-mem')
  })

  it('深链接 ?tab=llm 直接落在 LLM 页签', async () => {
    const { el } = await boot('/admin/settings?tab=llm')
    expect(activeTab(el)).toBe('LLM 与 Agent')
    expect(el.textContent).toContain('启用服务器 agent')
  })

  it('点击「语义检索」切页并展示三种嵌入源', async () => {
    const { el, router } = await boot('/admin/settings')
    const target = Array.from(el.querySelectorAll('.el-tabs__item')).find(
      (node) => node.textContent?.trim() === '语义检索',
    ) as HTMLElement | undefined
    expect(target).toBeTruthy()
    target?.click()
    await flushPromises()
    expect(activeTab(el)).toBe('语义检索')
    expect(router.currentRoute.value.query.tab).toBe('retrieval')
    expect(el.textContent).toContain('语义检索（嵌入源）')
    const segmented = el.querySelectorAll('.el-segmented__item')
    expect(Array.from(segmented).map((node) => node.textContent?.trim())).toEqual(['关闭', '本地', '远程'])
  })

  it('切到「本地」列出模型目录与下载状态', async () => {
    const { el } = await boot('/admin/settings?tab=retrieval')
    const local = Array.from(el.querySelectorAll('.el-segmented__item')).find(
      (node) => node.textContent?.trim() === '本地',
    ) as HTMLElement | undefined
    local?.click()
    await flushPromises()
    expect(el.textContent).toContain('BGE small 中文')
    expect(el.textContent).toContain('BGE-M3 大杯')
    expect(el.textContent).toContain('已下载')
    expect(el.textContent).toContain('512 维')
  })

  it('未启用时不显示「使用中」，配置里的未下载模型只显示「下载」', async () => {
    const { el } = await boot('/admin/settings?tab=retrieval')
    const local = Array.from(el.querySelectorAll('.el-segmented__item')).find(
      (node) => node.textContent?.trim() === '本地',
    ) as HTMLElement | undefined
    local?.click()
    await flushPromises()
    // 配置里 model=bge-m3 但没下载、也没启用 → 不能显示「使用中」
    expect(el.textContent).not.toContain('使用中')
    const rows = Array.from(el.querySelectorAll('.model-row'))
    const bgeM3 = rows.find((row) => row.textContent?.includes('BGE-M3'))
    expect(bgeM3?.textContent).toContain('下载')
    expect(bgeM3?.querySelector('.el-tag--warning')).toBeNull()
    // 已下载的模型可选，未下载的不能选
    const small = rows.find((row) => row.textContent?.includes('BGE small 中文'))
    expect(small?.textContent).toContain('选用')
  })

  it('启用本地且模型一致时才显示「使用中」', async () => {
    mocks.fetchConfigStatus.mockResolvedValue({
      ...config,
      embedding: { enabled: true, reason: '', provider: 'local', baseURL: null, model: 'bge-small-zh-v1.5' },
    })
    mocks.fetchEmbeddingStatus.mockResolvedValue({
      ...embedding,
      enabled: true,
      ready: true,
      reason: '',
      model: 'bge-small-zh-v1.5',
    })
    const { el } = await boot('/admin/settings?tab=retrieval')
    expect(el.textContent).toContain('使用中')
    expect(el.textContent).toContain('56 维'.replace('56', '512'))
    const inUse = el.querySelector('.el-tag--warning')
    expect(inUse?.textContent?.trim()).toBe('使用中')
  })

  it('服务页展示版本、配置路径与独立重启按钮', async () => {
    const { el } = await boot('/admin/settings?tab=service')
    expect(activeTab(el)).toBe('服务')
    expect(el.textContent).toContain('v0.5.0')
    expect(el.textContent).toContain('/home/dongasai/.sg-mem/service.json')
    expect(el.textContent).toContain('仅重启服务')
  })
})
