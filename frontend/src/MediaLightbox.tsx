import { useEffect, useRef, useState } from 'react'

type LightboxRequest = { content?: Node }

export default function MediaLightbox({ mount }: { mount: HTMLElement }) {
  const [content, setContent] = useState<Node | null>(null)
  const contentHost = useRef<HTMLDivElement>(null)
  const dialog = useRef<HTMLDivElement>(null)
  const previousFocus = useRef<HTMLElement | null>(null)

  useEffect(() => {
    const doc = mount.ownerDocument
    const onOpen = (event: Event) => {
      const detail = (event as CustomEvent<LightboxRequest>).detail
      previousFocus.current = doc.activeElement instanceof HTMLElement ? doc.activeElement : null
      setContent(detail?.content ?? null)
    }
    const onClose = () => setContent(null)
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { setContent(null); return }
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
  return <div ref={dialog} className="media-lightbox" id="mediaLightbox" aria-label="Enlarged media" role="dialog" aria-modal="true" tabIndex={-1} onClick={(event) => { if (event.target === event.currentTarget) setContent(null) }}>
    <div ref={contentHost} />
  </div>
}
