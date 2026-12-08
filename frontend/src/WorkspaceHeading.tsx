import { useEffect, useRef, useState } from 'react'

type Props = { title: string; subtitle: string }

export default function WorkspaceHeading({ title: initialTitle, subtitle: initialSubtitle }: Props) {
  const [title, setTitle] = useState(initialTitle)
  const [subtitle, setSubtitle] = useState(initialSubtitle)
  const titleRef = useRef<HTMLDivElement>(null)
  const subtitleRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const titleElement = titleRef.current
    const subtitleElement = subtitleRef.current
    if (!titleElement || !subtitleElement) return
    const onTitle = (event: Event) => {
      const text = (event as CustomEvent<{ text?: string }>).detail?.text
      if (typeof text === 'string') setTitle(text)
    }
    const onSubtitle = (event: Event) => {
      const text = (event as CustomEvent<{ text?: string }>).detail?.text
      if (typeof text === 'string') setSubtitle(text)
    }
    titleElement.addEventListener('tara:workspace-title', onTitle)
    subtitleElement.addEventListener('tara:workspace-subtitle', onSubtitle)
    return () => {
      titleElement.removeEventListener('tara:workspace-title', onTitle)
      subtitleElement.removeEventListener('tara:workspace-subtitle', onSubtitle)
    }
  }, [])

  return <>
    <div ref={titleRef} className="top-title" id="workspaceTitle" data-react-workspace-title="true">{title}</div>
    <div ref={subtitleRef} className="top-sub" id="workspaceSubtitle" data-react-workspace-subtitle="true">{subtitle}</div>
  </>
}
