/**
 * 管理台 i18n：轻量实现（无第三方依赖）。
 *
 * - 语言包是扁平 JSON：key（m.<hash>）→ 文案；zh-CN 为源语言，其余语言缺失 key 时回退。
 * - `t(key, params)` 读取响应式 `locale`，在模板/计算属性里调用会随语言切换自动重渲染。
 * - 语言优先级：账号 users.locale（登录后由 session store 应用）> localStorage > 浏览器 > zh-CN。
 */
import { computed, ref } from 'vue'
import elementZhCn from 'element-plus/es/locale/lang/zh-cn'
import elementZhTw from 'element-plus/es/locale/lang/zh-tw'
import elementEn from 'element-plus/es/locale/lang/en'
import elementHi from 'element-plus/es/locale/lang/hi'
import elementEs from 'element-plus/es/locale/lang/es'
import elementFr from 'element-plus/es/locale/lang/fr'

import zhCN from './locales/zh-CN.json'
import zhTW from './locales/zh-TW.json'
import enUS from './locales/en-US.json'
import hiIN from './locales/hi-IN.json'
import esES from './locales/es-ES.json'
import frFR from './locales/fr-FR.json'

export type LocaleCode = 'zh-CN' | 'zh-TW' | 'en-US' | 'hi-IN' | 'es-ES' | 'fr-FR'

export const LOCALE_STORAGE_KEY = 'sg-mem.locale'

export const SUPPORTED_LOCALES: LocaleCode[] = ['zh-CN', 'zh-TW', 'en-US', 'hi-IN', 'es-ES', 'fr-FR']

/** 语言菜单显示名：用各语言自己的名字，不翻译。 */
export const LOCALE_LABELS: Record<LocaleCode, string> = {
  'zh-CN': '简体中文',
  'zh-TW': '繁體中文',
  'en-US': 'English',
  'hi-IN': 'हिन्दी',
  'es-ES': 'Español',
  'fr-FR': 'Français',
}

const MESSAGES: Record<LocaleCode, Record<string, string>> = {
  'zh-CN': zhCN as Record<string, string>,
  'zh-TW': zhTW as Record<string, string>,
  'en-US': enUS as Record<string, string>,
  'hi-IN': hiIN as Record<string, string>,
  'es-ES': esES as Record<string, string>,
  'fr-FR': frFR as Record<string, string>,
}

const FALLBACKS: Record<LocaleCode, LocaleCode[]> = {
  'zh-CN': ['zh-CN', 'en-US'],
  'zh-TW': ['zh-TW', 'zh-CN', 'en-US'],
  'en-US': ['en-US', 'zh-CN'],
  'hi-IN': ['hi-IN', 'en-US', 'zh-CN'],
  'es-ES': ['es-ES', 'en-US', 'zh-CN'],
  'fr-FR': ['fr-FR', 'en-US', 'zh-CN'],
}

const ELEMENT_LOCALES: Record<LocaleCode, typeof elementZhCn> = {
  'zh-CN': elementZhCn,
  'zh-TW': elementZhTw,
  'en-US': elementEn as typeof elementZhCn,
  'hi-IN': elementHi as typeof elementZhCn,
  'es-ES': elementEs as typeof elementZhCn,
  'fr-FR': elementFr as typeof elementZhCn,
}

const ALIAS: Record<string, LocaleCode> = {
  zh: 'zh-CN', 'zh-cn': 'zh-CN', 'zh-hans': 'zh-CN', 'zh-sg': 'zh-CN', 'zh-hans-cn': 'zh-CN',
  'zh-tw': 'zh-TW', 'zh-hant': 'zh-TW', 'zh-hk': 'zh-TW', 'zh-mo': 'zh-TW', 'zh-hant-tw': 'zh-TW',
  en: 'en-US', 'en-us': 'en-US', 'en-gb': 'en-US',
  hi: 'hi-IN', 'hi-in': 'hi-IN',
  es: 'es-ES', 'es-es': 'es-ES', 'es-mx': 'es-ES',
  fr: 'fr-FR', 'fr-fr': 'fr-FR', 'fr-ca': 'fr-FR',
}

export function normalizeLocale(value: unknown): LocaleCode | null {
  const raw = String(value ?? '').trim().toLowerCase().replace(/_/g, '-')
  if (!raw) return null
  if (ALIAS[raw]) return ALIAS[raw]
  const supported = SUPPORTED_LOCALES.find((code) => code.toLowerCase() === raw)
  if (supported) return supported
  return ALIAS[raw.split('-')[0]] ?? null
}

function detectLocale(): LocaleCode {
  try {
    const stored = normalizeLocale(localStorage.getItem(LOCALE_STORAGE_KEY))
    if (stored) return stored
  } catch {
    // localStorage 不可用时忽略
  }
  if (typeof navigator !== 'undefined') {
    const fromBrowser = normalizeLocale(navigator.language)
    if (fromBrowser) return fromBrowser
  }
  return 'zh-CN'
}

export const locale = ref<LocaleCode>(detectLocale())

export function applyDocumentLocale(code: LocaleCode): void {
  if (typeof document !== 'undefined') {
    document.documentElement.lang = code
  }
}

export function setLocale(value: unknown): LocaleCode {
  const code = normalizeLocale(value) ?? 'zh-CN'
  locale.value = code
  applyDocumentLocale(code)
  try {
    localStorage.setItem(LOCALE_STORAGE_KEY, code)
  } catch {
    // 隐私模式忽略
  }
  return code
}

/** 应用启动时调用：把 <html lang> 同步为当前语言。 */
export function initLocale(): void {
  applyDocumentLocale(locale.value)
}

export function t(key: string, params?: Record<string, unknown>): string {
  const chain = FALLBACKS[locale.value] ?? FALLBACKS['zh-CN']
  let text = key
  for (const code of chain) {
    const value = MESSAGES[code]?.[key]
    if (value) {
      text = value
      break
    }
  }
  if (params) {
    text = text.replace(/\{(\w+)\}/g, (match, name: string) =>
      Object.prototype.hasOwnProperty.call(params, name) ? String(params[name] ?? '') : match,
    )
  }
  return text
}

/** Element Plus 组件的语言包，绑定到 App.vue 的 el-config-provider。 */
export const elementLocale = computed(() => ELEMENT_LOCALES[locale.value] ?? elementZhCn)

/** 所有语言包键集合是否完整一致（测试/构建检查用）。 */
export function missingKeys(): Record<string, string[]> {
  const base = Object.keys(MESSAGES['zh-CN'])
  const result: Record<string, string[]> = {}
  for (const code of SUPPORTED_LOCALES) {
    const table = MESSAGES[code] ?? {}
    const missing = base.filter((key) => !table[key])
    if (missing.length) result[code] = missing
  }
  return result
}
