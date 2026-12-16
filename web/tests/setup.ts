// 测试默认使用简体中文（与开发默认语言一致），避免 jsdom navigator.language=en-US 影响断言。
try {
  localStorage.setItem('sg-mem.locale', 'zh-CN')
} catch {
  // ignore
}
