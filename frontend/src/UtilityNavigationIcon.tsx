import { useEffect } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type Props = { mount: HTMLElement }

export default function UtilityNavigationIcon({ mount }: Props) {
  const id = mount.id
  useEffect(() => {
    if (id === 'navHome') {
      const newChat = () => dispatchBridgeEvent(mount.ownerDocument, 'tara:new-chat-request')
      mount.addEventListener('click', newChat)
      return () => mount.removeEventListener('click', newChat)
    }
    if (id === 'navImage') {
      const openImage = () => dispatchBridgeEvent(mount.ownerDocument, 'tara:open-image-studio', { view: 'new' })
      mount.addEventListener('click', openImage)
      return () => mount.removeEventListener('click', openImage)
    }
    if (id === 'navVideo') {
      const openVideo = () => dispatchBridgeEvent(mount.ownerDocument, 'tara:open-video-studio', { view: 'new-video', newProject: true })
      mount.addEventListener('click', openVideo)
      return () => mount.removeEventListener('click', openVideo)
    }
    if (id === 'memoryButton') {
      const openMemory = () => dispatchBridgeEvent(mount.ownerDocument, 'tara:memory-open-request')
      mount.addEventListener('click', openMemory)
      return () => mount.removeEventListener('click', openMemory)
    }
    if (id !== 'studioSidebarBin') return
    const openBin = () => dispatchBridgeEvent(mount.ownerDocument, 'tara:open-video-studio', { view: 'library', section: 'bin' })
    mount.addEventListener('click', openBin)
    return () => mount.removeEventListener('click', openBin)
  }, [id, mount])
  if (id === 'navImage') return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="8.5" cy="9" r="1.5"/><path d="m4 17 5-5 4 4 3-3 4 4"/></svg>
  if (id === 'navHome') return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="m3 10 9-7 9 7" /><path d="M5 9v11h14V9M9 20v-6h6v6" />
  </svg>
  if (id === 'navVideo') return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <rect x="3" y="5" width="13" height="14" rx="2" /><path d="m16 10 5-3v10l-5-3z" /><path d="M6 8h7" />
  </svg>
  if (id === 'studioSidebarBin') return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M4 7h16M9 7V4h6v3m3 0-1 13H7L6 7m3 4v5m4-5v5" />
  </svg>
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M3 5.5c3.4-.8 6.4-.2 9 1.7 2.6-1.9 5.6-2.5 9-1.7v13c-3.4-.8-6.4-.2-9 1.7-2.6-1.9-5.6-2.5-9-1.7z" />
    <path d="M12 7.2v13" /><path d="m17.2 2 .7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z" />
  </svg>
}
