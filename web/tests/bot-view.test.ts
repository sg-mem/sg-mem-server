import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick, type App as VueApp } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus, { ElMessageBox } from 'element-plus'
import { flushPromises } from '@vue/test-utils'

const mocks = vi.hoisted(() => ({
  agentChat: vi.fn(),
  agentChatStream: vi.fn(),
  createAgentSession: vi.fn(),
  deleteAgentSession: vi.fn(),
  fetchAgentSessionMessages: vi.fn(),
  listAgentSessions: vi.fn(),
  readMemory: vi.fn(),
  renameAgentSession: vi.fn(),
  truncateAgentSession: vi.fn(),
  fetchSpaces: vi.fn(),
}))

vi.mock('@/api', () => ({
  agentChat: mocks.agentChat,
  agentChatStream: mocks.agentChatStream,
  createAgentSession: mocks.createAgentSession,
  deleteAgentSession: mocks.deleteAgentSession,
  fetchAgentSessionMessages: mocks.fetchAgentSessionMessages,
  listAgentSessions: mocks.listAgentSessions,
  readMemory: mocks.readMemory,
  renameAgentSession: mocks.renameAgentSession,
  truncateAgentSession: mocks.truncateAgentSession,
  fetchSpaces: mocks.fetchSpaces,
}))

import BotView from '@/views/BotView.vue'
import { useSpaceStore } from '@/stores/space'

const session = {
  id: 's1',
  title: '部署端口',
  createdAt: '2026-12-14T17:00:00+08:00',
  updatedAt: '2026-12-14T17:01:00+08:00',
  messageCount: 2,
}

const agentAnswer = {
  ok: true,
  mode: 'agent',
  answer: '**结论：** 端口用 31799',
  model: 'stub',
  searchMode: 'keyword',
  steps: [
    { tool: 'memory_search', args: { query: '部署端口' }, ok: true, ms: 8, summary: '命中 1 条' },
    { tool: 'memory_read', args: { uri: 'user/u1/memories/preferences/p1.md' }, ok: true, ms: 2 },
  ],
  citations: [
    {
      uri: 'user/u1/memories/preferences/p1.md',
      type: 'preference',
      title: '部署偏好',
    },
  ],
}

interface StreamHandlers {
  onMeta?: (meta: { mode: string; model?: string }) => void
  onReasoning?: (delta: string) => void
  onContent?: (delta: string) => void
  onStepStart?: (step: { tool: string; args: Record<string, string> }) => void
  onStep?: (step: { tool: string; args: Record<string, string>; ok: boolean; ms?: number }) => void
  onDone?: (result: typeof agentAnswer) => void
}

