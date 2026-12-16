import { useEffect, useRef, useState } from 'react'
import AssistantRichText from './AssistantRichText'
import AssistantRichChart from './AssistantRichChart'
import AssistantRichMedia from './AssistantRichMedia'

type ReplyPart = { type: 'text'; text: string } | { type: 'node'; node: Node } | { type: 'chart'; spec: { title?: string; values?: unknown[]; labels?: unknown[] } } | { type: 'artifact'; token: string; kind: string; name: string } | { type: 'image'; url: string; name: string } | { type: 'downloaded'; kind: string; path: string }
type ReplyState = { text: string; parts: ReplyPart[] | null }

function parseReply(text: string, doc: Document): ReplyPart[] {
  const pieces = String(text || '').split(/(```(?:chart|graph)\s*[\s\S]*?```|TARA_DOWNLOADED:(?:image|audio|video|file):[^\s]+|!\[[^\]]*\]\([^\s)]+(?:\s+"[^"]*")?\))/gi)
  const parts: ReplyPart[] = []
  for (const piece of pieces) {
    if (!piece) continue
    const downloaded = piece.match(/^TARA_DOWNLOADED:(image|audio|video|file):([^\s]+)$/i)
    if (downloaded) {
      try { parts.push({ type: 'downloaded', kind: downloaded[1], path: decodeURIComponent(downloaded[2]) }) }
      catch { parts.push({ type: 'text', text: piece }) }
      continue
    }
    const chart = piece.match(/^```(?:chart|graph)\s*([\s\S]*?)```$/i)
    if (chart) {
      try {
        const spec = JSON.parse(chart[1])
        const values = (spec.values || []).map(Number).filter(Number.isFinite).slice(0, 20)
        if (values.length) { parts.push({ type: 'chart', spec: { ...spec, values } }); continue }
      } catch { /* Keep malformed chart markup as text. */ }
    }
    const image = piece.match(/^!\[([^\]]*)\]\(([^\s)]+)(?:\s+"([^"]*)")?\)$/)
    if (image) {
      const artifact = image[2].match(/^tara-artifact:([a-f0-9]{32})$/i)
      if (artifact) {
        const [kind, ...nameParts] = String(image[1] || 'file:Generated file').split(':')
        parts.push({ type: 'artifact', token: artifact[1], kind, name: nameParts.join(':') || 'Generated file' })
        continue
      }
      try {
        const url = new URL(image[2], doc.defaultView?.location.href)
        const safe = ['http:', 'https:', 'blob:'].includes(url.protocol) || url.protocol === 'data:' && /^data:image\/(png|jpeg|gif|webp|svg\+xml);/i.test(image[2])
        if (safe) { parts.push({ type: 'image', url: url.href, name: image[1] || image[3] || 'Image' }); continue }
      } catch { /* Unsafe or malformed media remains plain text. */ }
      parts.push({ type: 'text', text: piece })
      continue
    }
    parts.push({ type: 'text', text: piece })
  }
  return parts
}

export default function AssistantReply({ mount }: { mount: HTMLElement }) {
  const [reply, setReply] = useState<ReplyState>(() => {
    const initialText = mount.dataset.initialText || mount.textContent || ''
    return { text: '', parts: parseReply(initialText, mount.ownerDocument) }
  })
  useEffect(() => {
    const onStream = (event: Event) => setReply({ text: String((event as CustomEvent<{text?: string}>).detail?.text || ''), parts: null })
    const onFinal = (event: Event) => {
      const detail = (event as CustomEvent<{text?: string; parts?: ReplyPart[]}>).detail
      setReply({ text: '', parts: typeof detail?.text === 'string' ? parseReply(detail.text, mount.ownerDocument) : detail?.parts || [] })
    }
    mount.addEventListener('tara:assistant-reply-stream', onStream)
    mount.addEventListener('tara:assistant-reply-final', onFinal)
    return () => {
      mount.removeEventListener('tara:assistant-reply-stream', onStream)
      mount.removeEventListener('tara:assistant-reply-final', onFinal)
    }
  }, [mount])
  return reply.parts ? <div className="assistant-reply-body">{reply.parts.map((part, index) => part.type === 'text'
    ? <AssistantRichText key={`text-${index}`} text={part.text} />
    : part.type === 'chart' ? <AssistantRichChart key={`chart-${index}`} spec={part.spec} />
      : part.type === 'artifact' || part.type === 'image' || part.type === 'downloaded'
        ? <AssistantRichMedia key={`${part.type}-${index}`} doc={mount.ownerDocument} {...part} />
        : <ReplyDomNode key={`node-${index}`} node={part.node} />)}</div> : <>{reply.text}</>
}

function ReplyDomNode({ node }: { node: Node }) {
  const host = useRef<HTMLSpanElement>(null)
  useEffect(() => {
    host.current?.replaceChildren(node)
    return () => { host.current?.replaceChildren() }
  }, [node])
  return <span className="assistant-reply-dom-node" ref={host} />
}
