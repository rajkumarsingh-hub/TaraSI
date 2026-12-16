import type { ReactNode } from 'react'

const safeTags: Record<string, 'strong' | 'em' | 'u' | 's' | 'sub' | 'sup' | 'mark' | 'span'> = {
  b: 'strong', strong: 'strong', i: 'em', em: 'em', u: 'u', s: 's', del: 's', sub: 'sub', sup: 'sup', mark: 'mark', span: 'span',
}

export default function AssistantRichText({ text }: { text: string }) {
  return <>{formatText(normalizeAssistantFormatting(String(text || '')), 0)}</>
}

function normalizeAssistantFormatting(source: string): string {
  // Some model responses escape Markdown delimiters even when they intend
  // them as formatting (for example, `\\*\\*bold\\*\\*`). Unescape those
  // delimiters before parsing so they render as markup instead of literal
  // asterisks and underscores.
  let text = source.replace(/\\(?=(?:\*\*|__|~~|\*|_))/g, '')

  // Separate compact headings and bullet lists into readable lines.
  text = text.replace(/([^\n])\s+(?=\*\*[^*\n]{1,80}:\*\*)/g, '$1\n')
  const bullets = [...text.matchAll(/(?:^|\s)[-+*]\s+\S/g)]
  if (bullets.length > 1) text = text.replace(/(\S)\s+(?=[-+*]\s+\S)/g, '$1\n')

  // Keep compact numbered lists readable when the model puts every item on
  // one line. Only split when the text clearly contains a sequential list.
  const markers = [...text.matchAll(/(?:^|\s)(\d+)[.)]\s+\S/g)].map(match => Number(match[1]))
  if (markers.length > 1 && markers[0] === 1 && markers.every((value, index) => value === index + 1)) {
    let expected = 2
    text = text.replace(/(\S)\s+(?=(\d+)[.)]\s+\S)/g, (match, previous: string, number: string) => {
      if (Number(number) !== expected) return match
      expected += 1
      return `${previous}\n`
    })
  }
  return text
}

function formatText(source: string, depth: number): ReactNode[] {
  if (depth > 12) return [source]
  let text = source
  const result: ReactNode[] = []
  let key = 0
  const pushText = (value: string) => { if (value) result.push(value) }
  const pushElement = (element: ReactNode) => result.push(<span key={`rich-${depth}-${key++}`}>{element}</span>)
  const plain = (length: number) => {
    if (length <= 0) return
    pushText(text.slice(0, length).replace(/\\([\\`*_{}\[\]()#+.!<>~-])/g, '$1'))
    text = text.slice(length)
  }

  while (text) {
    const escaped = text.match(/^\\([\\`*_{}\[\]()#+.!<>~-])/)
    if (escaped) { pushText(escaped[1]); text = text.slice(escaped[0].length); continue }

    const htmlOpen = text.match(/^<(b|strong|i|em|u|s|del|sub|sup|mark|span)(?:\s+style\s*=\s*["']color\s*:\s*(#[0-9a-fA-F]{3,8})["'])?\s*>/i)
    if (htmlOpen) {
      const tag = htmlOpen[1].toLowerCase()
      const closePattern = new RegExp(`<\\/?${tag}\\b[^>]*>`, 'ig')
      closePattern.lastIndex = htmlOpen[0].length
      let match: RegExpExecArray | null
      let nesting = 1
      let closeStart = -1
      let closeEnd = -1
      while ((match = closePattern.exec(text))) {
        if (match[0].startsWith('</')) nesting--
        else nesting++
        if (nesting === 0) { closeStart = match.index; closeEnd = closePattern.lastIndex; break }
      }
      if (closeStart >= 0) {
        const element = safeTags[tag]
        const children = formatText(text.slice(htmlOpen[0].length, closeStart), depth + 1)
        pushElement(tag === 'span' && htmlOpen[2] ? <span style={{ color: htmlOpen[2] }}>{children}</span> : createSafeElement(element, children))
        text = text.slice(closeEnd)
        continue
      }
    }

    const colorOpen = text.match(/^\{color\s*:\s*(#[0-9a-fA-F]{3,8})\}/i)
    if (colorOpen) {
      const close = text.indexOf('{/color}', colorOpen[0].length)
      if (close >= 0) {
        pushElement(<span style={{ color: colorOpen[1] }}>{formatText(text.slice(colorOpen[0].length, close), depth + 1)}</span>)
        text = text.slice(close + 8)
        continue
      }
    }

    const link = text.match(/^\[([^\]]+)\]\((https?:\/\/[^\s)]+)(?:\s+"[^"]*")?\)/i)
    if (link) {
      pushElement(<a href={link[2]} target="_blank" rel="noopener noreferrer" className="rich-media-link">{link[1]}</a>)
      text = text.slice(link[0].length)
      continue
    }
    const bare = text.match(/^https?:\/\/[^\s<]+/i)
    if (bare) {
      pushElement(<a href={bare[0]} target="_blank" rel="noopener noreferrer" className="rich-media-link">{bare[0]}</a>)
      text = text.slice(bare[0].length)
      continue
    }

    const marker = text.match(/^(\*\*|__|~~|`|\*|_)(?=\S)([\s\S]*?)(?<!\\)\1(?!\w)/)
    if (marker?.[2]) {
      const children = formatText(marker[2], depth + 1)
      const element = marker[1] === '**' || marker[1] === '__' ? <strong>{children}</strong>
        : marker[1] === '~~' ? <del>{children}</del> : marker[1] === '`' ? <code>{children}</code> : <em>{children}</em>
      pushElement(element)
      text = text.slice(marker[0].length)
      continue
    }

    const next = text.search(/<(?:b|strong|i|em|u|s|del|sub|sup|mark|span)\b|\{color\s*:|\[[^\]]+\]\(https?:\/\/|https?:\/\/|(?:\*\*|__|~~|`|\*|_)(?=\S)/i)
    plain(next < 0 ? text.length : Math.max(next, 1))
  }
  return result
}

function createSafeElement(tag: string, children: ReactNode[]) {
  switch (tag) {
    case 'strong': return <strong>{children}</strong>
    case 'em': return <em>{children}</em>
    case 'u': return <u>{children}</u>
    case 's': return <s>{children}</s>
    case 'sub': return <sub>{children}</sub>
    case 'sup': return <sup>{children}</sup>
    case 'mark': return <mark>{children}</mark>
    default: return <span>{children}</span>
  }
}
