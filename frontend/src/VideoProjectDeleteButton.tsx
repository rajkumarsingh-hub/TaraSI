import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

export default function VideoProjectDeleteButton({ mount }: { mount: HTMLButtonElement }) {
  const projectStatus = mount.dataset.projectStatus || 'draft'
  const label = projectStatus === 'generated' ? 'Delete project' : 'Delete draft'
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    const prompt = mount.parentElement?.querySelector<HTMLElement>('.video-project-delete-confirm')
    const open = (event: MouseEvent) => {
      event.preventDefault()
      event.stopPropagation()
      if (mount.disabled) return
      if (prompt) dispatchBridgeEvent(prompt, 'tara:video-project-delete-open')
    }
    const opened = () => setBusy(true)
    const cancelled = () => setBusy(false)
    const completed = (event: Event) => {
      const ok = Boolean((event as CustomEvent<{ ok?: boolean }>).detail?.ok)
      setBusy(ok)
    }
    mount.addEventListener('click', open)
    prompt?.addEventListener('tara:video-project-delete-open', opened)
    prompt?.addEventListener('tara:video-project-delete-cancel', cancelled)
    prompt?.addEventListener('tara:video-project-delete-result', completed)
    return () => {
      mount.removeEventListener('click', open)
      prompt?.removeEventListener('tara:video-project-delete-open', opened)
      prompt?.removeEventListener('tara:video-project-delete-cancel', cancelled)
      prompt?.removeEventListener('tara:video-project-delete-result', completed)
    }
  }, [mount])
  useEffect(() => { mount.disabled = projectStatus === 'generating' || busy }, [mount, projectStatus, busy])
  return <span>{label}</span>
}
