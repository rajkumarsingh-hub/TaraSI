import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

export default function VideoProjectSelect({ mount }: { mount: HTMLButtonElement }) {
  const [selected, setSelected] = useState(mount.getAttribute('aria-pressed') === 'true')
  const mode = mount.dataset.projectMode === 'script' ? 'Script to video' : 'Video prompt'
  const label = `${mount.dataset.projectTitle || 'Untitled project'} · ${mode} · ${mount.dataset.resolution || '320p'} · ${mount.dataset.aspectRatio || '16:9'} · ${mount.dataset.duration || '15'}s${mount.dataset.projectStatus === 'generated' ? ' · Generated' : mount.dataset.projectStatus === 'generating' ? ' · Generating video' : ''}`
  useEffect(() => {
    const select = (event: MouseEvent) => {
      event.preventDefault()
      event.stopPropagation()
      dispatchBridgeEvent(mount, 'tara:video-project-select', { projectId: mount.dataset.projectId })
    }
    mount.addEventListener('click', select)
    return () => mount.removeEventListener('click', select)
  }, [mount])
  useEffect(() => {
    const doc = mount.ownerDocument
    const update = (event: Event) => setSelected((event as CustomEvent<{ projectId?: string }>).detail?.projectId === mount.dataset.projectId)
    doc.addEventListener('tara:video-project-selection-state', update)
    return () => doc.removeEventListener('tara:video-project-selection-state', update)
  }, [mount])
  useEffect(() => {
    mount.setAttribute('aria-pressed', String(selected))
    mount.closest('li')?.classList.toggle('is-selected', selected)
  }, [mount, selected])
  return <span>{label}</span>
}
