import { useEffect, useState } from 'react'

export default function VideoCreateButtonLabel({ mount }: { mount: HTMLElement }) {
  const [label, setLabel] = useState(mount.dataset.buttonLabel || mount.textContent || '')

  useEffect(() => {
    const update = (event: Event) => {
      const next = (event as CustomEvent<{ label?: string }>).detail?.label
      if (typeof next === 'string') setLabel(next)
    }
    mount.addEventListener('tara:video-create-button-label', update)
    setLabel(mount.dataset.buttonLabel || mount.textContent || '')
    return () => mount.removeEventListener('tara:video-create-button-label', update)
  }, [mount])

  return <>{label}</>
}
