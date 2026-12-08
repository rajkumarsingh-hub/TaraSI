import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

export default function VideoPromptPreview({ mount }: { mount: HTMLElement }) {
  const [text, setText] = useState(mount.dataset.value || '')

  useEffect(() => {
    const sync = (event: Event) => {
      const value = (event as CustomEvent<{ value?: string }>).detail?.value
      if (typeof value === 'string') setText(value)
    }
    mount.addEventListener('tara:video-prompt-preview-value', sync)
    return () => mount.removeEventListener('tara:video-prompt-preview-value', sync)
  }, [mount])

  return <>
    <label htmlFor="videoPromptPreview">Story plan and generation prompt</label>
    <textarea
      id="videoPromptPreview"
      value={text}
      onChange={(event) => {
        const value = event.target.value
        setText(value)
        dispatchBridgeEvent(mount, 'tara:video-prompt-preview-change', { value })
      }}
    />
  </>
}
