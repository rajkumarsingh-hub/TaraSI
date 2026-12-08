import { useEffect } from 'react'

export default function MicButtonContent({ button }: { button: HTMLButtonElement }) {
  useEffect(() => {
    const update = (event: Event) => {
      const detail = (event as CustomEvent<{ mode?: string; recording?: boolean }>).detail
      if (detail?.mode !== 'mic') return
      const recording = Boolean(detail.recording)
      button.dataset.reactRecording = String(recording)
      button.classList.toggle('recording', recording)
      button.title = recording ? 'Finish voice typing' : 'Start voice typing'
    }
    button.ownerDocument.addEventListener('tara:voice-recording-state', update)
    return () => button.ownerDocument.removeEventListener('tara:voice-recording-state', update)
  }, [button])
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <rect x="9" y="3" width="6" height="12" rx="3" />
    <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3m-4 0h8" />
  </svg>
}
