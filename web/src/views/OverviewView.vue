<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import { fetchCurrentSpace, fetchSpace } from '@/api'
import type { CurrentSpaceInfo, SpaceDetail } from '@/api/types'
import { useSessionStore } from '@/stores/session'
import { useSpaceStore } from '@/stores/space'

const router = useRouter()
const session = useSessionStore()
const spaceStore = useSpaceStore()

const loading = ref(true)
const error = ref('')
const current = ref<CurrentSpaceInfo | null>(null)
const detail = ref<SpaceDetail | null>(null)

const stats = computed(() => detail.value?.stats)
const canManage = computed(() => Boolean(detail.value?.canManage))
const spaceBase = computed(() => (current.value ? `/spaces/${current.value.spaceId}` : '/spaces'))

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    if (!spaceStore.loaded) await spaceStore.refresh(session.user?.role === 'admin' ? 'all' : 'mine')
    current.value = await fetchCurrentSpace()
    if (current.value?.spaceId) {
      detail.value = (await fetchSpace(current.value.spaceId)).space
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载失败'
  } finally {
    loading.value = false
  }
}

function goto(path: string): void {
  void router.push(path)
}

onMounted(load)
</script>

<template>
  <div v-loading="loading" class="page">
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />

    <el-card v-if="current" shadow="never" class="block">
      <template #header>
        <div class="card-head">
          <b>当前空间 · {{ current.space.spaceName || current.space.spaceId }}</b>
          <el-tag size="small">{{ current.space.role }} · {{ current.space.memoryAccess }}</el-tag>
        </div>
      </template>
      <el-descriptions :column="4" border>
        <el-descriptions-item label="条目">{{ stats?.entries ?? 0 }}</el-descriptions-item>
        <el-descriptions-item label="成员">{{ stats?.members ?? 0 }}</el-descriptions-item>
        <el-descriptions-item label="文件">{{ stats?.files ?? 0 }}</el-descriptions-item>
        <el-descriptions-item label="捕获行数">{{ stats?.captures?.lines ?? 0 }}</el-descriptions-item>
      </el-descriptions>
      <div class="quick">
        <el-button type="primary" @click="goto('/search')">检索记忆</el-button>
        <el-button @click="goto(`${spaceBase}?tab=members`)">成员与权限</el-button>
        <el-button @click="goto(`${spaceBase}?tab=settings`)">空间设置</el-button>
        <el-button @click="goto(`${spaceBase}?tab=rules`)">空间规则</el-button>
        <el-button v-if="canManage" @click="goto(`${spaceBase}?tab=distill`)">蒸馏审批</el-button>
      </div>
      <p class="muted mono">{{ current.spaceDir }}</p>
    </el-card>

    <el-card v-if="current" shadow="never" class="block">
      <template #header><b>怎么用</b></template>
      <ul class="tips">
        <li>个人记忆在 <code>user/&lt;你的用户 ID&gt;/</code>，只默认给你自己看；空间共享内容在 <code>public/</code>。</li>
        <li>把个人经验共享到公共区是「复制」：原条目不变，副本记 `copiedFrom`。</li>
        <li>公共区的经验/文档建议由「蒸馏审批」产出，而不是把个人记忆平铺过去。</li>
        <li>key 与成员权限由右上角账号菜单和「成员与权限」管理，client API 的读写范围跟着 key 授权走。</li>
      </ul>
    </el-card>
  </div>
</template>

<style scoped>
.block {
  margin-bottom: 18px;
}
.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.quick {
  margin-top: 14px;
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}
.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  margin: 12px 0 0;
}
.tips {
  margin: 0;
  padding-left: 20px;
  line-height: 1.9;
}
</style>
