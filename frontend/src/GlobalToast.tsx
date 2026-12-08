import { useEffect, useState } from 'react'

export default function GlobalToast({ mount }: { mount: HTMLElement }) {
  const [message, setMessage] = useState(mount.dataset.message || '')
  const [visible, setVisible] = useState(mount.dataset.visible === 'true')

  useEffect(() => {
    const show = (event: Event) => {
      const text = (event as CustomEvent<{ message?: string }>).detail?.message
      if (typeof text !== 'string') return
      setMessage(text)
      setVisible(true)
      mount.dataset.message = text
    }
    mount.addEventListener('tara:toast-show', show)
    return () => mount.removeEventListener('tara:toast-show', show)
  }, [mount])

  useEffect(() => {
    mount.classList.toggle('hidden', !visible)
    mount.dataset.visible = String(visible)
    if (!visible) return
    const timer = window.setTimeout(() => setVisible(false), 4200)
    return () => window.clearTimeout(timer)
  }, [mount, visible, message])

  return <>{message}</>
}
