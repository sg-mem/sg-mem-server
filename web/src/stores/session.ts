import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

import { fetchSession, loginRequest, logoutRequest } from '@/api'
import { normalizeLocale, setLocale } from '@/i18n'
import { useSpaceStore } from '@/stores/space'
import type { AdminUser } from '@/api/types'

/** 登录态：刷新页面时由 /admin/api/auth/session 一次确定（Cookie 会话）。 */
export const useSessionStore = defineStore('session', () => {
  const user = ref<AdminUser | null>(null)
  const hasAdmin = ref(true)
  const setupCompleted = ref(true)
  const expiresAt = ref<number | null>(null)
  const loaded = ref(false)
  const isLoggedIn = computed(() => user.value !== null)

  async function refresh(): Promise<void> {
    const info = await fetchSession()
    user.value = info.user
    if (info.user?.locale) {
      const accountLocale = normalizeLocale(info.user.locale)
      if (accountLocale) setLocale(accountLocale)
    }
    hasAdmin.value = info.hasAdmin
    setupCompleted.value = info.setupCompleted
    expiresAt.value = info.expiresAt
    loaded.value = true
  }

  async function signIn(name: string, password: string): Promise<void> {
    const result = await loginRequest(name, password)
    user.value = result.user ?? null
    await refresh()
  }

  async function signOut(): Promise<void> {
    try {
      await logoutRequest()
    } finally {
      clear()
    }
  }

  function clear(): void {
    user.value = null
    expiresAt.value = null
    useSpaceStore().clear()
  }

  return {
    user,
    hasAdmin,
    setupCompleted,
    expiresAt,
    loaded,
    isLoggedIn,
    refresh,
    signIn,
    signOut,
    clear,
  }
})
