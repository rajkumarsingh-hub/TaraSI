import { useEffect, useState, type CSSProperties } from 'react'

export type ConversationBookmark = {
  target: string
  bookmarkId: string
  title?: string
  createdAt?: number
  snippet?: string
  current: boolean
  saved: boolean
  visible: boolean
}

type Props = { mount: HTMLElement; navigator: HTMLElement; initialItems: ConversationBookmark[] }

function ConversationBookmarks({ mount, navigator, initialItems }: Props) {
  const [items, setItems] = useState(initialItems)
  const [hovered, setHovered] = useState<number | null>(null)

  useEffect(() => {
    const update = (event: Event) => {
      const next = (event as CustomEvent<ConversationBookmark[]>).detail
      if (Array.isArray(next)) setItems(next)
    }
    mount.addEventListener('tara:conversation-bookmarks-state', update)
    return () => mount.removeEventListener('tara:conversation-bookmarks-state', update)
  }, [mount])

  useEffect(() => {
    navigator.classList.toggle('hidden', items.length === 0)
  }, [items.length, navigator])

  const activate = (item: ConversationBookmark) => {
    const EventConstructor = mount.ownerDocument.defaultView?.CustomEvent || CustomEvent
    mount.dispatchEvent(new EventConstructor('tara:conversation-bookmark-activate', {
      bubbles: true,
      detail: { target: item.target, bookmarkId: item.bookmarkId },
    }))
  }

  return <>
    {items.map((item, index) => {
      const timestamp = Number(item.createdAt || 0)
      const title = item.title || `Jump to ${timestamp ? new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(timestamp * 1000)) : 'message'} · ${(item.snippet || 'Message pair').slice(0, 100)}`
      const distance = hovered === null ? Infinity : Math.abs(index - hovered)
      const width = distance === Infinity ? 8 : distance === 0 ? 19 : Math.max(8, Math.round(19 - distance * 3.7))
      return <button
        key={item.target}
        type="button"
        className={`conversation-bookmark${item.visible ? ' is-visible' : ''}`}
        title={title}
        aria-label={title}
        aria-current={item.current ? 'true' : undefined}
        aria-pressed={item.saved}
        style={{ '--hover-width': `${width}px` } as CSSProperties}
        onPointerEnter={() => setHovered(index)}
        onPointerLeave={() => setHovered(null)}
        onFocus={() => setHovered(index)}
        onBlur={() => setHovered(null)}
        onClick={() => activate(item)}
      ><span className="conversation-bookmark-line" /></button>
    })}
  </>
}

export default ConversationBookmarks
