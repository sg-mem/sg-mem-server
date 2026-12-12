import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'

import 'element-plus/dist/index.css'
import './styles.css'

import App from './App.vue'
import router from './router'
import { UNAUTHORIZED_EVENT } from './api/client'
import { useSessionStore } from './stores/session'

const app = createApp(App)
app.use(createPinia())
app.use(ElementPlus, { locale: zhCn })
app.use(router)

// 任意接口 401：清登录态并跳登录页，保留原路径供登录后返回。
window.addEventListener(UNAUTHORIZED_EVENT, () => {
  const session = useSessionStore()
  session.clear()
  const current = router.currentRoute.value
  if (current.name !== 'login') {
    void router.replace({
      name: 'login',
      query: current.fullPath !== '/' ? { redirect: current.fullPath } : undefined,
    })
  }
})

app.mount('#app')
