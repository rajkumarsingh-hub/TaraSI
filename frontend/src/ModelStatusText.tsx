import { useEffect, useState } from 'react'

export default function ModelStatusText({ mount }: { mount: HTMLElement }) {
  const [text, setText] = useState(mount.dataset.statusText || mount.textContent || '')

  useEffect(() => {
    const sync = (event: Event) => {
      const next = (event as CustomEvent<{ text?: string }>).detail?.text
      if (typeof next === 'string') setText(next)
    }
    mount.addEventListener('tara:model-status-text', sync)
    return () => mount.removeEventListener('tara:model-status-text', sync)
  }, [mount])

  return <>{text}</>
}
