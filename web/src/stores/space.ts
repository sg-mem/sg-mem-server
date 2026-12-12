import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

import { fetchSpaces } from '@/api'
import type { SpaceSummary } from '@/api/types'
import { currentSpaceId, setCurrentSpaceId } from '@/api/client'

/** 当前空间：列表 + 选中项；选中项持久化到 localStorage，由 axios 拦截器注入请求头。 */
export const useSpaceStore = defineStore('space', () => {
  const spaces = ref<SpaceSummary[]>([])
  const currentId = ref<string>(currentSpaceId())
  const loading = ref(false)
  const loaded = ref(false)

  const current = computed(() => spaces.value.find((space) => space.id === currentId.value) ?? null)

  function select(id: string): void {
    currentId.value = id
    setCurrentSpaceId(id)
  }

  async function refresh(view: 'mine' | 'all' = 'mine'): Promise<void> {
    loading.value = true
    try {
      const result = await fetchSpaces(view)
      spaces.value = result.spaces.filter((space) => space.status !== 'trashed')
      if (!spaces.value.some((space) => space.id === currentId.value)) {
        select(spaces.value[0]?.id ?? '')
      }
      loaded.value = true
    } finally {
      loading.value = false
    }
  }

  function clear(): void {
    spaces.value = []
    loaded.value = false
    select('')
  }

  return { spaces, currentId, current, loading, loaded, select, refresh, clear }
})
