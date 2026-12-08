import { useEffect, useState } from 'react'

type Mode = 'script' | 'prompt'
type Props = { mount: HTMLElement; initialMode: Mode }

export default function VideoModeSelector({ mount, initialMode }: Props) {
  const [mode, setMode] = useState<Mode>(initialMode)

  useEffect(() => {
    const update = (event: Event) => {
      const next = (event as CustomEvent<{ mode?: Mode }>).detail?.mode
      if (next === 'script' || next === 'prompt') setMode(next)
    }
    mount.addEventListener('tara:video-mode-state', update)
    setMode(mount.dataset.videoMode === 'prompt' ? 'prompt' : 'script')
    return () => mount.removeEventListener('tara:video-mode-state', update)
  }, [mount])

  const select = (next: Mode) => {
    setMode(next)
    const EventConstructor = mount.ownerDocument.defaultView?.CustomEvent || CustomEvent
    mount.dispatchEvent(new EventConstructor('tara:video-mode-request', { detail: { mode: next } }))
  }

  return <>
    <button className="video-mode" id="videoScriptMode" type="button" aria-pressed={mode === 'script'} onClick={() => select('script')}>
      <strong>Script to video</strong><span>Start from a script or rough idea.</span>
    </button>
    <button className="video-mode" id="videoPromptMode" type="button" aria-pressed={mode === 'prompt'} onClick={() => select('prompt')}>
      <strong>Story plan from a topic or brief</strong><span>Ask Tara to write a timed visual story with dialogue.</span>
    </button>
  </>
}
