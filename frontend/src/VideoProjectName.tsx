import { useEffect, useState } from 'react'

export default function VideoProjectName({ mount }: { mount: HTMLElement }) {
  const [title, setTitle] = useState('')
  useEffect(() => {
    const update = (event: Event) => setTitle(String((event as CustomEvent<{ value?: string }>).detail?.value || ''))
    mount.addEventListener('tara:video-project-title-state', update)
    return () => mount.removeEventListener('tara:video-project-title-state', update)
  }, [mount])
  return <>Project name<input id="videoTitle" maxLength={120} placeholder="Untitled video project" value={title} onChange={event => setTitle(event.currentTarget.value)} /></>
}
