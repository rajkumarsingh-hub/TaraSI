import { useEffect, useState } from 'react'

type RecordingState = {
  label: string
  disabled: boolean
  blocked: boolean
  ariaDisabled: boolean
  title: string
  hidden: boolean
  starting: boolean
  recording: boolean
}

const defaultState: RecordingState = {
  label: 'Start Recording', disabled: false, blocked: false,
  ariaDisabled: false, title: '', hidden: false, starting: false, recording: false,
}

export default function SpeakerRecordingLabel({ mount }: { mount: HTMLElement }) {
  const [state, setState] = useState<RecordingState>(() => {
    try { return { ...defaultState, ...JSON.parse(mount.dataset.uiState || '{}') } }
    catch { return defaultState }
  })
  useEffect(() => {
    const sync = (event: Event) => {
      const next = (event as CustomEvent<RecordingState>).detail
      if (next) setState(next)
    }
    mount.addEventListener('tara:speaker-recording-state', sync)
    return () => {
      mount.removeEventListener('tara:speaker-recording-state', sync)
    }
  }, [mount])

  useEffect(() => {
    const button = mount.closest('button')
    if (!button || button.tagName !== 'BUTTON') return
    const recordingButton = button as HTMLButtonElement
    recordingButton.disabled = state.disabled
    recordingButton.classList.toggle('blocked', state.blocked)
    recordingButton.classList.toggle('hidden', state.hidden)
    recordingButton.classList.toggle('starting', state.starting)
    recordingButton.classList.toggle('recording', state.recording)
    recordingButton.setAttribute('aria-disabled', String(state.ariaDisabled))
    recordingButton.title = state.title
  }, [state, mount])

  return <>{state.label}</>
}
