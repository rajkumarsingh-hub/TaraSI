import { useEffect, useRef } from 'react'

type Props = { mount: HTMLElement }

export default function ComposerInput({ mount }: Props) {
  const inputRef = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    const input = inputRef.current
    if (!input) return
    const EventConstructor = mount.ownerDocument.defaultView?.CustomEvent || CustomEvent
    mount.dispatchEvent(new EventConstructor('tara:composer-input-ready', { detail: { input } }))
    const setTranscript = (event: Event) => {
      const text = (event as CustomEvent<{ text?: string }>).detail?.text
      if (typeof text !== 'string') return
      input.value = text
      input.focus()
      input.dispatchEvent(new (mount.ownerDocument.defaultView?.Event || Event)('input', { bubbles: true }))
    }
    mount.addEventListener('tara:composer-transcript', setTranscript)
    return () => mount.removeEventListener('tara:composer-transcript', setTranscript)
  }, [mount])

  return <textarea
    ref={inputRef}
    id="messageInput"
    rows={1}
    placeholder="Message Tara…"
    aria-label="Message Tara"
    onKeyDown={(event) => {
      if (event.key === 'Enter' && !event.shiftKey) {
        event.preventDefault();
        (mount.ownerDocument.getElementById('composer') as HTMLFormElement | null)?.requestSubmit()
      }
    }}
    onInput={(event) => {
      const input = event.currentTarget
      input.style.height = 'auto'
      input.style.height = `${Math.min(input.scrollHeight, 150)}px`
    }}
  />
}
