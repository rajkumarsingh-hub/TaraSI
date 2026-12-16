import { useEffect, useState } from 'react'

export default function SpeakerProfileStatus({ mount }: { mount: HTMLElement }) {
  const [status, setStatus] = useState(mount.dataset.status || 'Loading local speaker verification status…')

  useEffect(() => {
    const sync = (event: Event) => {
      const text = (event as CustomEvent<{ text?: string }>).detail?.text
      if (typeof text === 'string') setStatus(text)
    }
    mount.addEventListener('tara:speaker-profile-status', sync)
    return () => mount.removeEventListener('tara:speaker-profile-status', sync)
  }, [mount])

  return <p className="settings-note speaker-profile-status" aria-live="polite">{status}</p>
}
