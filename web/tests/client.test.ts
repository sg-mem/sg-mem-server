import { describe, expect, it, vi } from 'vitest'
import { AxiosError, type AxiosResponse } from 'axios'

import {
  ApiError,
  SPACE_STORAGE_KEY,
  UNAUTHORIZED_EVENT,
  http,
  probeHealth,
  setCurrentSpaceId,
} from '@/api/client'
import { fetchSession } from '@/api'

function respond(body: unknown, status = 200): void {
  http.defaults.adapter = async (config) =>
    ({
      data: body,
      status,
      statusText: 'OK',
      headers: {},
      config,
    }) as AxiosResponse
}

describe('api client', () => {
  it('把 {ok:false} 信封转成 ApiError', async () => {
    respond({ ok: false, message: '管理员账号或密码错误' })
    await expect(fetchSession()).rejects.toBeInstanceOf(ApiError)
    await expect(fetchSession()).rejects.toThrow('管理员账号或密码错误')
  })

  it('401 时广播 unauthorized 事件并给出一句提示', async () => {
    const listener = vi.fn()
    window.addEventListener(UNAUTHORIZED_EVENT, listener)
    http.defaults.adapter = async (config) => {
      const response = {
        data: { ok: false, error: 'unauthorized', message: '管理后台需要登录' },
        status: 401,
        statusText: 'Unauthorized',
        headers: {},
        config,
      } as AxiosResponse
      throw new AxiosError('Request failed', 'ERR_BAD_REQUEST', config, null, response)
    }
    await expect(fetchSession()).rejects.toThrow('管理后台需要登录')
    expect(listener).toHaveBeenCalledTimes(1)
    window.removeEventListener(UNAUTHORIZED_EVENT, listener)
  })

  it('连接不上服务时给出可读提示', async () => {
    http.defaults.adapter = async (config) => {
      throw new AxiosError('Network Error', 'ERR_NETWORK', config, null, undefined)
    }
    await expect(fetchSession()).rejects.toThrow('无法连接 sg-mem 服务')
  })

  it('probeHealth 在服务不可用时返回 false 而不抛错', async () => {
    await expect(probeHealth()).resolves.toBe(false)
  })

  it('已选空间时自动注入 X-SG-MEM-Space，登录接口不注入', async () => {
    const seen: Record<string, string | undefined> = {}
    http.defaults.adapter = async (config) => {
      seen[config.url || ''] = (config.headers?.['X-SG-MEM-Space'] as string) || undefined
      return { data: { ok: true }, status: 200, statusText: 'OK', headers: {}, config } as AxiosResponse
    }
    setCurrentSpaceId('sp_demo')
    expect(localStorage.getItem(SPACE_STORAGE_KEY)).toBe('sp_demo')
    await http.post('/memory/list', {})
    await http.post('/auth/login', {})
    expect(seen['/memory/list']).toBe('sp_demo')
    expect(seen['/auth/login']).toBeUndefined()
    setCurrentSpaceId('')
  })
})
