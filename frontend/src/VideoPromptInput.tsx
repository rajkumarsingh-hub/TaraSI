import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

export default function VideoPromptInput({ mount }: { mount: HTMLElement }) {
  const [mode, setMode] = useState<'script' | 'prompt'>(() => mount.ownerDocument.getElementById('videoModeControl')?.dataset.videoMode === 'prompt' ? 'prompt' : 'script')
  useEffect(() => {
    const modeControl = mount.ownerDocument.getElementById('videoModeControl')
    if (!modeControl) return
    const update = (event: Event) => {
      const next = (event as CustomEvent<{ mode?: 'script' | 'prompt' }>).detail?.mode
      if (next === 'script' || next === 'prompt') setMode(next)
    }
    modeControl.addEventListener('tara:video-mode-state', update)
    return () => modeControl.removeEventListener('tara:video-mode-state', update)
  }, [mount])
  return <textarea id="videoPrompt" maxLength={20000} required placeholder={mode === 'script' ? 'Paste your complete script or video prompt…' : 'Describe the story topic or visual brief…'} onChange={(event) => {
    const doc = event.currentTarget.ownerDocument
    const updatedPromptTab = doc.getElementById('videoUpdatedPromptTab')
    if (updatedPromptTab?.hasAttribute('disabled')) return
    const preview = doc.getElementById('videoPromptPreviewMount')
    if (preview) dispatchBridgeEvent(preview, 'tara:video-prompt-preview-change', { value: event.currentTarget.value })
  }} />
}
