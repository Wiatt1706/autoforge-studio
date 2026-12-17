import { memo, useState, type ReactNode } from 'react'
import { Check, Copy } from 'lucide-react'
import { marked, type MarkedToken, type Token } from 'marked'
import { t } from '../../locale'
import './assistant-text.css'

// Only render known React nodes. Model HTML stays inert and remote images never auto-load.
const entities: Record<string, string> = { amp: '&', lt: '<', gt: '>', quot: '"', '#39': "'" }
function text(raw: string) {
  return raw.replace(/&(amp|lt|gt|quot|#39);/g, (_, name: string) => entities[name])
}

function CodeBlock({ value, lang }: { value: string; lang?: string }) {
  const [status, setStatus] = useState<'copied' | 'manual'>()
  return <div className="rf-code">
    <div>
      <span>{lang?.split(/\s/)[0] || t('代码', 'Code')}</span>
      <button type="button" onClick={async () => {
        try { await navigator.clipboard.writeText(value); setStatus('copied') }
        catch { setStatus('manual') }
      }}>
        {status === 'copied' ? <Check/> : <Copy/>}
        {status === 'manual' ? t('请手动选择', 'Select manually') : status ? t('已复制', 'Copied') : t('复制', 'Copy')}
      </button>
    </div>
    <pre><code>{value}</code></pre>
  </div>
}

function safeLink(href: string) {
  try {
    const url = new URL(href)
    if (['https:', 'http:'].includes(url.protocol) && !url.username && !url.password) return url.href
  } catch { /* Relative paths never point into the workspace. */ }
}

function render(tokens: Token[], depth = 0): ReactNode {
  if (depth > 24) return tokens.map(token => token.raw).join('')
  const next = (children: Token[]) => render(children, depth + 1)
  return tokens.map((token, key) => {
    const node = token as MarkedToken
    switch (node.type) {
      case 'space': case 'def': return null
      case 'html': return node.raw
      case 'text': return 'tokens' in node && node.tokens ? next(node.tokens) : text(node.text)
      case 'escape': return text(node.text)
      case 'br': return <br key={key}/>
      case 'hr': return <hr key={key}/>
      case 'paragraph': return <p key={key}>{next(node.tokens)}</p>
      case 'heading': {
        const Heading = node.depth === 1 ? 'h2' : node.depth === 2 ? 'h3' : 'h4'
        return <Heading key={key}>{next(node.tokens)}</Heading>
      }
      case 'strong': return <strong key={key}>{next(node.tokens)}</strong>
      case 'em': return <em key={key}>{next(node.tokens)}</em>
      case 'del': return <del key={key}>{next(node.tokens)}</del>
      case 'codespan': return <code key={key}>{text(node.text)}</code>
      case 'code': return <CodeBlock key={key} value={node.text} lang={node.lang}/>
      case 'blockquote': return <blockquote key={key}>{next(node.tokens)}</blockquote>
      case 'image': return text(node.text)
      case 'link': {
        const href = safeLink(node.href)
        return href ? <a key={key} href={href} target="_blank" rel="noopener noreferrer">{next(node.tokens)}</a>
          : <span key={key}>{next(node.tokens)}</span>
      }
      case 'list': {
        const items = node.items.map((item, i) => <li key={i}>
          {item.task && <input type="checkbox" disabled checked={!!item.checked}/>}
          {next(item.tokens)}
        </li>)
        return node.ordered ? <ol key={key} start={Number(node.start)}>{items}</ol> : <ul key={key}>{items}</ul>
      }
      case 'table': return <div key={key} className="rf-table-scroll"><table>
        <thead><tr>{node.header.map((cell, j) => <th key={j} scope="col">{next(cell.tokens)}</th>)}</tr></thead>
        <tbody>{node.rows.map((row, i) => <tr key={i}>{row.map((cell, j) =>
          <td key={j} style={{textAlign: cell.align ?? undefined}}>{next(cell.tokens)}</td>)}</tr>)}</tbody>
      </table></div>
      default: return token.raw
    }
  })
}

export const AssistantText = memo(function AssistantText({ value }: { value: string }) {
  let body: ReactNode
  try { body = render(marked.lexer(value, { gfm: true, breaks: true })) }
  catch { body = <p>{value}</p> }
  return <div className="rf-markdown">{body}</div>
})
