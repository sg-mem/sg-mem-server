import { afterEach, describe, expect, it, vi } from 'vitest'

import { agentChatStream } from '@/api'

const encoder = new TextEncoder()

function responseFrom(chunks: string[]): Response {
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk))
      controller.close()
    },
  })
  return new Response(stream, {
    status: 200,
    headers: { 'content-type': 'text/event-stream' },
  })
}

describe('agentChatStream', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('解析 SSE 帧并回调思考、正文、工具步骤与完成结果', async () => {
    const frames = [
      'event: meta\ndata: {"mode":"agent","model":"stub","maxSteps":6}\n\n',
      'event: reasoning\ndata: {"delta":"先想一下"}\n\n',
      'event: content\ndata: {"delta":"你"}\n\n',
      'event: content\ndata: {"delta":"好"}\n\n',
      'event: step_start\ndata: {"tool":"memory_search","args":{"query":"x"}}\n\n',
      'event: step\ndata: {"tool":"memory_search","args":{"query":"x"},"ok":true,"ms":5}\n\n',
      'event: done\ndata: {"ok":true,"mode":"agent","answer":"你好","steps":[],"citations":[]}\n\n',
    ]
    // 故意把一帧拆到两个 chunk 里，验证跨包缓冲。
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(responseFrom([frames.slice(0, 3).join(''), frames.slice(3).join('')])),
    )

    const reasoning: string[] = []
    const content: string[] = []
    const tools: string[] = []
    const metas: string[] = []
    let done: unknown = null

    await agentChatStream('hi', [], {
      onMeta(meta) {
        metas.push(meta.mode)
      },
      onReasoning(delta) {
        reasoning.push(delta)
      },
      onContent(delta) {
        content.push(delta)
      },
      onStepStart(step) {
        tools.push(`start:${step.tool}`)
      },
      onStep(step) {
        tools.push(`end:${step.tool}`)
      },
      onDone(result) {
        done = result
      },
    })

    expect(metas).toEqual(['agent'])
    expect(reasoning.join('')).toBe('先想一下')
    expect(content.join('')).toBe('你好')
    expect(tools).toEqual(['start:memory_search', 'end:memory_search'])
    expect((done as { answer: string }).answer).toBe('你好')
  })

  it('401 时抛错并广播登出事件', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ ok: false, message: '需要登录' }), { status: 401 }),
      ),
    )
    const listener = vi.fn()
    window.addEventListener('sgm:unauthorized', listener)
    await expect(agentChatStream('hi', [], {})).rejects.toThrow('登录已失效')
    expect(listener).toHaveBeenCalled()
    window.removeEventListener('sgm:unauthorized', listener)
  })
})
