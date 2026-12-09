import { useEffect, useRef, useState } from 'react'
import { releaseMediaObjectUrl, retainMediaObjectUrl } from './useMediaObjectUrl'

type LightboxRequest = { content?: Node }

export default function MediaLightbox({ mount }: { mount: HTMLElement }) {
  const [content, setContent] = useState<Node | null>(null)
  const contentHost = useRef<HTMLDivElement>(null)
  const dialog = useRef<HTMLDivElement>(null)
  const previousFocus = useRef<HTMLElement | null>(null)
  const retainedUrls = useRef<string[]>([])

  useEffect(() => {
    const doc = mount.ownerDocument
    const releaseContent = () => {
      for (const url of retainedUrls.current) releaseMediaObjectUrl(url)
      retainedUrls.current = []
    }
    const onOpen = (event: Event) => {
      const detail = (event as CustomEvent<LightboxRequest>).detail
      releaseContent()
      previousFocus.current = doc.activeElement instanceof HTMLElement ? doc.activeElement : null
      const content = detail?.content
      if (content instanceof doc.defaultView!.Element) {
        const nodes = [content, ...Array.from(content.querySelectorAll('[src^="blob:"]'))]
        retainedUrls.current = Array.from(new Set(nodes.flatMap(node => {
          const url = (node as Element).getAttribute('src')
          if (!url?.startsWith('blob:')) return []
          retainMediaObjectUrl(url)
          return [url]
        })))
      }
      setContent(detail?.content ?? null)
    }
    const onClose = () => { releaseContent(); setContent(null) }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { releaseContent(); setContent(null); return }
      if (event.key !== 'Tab' || !dialog.current) return
      const focusable = Array.from(dialog.current.querySelectorAll<HTMLElement>('button:not([disabled]),a[href],input:not([disabled]),video[controls],audio[controls],[tabindex]:not([tabindex="-1"])'))
      if (!focusable.length) { event.preventDefault(); dialog.current.focus(); return }
      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      if (event.shiftKey && doc.activeElement === first) { event.preventDefault(); last.focus() }
      else if (!event.shiftKey && doc.activeElement === last) { event.preventDefault(); first.focus() }
    }
    doc.addEventListener('tara:media-lightbox-open', onOpen)
    doc.addEventListener('tara:media-lightbox-close', onClose)
    doc.addEventListener('keydown', onKeyDown)
    return () => {
      releaseContent()
      doc.removeEventListener('tara:media-lightbox-open', onOpen)
      doc.removeEventListener('tara:media-lightbox-close', onClose)
      doc.removeEventListener('keydown', onKeyDown)
    }
  }, [mount])

  useEffect(() => {
    if (content && contentHost.current) {
      contentHost.current.replaceChildren(content)
      const first = contentHost.current.querySelector<HTMLElement>('button:not([disabled]),a[href],input:not([disabled]),video[controls],audio[controls],[tabindex]:not([tabindex="-1"])')
      ;(first ?? dialog.current)?.focus()
    }
    return () => { contentHost.current?.replaceChildren() }
  }, [content])

  useEffect(() => {
    if (content || !previousFocus.current) return
    previousFocus.current.focus()
    previousFocus.current = null
  }, [content])

  if (!content) return null
  return <div ref={dialog} className="media-lightbox" id="mediaLightbox" aria-label="Enlarged media" role="dialog" aria-modal="true" tabIndex={-1} onClick={(event) => { if (event.target === event.currentTarget) { for (const url of retainedUrls.current) releaseMediaObjectUrl(url); retainedUrls.current = []; setContent(null) } }}>
    <div ref={contentHost} />
  </div>
}
