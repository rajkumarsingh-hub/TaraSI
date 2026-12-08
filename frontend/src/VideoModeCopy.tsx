import { useEffect, useState } from 'react'

type Mode = 'script' | 'prompt'
type Props = { modeControl: HTMLElement; kind: 'label' | 'hint' }

const labels: Record<Mode, string> = {
  script: 'Script or complete video prompt',
  prompt: 'Topic or short brief',
}

const hints: Record<Mode, string> = {
  script: 'Script to video saves your supplied prompt as written. Tara will not rewrite it. LTX‑2.3 renders silent video; LTX‑2.5 can generate synchronized audio with the video when selected.',
  prompt: 'Story plan from a topic or brief asks Tara to write a timed storyboard, dialogue, and generation prompt for you to review. LTX‑2.3 renders silent video; LTX‑2.5 can generate synchronized audio with the video when selected.',
}

export default function VideoModeCopy({ modeControl, kind }: Props) {
  const [mode, setMode] = useState<Mode>(modeControl.dataset.videoMode === 'prompt' ? 'prompt' : 'script')

  useEffect(() => {
    const update = (event: Event) => {
      const next = (event as CustomEvent<{ mode?: Mode }>).detail?.mode
      if (next === 'script' || next === 'prompt') setMode(next)
    }
    modeControl.addEventListener('tara:video-mode-state', update)
    setMode(modeControl.dataset.videoMode === 'prompt' ? 'prompt' : 'script')
    return () => modeControl.removeEventListener('tara:video-mode-state', update)
  }, [modeControl])

  return <>{kind === 'label' ? labels[mode] : hints[mode]}</>
}
