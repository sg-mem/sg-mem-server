import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, type App as VueApp } from 'vue'
import { flushPromises } from '@vue/test-utils'
import ElementPlus from 'element-plus'

const mocks = vi.hoisted(() => ({
  fetchObservabilitySummary: vi.fn(),
  fetchLlmCalls: vi.fn(),
  fetchLlmCall: vi.fn(),
  fetchEmbedCall: vi.fn(),
  fetchEmbedCalls: vi.fn(),
  fetchQueues: vi.fn(),
}))

vi.mock('@/api', () => ({
  fetchObservabilitySummary: mocks.fetchObservabilitySummary,
  fetchLlmCalls: mocks.fetchLlmCalls,
  fetchLlmCall: mocks.fetchLlmCall,
  fetchEmbedCall: mocks.fetchEmbedCall,
  fetchEmbedCalls: mocks.fetchEmbedCalls,
  fetchQueues: mocks.fetchQueues,
}))

import ObservabilityView from '@/views/ObservabilityView.vue'

const summary = {
  ok: true,
  generatedAt: '2026-12-13T21:00:00+08:00',
  windowHours: 24,
  llm: { total: 3, errors: 1, avgMs: 120, lastTs: '2026-12-13T21:00:00+08:00' },
  embed: { total: 5, errors: 0, avgMs: 8, lastTs: '2026-12-13T20:59:00+08:00' },
  inflight: { llm: 1, embed: 0 },
}

const llmCalls = [
  {
    id: 1,
    ts: '2026-12-13T21:00:00+08:00',
    scope: 'distill',
    spaceId: 'sp_1',
    model: 'deepseek-chat',
    endpoint: 'https://api.deepseek.com/v1',
    status: 'error',
    httpStatus: 500,
    durationMs: 230,
    promptChars: 1200,
    outputChars: 0,
    params: { temperature: 0.7 },
    error: 'LLM 接口 500：boom',
    hasPayload: true,
  },
]

const embedCalls = [
  {
    id: 1,
    ts: '2026-12-13T20:59:00+08:00',
    scope: 'search',
    spaceId: 'sp_1',
    kind: 'local',
    model: 'bge-m3',
    status: 'ok',
    durationMs: 32,
    inputs: 6,
    chars: 900,
    dims: 1024,
    error: null,
  },
]

const queues = {
  ok: true,
  generatedAt: '2026-12-13T21:00:00+08:00',
  scheduler: {
    enabled: true,
    intervalSeconds: 60,
    startedAt: '2026-12-13T20:00:00+08:00',
    lastTick: '2026-12-13T21:00:00+08:00',
    lastError: null,
  },
  inflight: { llm: 1 },
  spaces: [
    {
      spaceId: 'sp_1',
      name: '团队空间',
      distillEnabled: true,
      schedule: '0 3 * * *',
      autoPublishHours: 24,
      lastRun: '2026-12-13T03:00',
      nextRun: '2026-12-14T03:00',
      pendingDrafts: 2,
      unpublishedDrafts: 2,
      oldestDraftAt: '2026-12-13T03:05:00+08:00',
    },
  ],
  downloads: [],
}

const mounted: Array<{ app: VueApp; el: HTMLElement }> = []

async function boot(): Promise<HTMLElement> {
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = createApp(ObservabilityView).use(ElementPlus)
  app.mount(el)
  mounted.push({ app, el })
  await flushPromises()
  return el
}

beforeEach(() => {
  mocks.fetchObservabilitySummary.mockResolvedValue(summary)
  mocks.fetchLlmCalls.mockResolvedValue(llmCalls)
  mocks.fetchEmbedCall.mockResolvedValue({
    ok: true,
    call: {
      ...embedCalls[0],
      hasPayload: true,
      request: { provider: 'local', model: 'bge-m3', texts: ['记忆文本'] },
      response: { dims: 1024, count: 1 },
    },
  })
  mocks.fetchLlmCall.mockResolvedValue({
    ok: true,
    call: {
      ...llmCalls[0],
      request: { model: 'deepseek-chat', messages: [{ role: 'user', content: '你好' }] },
      response: { content: '你好呀' },
    },
  })
  mocks.fetchEmbedCalls.mockResolvedValue(embedCalls)
  mocks.fetchQueues.mockResolvedValue(queues)
  vi.clearAllMocks()
})

