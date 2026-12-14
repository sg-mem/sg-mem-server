import axios, { type AxiosError, type AxiosResponse } from 'axios'

/** 统一错误：把后端 `{ok:false,message}` 信封与 HTTP 错误都收敛成一句人话。 */
export class ApiError extends Error {
  readonly status?: number

  constructor(message: string, status?: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

/** 401 时广播，由 main.ts 统一清登录态并跳登录页（避免请求层依赖 router）。 */
export const UNAUTHORIZED_EVENT = 'sgm:unauthorized'

export const SPACE_STORAGE_KEY = 'sgm.currentSpaceId'

/** 当前空间：请求拦截器统一注入，/auth 与 /bootstrap 不加。 */
export function currentSpaceId(): string {
  try {
    return localStorage.getItem(SPACE_STORAGE_KEY) || ''
  } catch {
    return ''
  }
}

export function setCurrentSpaceId(spaceId: string): void {
  try {
    if (spaceId) localStorage.setItem(SPACE_STORAGE_KEY, spaceId)
    else localStorage.removeItem(SPACE_STORAGE_KEY)
  } catch {
    // 隐私模式下 localStorage 可能不可用：忽略，按无空间处理。
  }
}

export const http = axios.create({
  baseURL: '/admin/api',
  withCredentials: true,
  timeout: 90_000,
  headers: { 'Content-Type': 'application/json' },
})

http.interceptors.request.use((config) => {
  const url = config.url || ''
  const skip = url.startsWith('/auth') || url.startsWith('/bootstrap')
  const spaceId = currentSpaceId()
  if (!skip && spaceId) {
    config.headers = config.headers ?? {}
    config.headers['X-SG-MEM-Space'] = spaceId
  }
  return config
})

http.interceptors.response.use(
  (response: AxiosResponse) => {
    const data = response.data as { ok?: boolean; message?: string; error?: string } | undefined
    if (data && typeof data === 'object' && data.ok === false) {
      throw new ApiError(data.message || data.error || '请求失败', response.status)
    }
    return response
  },
  (error: AxiosError) => {
    // 调用方主动取消（AbortController）不是错误，原样抛出让页面自己处理。
    if (axios.isCancel(error)) {
      throw error
    }
    const status = error.response?.status
    const body = error.response?.data as { message?: string; error?: string } | undefined
    if (status === 401) {
      window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT))
      throw new ApiError(body?.message || '登录已失效，请重新登录', status)
    }
    if (status === 403) {
      throw new ApiError(body?.message || '没有权限执行该操作', status)
    }
    if (error.code === 'ECONNABORTED') {
      throw new ApiError('请求超时：服务可能正在重启，请稍后重试', status)
    }
    if (!error.response) {
      throw new ApiError('无法连接 sg-mem 服务，请确认服务正在运行', status)
    }
    throw new ApiError(body?.message || body?.error || `HTTP ${status}`, status)
  },
)

/** 轮询 /health 走裸 axios：重启期间错误由调用方吞掉，不影响全局错误处理。 */
export async function probeHealth(): Promise<boolean> {
  try {
    const response = await axios.get('/health', { timeout: 3000 })
    return response.data?.ok === true
  } catch {
    return false
  }
}
