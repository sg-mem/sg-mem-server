import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick, type App as VueApp } from 'vue'
import ElementPlus from 'element-plus'
import { flushPromises } from '@vue/test-utils'

const mocks = vi.hoisted(() => ({
  listMemory: vi.fn(),
  readMemory: vi.fn(),
  solveDecision: vi.fn(),
}))

vi.mock('@/api', () => ({
  listMemory: mocks.listMemory,
  readMemory: mocks.readMemory,
  solveDecision: mocks.solveDecision,
}))

import DecisionView from '@/views/DecisionView.vue'

const entry = {
  uri: 'user/u1/decisions/2026-12-01-abc.md',
  type: 'decision',
  title: '选方案 B',
  tags: [],
  created: '2026-12-01T10:00:00+08:00',
  updated: '2026-12-01T10:00:00+08:00',
}

describe('决策页：历史决策', () => {
  let app: VueApp | null = null
  let el: HTMLElement | null = null

  beforeEach(() => {
    vi.clearAllMocks()
    mocks.listMemory.mockResolvedValue({
      ok: true,
      total: 1,
      offset: 0,
      entries: [entry],
      counts: { decision: 1 },
    })
    mocks.readMemory.mockResolvedValue({
      ...entry,
      ok: true,
      links: [],
      content: '# 选方案 B\n\n选了 B，理由是成本低。',
    })
    mocks.solveDecision.mockResolvedValue({
      ok: true,
      selected: '方案 B',
      answer: '选 B',
      rationale: '成本低',
      confidence: 0.8,
      evidence: [],
      model: 'stub',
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
    el = document.createElement('div')
    document.body.appendChild(el)
    app = createApp({ render: () => h(DecisionView) }).use(ElementPlus)
    app.mount(el)
    await flushPromises()
    return el
  }

  it('展示历史决策并可查看全文', async () => {
    const root = await mountView()
    expect(mocks.listMemory).toHaveBeenCalledWith({ type: 'decision', limit: 20 })
    expect(root.textContent).toContain('历史决策')
    expect(root.textContent).toContain('选方案 B')

    const view = Array.from(root.querySelectorAll('button')).find(
      (node) => node.textContent?.trim() === '查看全文',
    ) as HTMLButtonElement
    view.click()
    await flushPromises()
    await nextTick()

    expect(mocks.readMemory).toHaveBeenCalledWith(entry.uri)
    expect(document.body.textContent).toContain('选了 B，理由是成本低。')
  })

  it('决策完成后刷新历史列表', async () => {
    const root = await mountView()
    const textareas = root.querySelectorAll('textarea')
    ;(textareas[0] as HTMLTextAreaElement).value = '用哪个方案？'
    textareas[0].dispatchEvent(new Event('input', { bubbles: true }))
    ;(textareas[1] as HTMLTextAreaElement).value = '方案 A\n方案 B'
    textareas[1].dispatchEvent(new Event('input', { bubbles: true }))
    await nextTick()

    const solve = Array.from(root.querySelectorAll('button')).find(
      (node) => node.textContent?.trim() === '开始决策',
    ) as HTMLButtonElement
    solve.click()
    await flushPromises()

    expect(mocks.solveDecision).toHaveBeenCalled()
    expect(mocks.listMemory.mock.calls.length).toBeGreaterThanOrEqual(2)
  })
})
