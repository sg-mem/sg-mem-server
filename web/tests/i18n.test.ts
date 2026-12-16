import { describe, expect, it, afterEach } from 'vitest'

import { LOCALE_LABELS, SUPPORTED_LOCALES, locale, missingKeys, normalizeLocale, setLocale, t } from '@/i18n'
import zhCN from '@/i18n/locales/zh-CN.json'
import zhTW from '@/i18n/locales/zh-TW.json'
import enUS from '@/i18n/locales/en-US.json'
import hiIN from '@/i18n/locales/hi-IN.json'
import esES from '@/i18n/locales/es-ES.json'
import frFR from '@/i18n/locales/fr-FR.json'

afterEach(() => {
  setLocale('zh-CN')
})

describe('i18n 基础', () => {
  it('六种语言包 key 集合一致且非空', () => {
    expect(SUPPORTED_LOCALES).toEqual(['zh-CN', 'zh-TW', 'en-US', 'hi-IN', 'es-ES', 'fr-FR'])
    expect(missingKeys()).toEqual({})
    for (const code of SUPPORTED_LOCALES) {
      expect(LOCALE_LABELS[code]).toBeTruthy()
    }
  })

  it('切换语言后 t() 返回对应文案', () => {
    const key = Object.keys(zhCN)[0]
    expect(t(key)).toBe((zhCN as Record<string, string>)[key])
    setLocale('en-US')
    expect(locale.value).toBe('en-US')
    expect(t(key)).toBe((enUS as Record<string, string>)[key])
    setLocale('zh-CN')
    expect(t(key)).toBe((zhCN as Record<string, string>)[key])
  })

  it('插值参数替换', () => {
    const entry = Object.entries(zhCN as Record<string, string>).find(([, value]) => value.includes('{p0}'))
    expect(entry).toBeTruthy()
    const [key, value] = entry as [string, string]
    const replaced = t(key, { p0: 'XYZ' })
    expect(replaced).toContain('XYZ')
    expect(replaced).not.toContain('{p0}')
    expect(value).toContain('{p0}')
  })

  it('所有语言包插值占位符与源语言一致', () => {
    const tables: Record<string, Record<string, string>> = {
      'zh-CN': zhCN, 'zh-TW': zhTW, 'en-US': enUS, 'hi-IN': hiIN, 'es-ES': esES, 'fr-FR': frFR,
    }
    const placeholders = (text: string): string[] => (text.match(/\{p\d+\}/g) ?? []).sort()
    for (const [code, table] of Object.entries(tables)) {
      for (const [key, source] of Object.entries(zhCN as Record<string, string>)) {
        expect(placeholders(table[key] ?? ''), `${code} ${key}`).toEqual(placeholders(source))
      }
    }
  })

  it('语言标签规范化', () => {
    expect(normalizeLocale('zh-Hant')).toBe('zh-TW')
    expect(normalizeLocale('zh_hans_cn')).toBe('zh-CN')
    expect(normalizeLocale('es-MX')).toBe('es-ES')
    expect(normalizeLocale('fr')).toBe('fr-FR')
    expect(normalizeLocale('xx')).toBeNull()
  })
})