describe('Agent Bot：对话式交互', () => {
  let app: VueApp | null = null
  let el: HTMLElement | null = null

  beforeEach(() => {
    vi.clearAllMocks()
    mocks.fetchSpaces.mockResolvedValue({ ok: true, view: 'mine', spaces: [] })
    mocks.listAgentSessions.mockResolvedValue({ ok: true, sessions: [] })
    mocks.createAgentSession.mockResolvedValue({ ok: true, session })
    mocks.fetchAgentSessionMessages.mockResolvedValue({
      ok: true,
      session,
      messages: [],
    })
    mocks.deleteAgentSession.mockResolvedValue({ ok: true })
    mocks.renameAgentSession.mockResolvedValue({ ok: true, session })
    mocks.truncateAgentSession.mockResolvedValue({ ok: true, deleted: 1 })
    mocks.agentChatStream.mockImplementation(
      async (_message: string, _history: unknown, handlers: StreamHandlers) => {
        handlers.onMeta?.({ mode: 'agent', model: 'stub' })
        handlers.onReasoning?.('先想一下')
        handlers.onStepStart?.({ tool: 'memory_search', args: { query: '部署端口' } })
        handlers.onStep?.({ tool: 'memory_search', args: { query: '部署端口' }, ok: true, ms: 8 })
        handlers.onContent?.('**结论：** 端口用 31799')
        handlers.onDone?.(agentAnswer)
      },
    )
    mocks.readMemory.mockResolvedValue({
      ok: true,
      uri: 'user/u1/memories/preferences/p1.md',
      type: 'preference',
      title: '部署偏好',
      tags: [],
      created: '2026-12-01T10:00:00+08:00',
      updated: '2026-12-01T10:00:00+08:00',
      links: [],
      content: '# 部署偏好\n\n端口用 31799',
    })
  })

  afterEach(() => {
    app?.unmount()
    el?.remove()
    document.body.innerHTML = ''
    app = null
    el = null
  })

  async function mountView(): Promise<HTMLElement> {
    const pinia = createPinia()
    setActivePinia(pinia)
    const space = useSpaceStore()
    space.loaded = true
    space.spaces = [
      {
        id: 'sp_1',
        name: 'demo 空间',
        ownerUserId: 'u1',
        status: 'active',
        storageMode: 'local',
        storagePath: '/tmp/sp_1',
      },
    ]
    space.select('sp_1')
    el = document.createElement('div')
    document.body.appendChild(el)
    app = createApp({ render: () => h(BotView) }).use(pinia).use(ElementPlus)
    app.mount(el)
    await flushPromises()
    return el
  }

  function findButton(root: HTMLElement, label: string): HTMLButtonElement | undefined {
    return Array.from(root.querySelectorAll('button')).find(
      (node) => node.textContent?.trim() === label,
    ) as HTMLButtonElement | undefined
  }

  async function typeAndSend(root: HTMLElement, text: string): Promise<void> {
    const textarea = root.querySelector('textarea') as HTMLTextAreaElement
    textarea.value = text
    textarea.dispatchEvent(new Event('input', { bubbles: true }))
    await nextTick()
    findButton(root, '发送')?.click()
    await flushPromises()
  }

  it('流式展示思考过程、工具调用、回答与引用', async () => {
    const root = await mountView()
    await typeAndSend(root, '部署端口是多少')

    expect(mocks.createAgentSession).toHaveBeenCalled()
    expect(mocks.agentChatStream).toHaveBeenCalledTimes(1)
    expect(mocks.agentChatStream.mock.calls[0][0]).toBe('部署端口是多少')
    expect(root.textContent).toContain('部署端口是多少')
    expect(root.textContent).toContain('端口用 31799')
    expect(root.textContent).toContain('工具调用')
    expect(root.textContent).toContain('部署偏好')
    expect(root.textContent).toContain('agent')

    expect(root.querySelector('.thinking-body')).toBeNull()
    ;(root.querySelector('.thinking-head') as HTMLButtonElement).click()
    await nextTick()
    expect(root.textContent).toContain('先想一下')

    ;(root.querySelector('.steps .el-collapse-item__header') as HTMLElement).click()
    await flushPromises()
    expect(root.textContent).toContain('memory_search')
    expect(root.textContent).toContain('memory_read')
    expect(root.textContent).toContain('命中 1 条')
  })

  it('刷新后从服务端恢复对话：未完成的回答显示为可重新生成', async () => {
    mocks.listAgentSessions.mockResolvedValue({ ok: true, sessions: [session] })
    mocks.fetchAgentSessionMessages.mockResolvedValue({
      ok: true,
      session,
      messages: [
        {
          id: 1,
          role: 'user',
          content: '部署端口是多少',
          createdAt: '2026-12-14T17:00:30+08:00',
        },
        {
          id: 2,
          role: 'assistant',
          content: '端口用',
          interrupted: true,
          createdAt: '2026-12-14T17:00:31+08:00',
        },
      ],
    })
    const root = await mountView()

    expect(root.textContent).toContain('部署端口是多少')
    expect(root.textContent).toContain('上次回答没有完成')
    expect(root.textContent).toContain('重新生成')
    expect(root.textContent).toContain('端口用')
  })

  it('重命名会话调用服务端接口', async () => {
    mocks.listAgentSessions.mockResolvedValue({ ok: true, sessions: [session], total: 1 })
    const prompt = vi.spyOn(ElMessageBox, 'prompt').mockResolvedValue({ value: '新标题' } as never)
    const root = await mountView()
    const edit = root.querySelector('.session-edit') as HTMLElement
    expect(edit).toBeTruthy()
    edit.click()
    await flushPromises()

    expect(mocks.renameAgentSession).toHaveBeenCalledWith('s1', '新标题')
    prompt.mockRestore()
  })

  it('搜索会话时按标题查询', async () => {
    const root = await mountView()
    const input = root.querySelector('.sessions-search input') as HTMLInputElement
    input.value = '部署'
    input.dispatchEvent(new Event('input', { bubbles: true }))
    await new Promise((resolve) => setTimeout(resolve, 400))
    await flushPromises()

    const lastCall = mocks.listAgentSessions.mock.calls.at(-1)
    expect(lastCall?.[0]).toMatchObject({ q: '部署', offset: 0 })
  })

  it('切换会话加载对应的服务端消息', async () => {
    const second = { ...session, id: 's2', title: '另一个对话' }
    mocks.listAgentSessions.mockResolvedValue({ ok: true, sessions: [session, second] })
    mocks.fetchAgentSessionMessages.mockImplementation(async (id: string) => ({
      ok: true,
      session: id === 's1' ? session : second,
      messages:
        id === 's1'
          ? [{ id: 1, role: 'user', content: '第一个会话的问题', createdAt: '2026-12-14T17:00:00+08:00' }]
          : [{ id: 2, role: 'user', content: '第二个会话的问题', createdAt: '2026-12-14T17:01:00+08:00' }],
    }))
    const root = await mountView()
    expect(root.textContent).toContain('第一个会话的问题')

    const items = root.querySelectorAll('.session-item')
    expect(items.length).toBe(2)
    ;(items[1] as HTMLElement).click()
    await flushPromises()

    expect(root.textContent).toContain('第二个会话的问题')
    expect(root.textContent).not.toContain('第一个会话的问题')
  })

  it('对未完成回答点重新生成：先回滚服务端尾部再重发', async () => {
    mocks.listAgentSessions.mockResolvedValue({ ok: true, sessions: [session] })
    mocks.fetchAgentSessionMessages.mockResolvedValue({
      ok: true,
      session,
      messages: [
        { id: 1, role: 'user', content: '部署端口是多少', createdAt: '2026-12-14T17:00:30+08:00' },
        { id: 2, role: 'assistant', content: '端口用', interrupted: true, createdAt: '2026-12-14T17:00:31+08:00' },
      ],
    })
    const root = await mountView()
    findButton(root, '重新生成')?.click()
    await flushPromises()

    expect(mocks.truncateAgentSession).toHaveBeenCalledWith('s1', 0)
    expect(mocks.agentChatStream).toHaveBeenCalledTimes(1)
    expect(mocks.agentChatStream.mock.calls[0][0]).toBe('部署端口是多少')
  })

  it('可以停止等待中的流式回答，停止后显示已停止而不是错误', async () => {
    let aborted = false
    mocks.agentChatStream.mockImplementationOnce(
      (
        _message: string,
        _history: unknown,
        _handlers: StreamHandlers,
        options: { signal?: AbortSignal },
      ) =>
        new Promise((_resolve, reject) => {
          options?.signal?.addEventListener('abort', () => {
            aborted = true
            reject(new DOMException('aborted', 'AbortError'))
          })
        }),
    )
    const root = await mountView()
    const textarea = root.querySelector('textarea') as HTMLTextAreaElement
    textarea.value = '这个问题很慢'
    textarea.dispatchEvent(new Event('input', { bubbles: true }))
    await nextTick()
    findButton(root, '发送')?.click()
    await flushPromises()
    expect(root.textContent).toContain('停止')

    findButton(root, '停止')?.click()
    await flushPromises()

    expect(aborted).toBe(true)
    expect(root.textContent).toContain('（已停止回答）')
    expect(findButton(root, '重试')).toBeUndefined()
  })

  it('点击引用打开记忆全文', async () => {
    const root = await mountView()
    await typeAndSend(root, '部署端口是多少')

    const chip = root.querySelector('.citation') as HTMLButtonElement
    expect(chip).toBeTruthy()
    chip.click()
    await flushPromises()

    expect(mocks.readMemory).toHaveBeenCalledWith('user/u1/memories/preferences/p1.md')
    expect(document.body.textContent).toContain('端口用 31799')
  })

  it('第二轮把前面的问答作为 history 回传给服务端', async () => {
    const root = await mountView()
    await typeAndSend(root, '部署端口是多少')
    await typeAndSend(root, '那 embedding 用哪个模型？')

    const secondCall = mocks.agentChatStream.mock.calls[1]
    expect(secondCall[0]).toBe('那 embedding 用哪个模型？')
    expect(secondCall[1]).toEqual([
      { role: 'user', content: '部署端口是多少' },
      { role: 'assistant', content: '**结论：** 端口用 31799' },
    ])
    expect(secondCall[3]).toMatchObject({ sessionId: expect.any(String) })
  })
})
