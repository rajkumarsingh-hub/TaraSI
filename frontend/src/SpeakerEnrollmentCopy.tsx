import { useEffect, useState } from 'react'

type PromptState = { text: string; lang: string; dir: 'auto' | 'rtl' }

export function SpeakerEnrollmentPrompt({ mount }: { mount: HTMLElement }) {
  const [state, setState] = useState<PromptState>(() => ({
    text: mount.dataset.promptText || mount.textContent || '',
    lang: mount.dataset.promptLang || mount.lang || 'en',
    dir: mount.dataset.promptDir === 'rtl' ? 'rtl' : 'auto',
  }))
  useEffect(() => {
    const sync = (event: Event) => {
      const next = (event as CustomEvent<PromptState>).detail
      if (next && typeof next.text === 'string') setState(next)
    }
    mount.addEventListener('tara:enrollment-prompt-state', sync)
    return () => mount.removeEventListener('tara:enrollment-prompt-state', sync)
  }, [mount])
  return <span lang={state.lang} dir={state.dir}>{state.text}</span>
}

export function SpeakerEnrollmentHint({ mount }: { mount: HTMLElement }) {
  const [text, setText] = useState(() => mount.dataset.hintText || mount.textContent || '')
  useEffect(() => {
    const sync = (event: Event) => {
      const next = (event as CustomEvent<{ text?: string }>).detail?.text
      if (typeof next === 'string') setText(next)
    }
    mount.addEventListener('tara:enrollment-hint-state', sync)
    return () => mount.removeEventListener('tara:enrollment-hint-state', sync)
  }, [mount])
  return <>{text}</>
}
