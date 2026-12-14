import { describe, expect, it } from 'vitest'

import { escapeHtml, renderMarkdown } from '@/utils/markdown'

describe('escapeHtml', () => {
  it('转义 HTML 特殊字符', () => {
    expect(escapeHtml('<script>alert("x") & y</script>')).toBe(
      '&lt;script&gt;alert(&quot;x&quot;) &amp; y&lt;/script&gt;',
    )
  })
})

describe('renderMarkdown', () => {
  it('段落与加粗', () => {
    expect(renderMarkdown('**结论：** 端口用 31799')).toBe(
      '<p><strong>结论：</strong> 端口用 31799</p>',
    )
  })

  it('多行段落用 <br/> 分段', () => {
    expect(renderMarkdown('第一行\n第二行')).toBe('<p>第一行<br/>第二行</p>')
  })

  it('不把模型输出里的标签当成 HTML', () => {
    expect(renderMarkdown('<img src=x onerror=alert(1)>')).toBe(
      '<p>&lt;img src=x onerror=alert(1)&gt;</p>',
    )
  })

  it('代码块原样转义', () => {
    expect(renderMarkdown('```\nif (a < b) {}\n```')).toBe(
      '<pre class="md-code"><code>if (a &lt; b) {}</code></pre>',
    )
  })

  it('行内代码', () => {
    expect(renderMarkdown('执行 `npm run build`')).toBe(
      '<p>执行 <code>npm run build</code></p>',
    )
  })

  it('表格', () => {
    expect(renderMarkdown('| 项目 | 端口 |\n| --- | --- |\n| 服务 | 31799 |')).toBe(
      '<table><thead><tr><th>项目</th><th>端口</th></tr></thead>' +
        '<tbody><tr><td>服务</td><td>31799</td></tr></tbody></table>',
    )
  })

  it('无序列表', () => {
    expect(renderMarkdown('- 一\n- 二')).toBe('<ul><li>一</li><li>二</li></ul>')
  })

  it('有序列表', () => {
    expect(renderMarkdown('1. 一\n2. 二')).toBe('<ol><li>一</li><li>二</li></ol>')
  })

  it('标题', () => {
    expect(renderMarkdown('## 总结')).toBe('<h2>总结</h2>')
  })

  it('裸链接转成新窗口链接，末尾中文标点不吞进 href', () => {
    expect(renderMarkdown('见 https://example.com/doc。')).toBe(
      '<p>见 <a href="https://example.com/doc" target="_blank" rel="noopener noreferrer">https://example.com/doc</a>。</p>',
    )
  })

  it('不会把加粗里的 HTML 放行', () => {
    expect(renderMarkdown('**<b>x</b>**')).toBe('<p><strong>&lt;b&gt;x&lt;/b&gt;</strong></p>')
  })
})
