/**
 * 极简 Markdown → HTML：只覆盖 agent 回答里常见的语法。
 *
 * 先转义 HTML 再套标签，因此模型输出的内容不会被当成标签执行（够用的 XSS 防护）。
 * 支持：段落、标题（#~######）、无序/有序列表、引用、围栏代码块、行内代码、加粗、裸链接。
 */

const ESCAPES: Record<string, string> = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;',
}

export function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, (char) => ESCAPES[char] ?? char)
}

function renderInline(text: string): string {
  let out = escapeHtml(text)
  out = out.replace(/`([^`\n]+)`/g, '<code>$1</code>')
  out = out.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
  out = out.replace(/https?:\/\/[^\s<]+/g, (raw) => {
    const url = raw.replace(/[.,;:!?，。；：！？、）)\]}]+$/g, '')
    if (url === '') return raw
    return `<a href="${url}" target="_blank" rel="noopener noreferrer">${url}</a>${raw.slice(url.length)}`
  })
  return out
}

function splitTableRow(line: string): string[] {
  const text = line.trim().replace(/^\|/, '').replace(/\|$/, '')
  return text.split('|').map((cell) => cell.trim())
}

function renderTable(header: string[], rows: string[][]): string {
  const head = header.map((cell) => `<th>${renderInline(cell)}</th>`).join('')
  const body = rows
    .map(
      (row) =>
        `<tr>${header
          .map((_, index) => `<td>${renderInline(row[index] ?? '')}</td>`)
          .join('')}</tr>`,
    )
    .join('')
  return `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`
}

function isOrderedItem(line: string): boolean {
  return /^\s*\d+\.\s+/.test(line)
}

function isListItem(line: string): boolean {
  return /^\s*([-*+]|\d+\.)\s+/.test(line)
}

function stripMarker(line: string): string {
  return line.replace(/^\s*([-*+]|\d+\.)\s+/, '')
}

export function renderMarkdown(source: string): string {
  const lines = String(source ?? '')
    .replace(/\r\n?/g, '\n')
    .split('\n')
  const html: string[] = []
  let index = 0

  while (index < lines.length) {
    const line = lines[index]

    if (line.startsWith('```')) {
      const code: string[] = []
      index += 1
      while (index < lines.length && !lines[index].startsWith('```')) {
        code.push(lines[index])
        index += 1
      }
      index += 1
      html.push(`<pre class="md-code"><code>${escapeHtml(code.join('\n'))}</code></pre>`)
      continue
    }

    if (line.trim() === '') {
      index += 1
      continue
    }

    if (
      /^\s*\|.*\|\s*$/.test(line) &&
      index + 1 < lines.length &&
      /^\s*\|?[\s:|-]+\|?\s*$/.test(lines[index + 1])
    ) {
      const header = splitTableRow(line)
      const rows: string[][] = []
      index += 2
      while (index < lines.length && /^\s*\|.*\|\s*$/.test(lines[index])) {
        rows.push(splitTableRow(lines[index]))
        index += 1
      }
      html.push(renderTable(header, rows))
      continue
    }

    const heading = /^(#{1,6})\s+(.*)$/.exec(line)
    if (heading) {
      const level = heading[1].length
      html.push(`<h${level}>${renderInline(heading[2].trim())}</h${level}>`)
      index += 1
      continue
    }

    if (/^\s*>\s?/.test(line)) {
      const quote: string[] = []
      while (index < lines.length && /^\s*>\s?/.test(lines[index])) {
        quote.push(lines[index].replace(/^\s*>\s?/, ''))
        index += 1
      }
      html.push(`<blockquote>${renderInline(quote.join('\n')).replace(/\n/g, '<br/>')}</blockquote>`)
      continue
    }

    if (isListItem(line)) {
      const ordered = isOrderedItem(line)
      const items: string[] = []
      while (index < lines.length && isListItem(lines[index])) {
        items.push(`<li>${renderInline(stripMarker(lines[index]))}</li>`)
        index += 1
      }
      html.push(ordered ? `<ol>${items.join('')}</ol>` : `<ul>${items.join('')}</ul>`)
      continue
    }

    const paragraph: string[] = []
    while (
      index < lines.length &&
      lines[index].trim() !== '' &&
      !lines[index].startsWith('```') &&
      !/^(#{1,6})\s+/.test(lines[index]) &&
      !isListItem(lines[index]) &&
      !/^\s*>\s?/.test(lines[index])
    ) {
      paragraph.push(lines[index])
      index += 1
    }
    html.push(`<p>${renderInline(paragraph.join('\n')).replace(/\n/g, '<br/>')}</p>`)
  }

  return html.join('')
}
