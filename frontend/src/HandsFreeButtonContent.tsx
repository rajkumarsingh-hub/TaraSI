import { useEffect } from 'react'

export default function HandsFreeButtonContent({ button }: { button: HTMLButtonElement }) {
  useEffect(() => {
    const update = (event: Event) => {
      const detail = (event as CustomEvent<{ mode?: string; active?: boolean; recording?: boolean; starting?: boolean }>).detail
      if (detail?.mode !== 'handsfree') return
      const active = Boolean(detail.active)
      button.classList.toggle('active', active)
      button.classList.toggle('recording', Boolean(detail.recording))
      button.setAttribute('aria-pressed', String(active))
      button.title = active ? 'Stop hands-free conversation' : 'Start hands-free conversation'
      button.setAttribute('aria-label', button.title)
    }
    button.ownerDocument.addEventListener('tara:voice-recording-state', update)
    return () => button.ownerDocument.removeEventListener('tara:voice-recording-state', update)
  }, [button])
  return <>
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="9" y="3" width="6" height="12" rx="3" />
      <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M3 9v6m18-6v6M12 18v3m-4 0h8" />
    </svg>
    <span>Hands-free</span>
  </>
}