afterEach(() => {
  while (mounted.length) {
    const entry = mounted.pop()
    entry?.app.unmount()
    entry?.el.remove()
  }
})

describe('运行观测', () => {
  it('展示汇总卡片、LLM 请求与嵌入处理记录', async () => {
    const el = await boot()
    expect(el.textContent).toContain('运行观测')
    expect(el.textContent).toContain('24h LLM 调用')
    expect(el.textContent).toContain('24h 嵌入处理')
    expect(el.textContent).toContain('distill')
    expect(el.textContent).toContain('deepseek-chat')
    expect(el.textContent).toContain('LLM 接口 500：boom')
    expect(el.textContent).toContain('bge-m3')
    expect(el.textContent).toContain('1024')
    expect(el.textContent).toContain('LLM 请求')
    expect(el.textContent).toContain('嵌入处理')
    expect(el.textContent).toContain('队列与任务')
  })

  it('点击「查看」展示请求与返回内容', async () => {
    const el = await boot()
    const view = Array.from(el.querySelectorAll('button')).find(
      (node) => node.textContent?.trim() === '查看',
    ) as HTMLButtonElement | undefined
    expect(view).toBeTruthy()
    view?.click()
    await flushPromises()

    expect(mocks.fetchLlmCall).toHaveBeenCalledWith(1)
    expect(document.body.textContent).toContain('LLM 请求详情')
    expect(document.body.textContent).toContain('你好呀')
    expect(document.body.textContent).toContain('deepseek-chat')
  })

  it('旧记录没有请求内容时给出说明', async () => {
    mocks.fetchEmbedCall.mockResolvedValue({
    ok: true,
    call: {
      ...embedCalls[0],
      hasPayload: true,
      request: { provider: 'local', model: 'bge-m3', texts: ['记忆文本'] },
      response: { dims: 1024, count: 1 },
    },
  })
  mocks.fetchLlmCall.mockResolvedValue({
      ok: true,
      call: { ...llmCalls[0], request: null, response: null },
    })
    const el = await boot()
    const view = Array.from(el.querySelectorAll('button')).find(
      (node) => node.textContent?.trim() === '查看',
    ) as HTMLButtonElement | undefined
    view?.click()
    await flushPromises()

    expect(document.body.textContent).toContain('没有保存请求/返回内容')
  })

  it('嵌入处理可查看输入文本', async () => {
    const el = await boot()
    const embedTab = Array.from(el.querySelectorAll('.el-tabs__item')).find(
      (node) => node.textContent?.trim() === '嵌入处理',
    ) as HTMLElement | undefined
    embedTab?.click()
    await flushPromises()

    const pane = Array.from(document.querySelectorAll('.el-tab-pane')).find(
      (node) => (node as HTMLElement).style.display !== 'none'
        && node.textContent?.includes('嵌入处理记录本次输入文本'),
    ) as HTMLElement | undefined
    const view = Array.from(pane?.querySelectorAll('button') ?? []).find(
      (node) => node.textContent?.trim() === '查看',
    ) as HTMLButtonElement | undefined
    expect(view).toBeTruthy()
    view?.click()
    await flushPromises()

    expect(mocks.fetchEmbedCall).toHaveBeenCalledWith(1)
    expect(document.body.textContent).toContain('嵌入处理详情')
    expect(document.body.textContent).toContain('记忆文本')
  })

  it('队列页展示调度器、空间蒸馏计划与待审批草稿', async () => {
    const el = await boot()
    expect(el.textContent).toContain('后台调度器')
    expect(el.textContent).toContain('团队空间')
    expect(el.textContent).toContain('0 3 * * *')
    expect(el.textContent).toContain('24 小时')
    expect(el.textContent).toContain('跨 1 个空间')
  })
})
