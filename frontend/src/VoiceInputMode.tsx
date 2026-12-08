import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'
import { requestAdminPassword } from './adminRequests'

type Mode = 'profiles' | 'open'
type State = { mode: Mode; disabled: boolean; hint: string; saving?: boolean }
type Props = { mount: HTMLElement; initialState: State }
function notify(mount: HTMLElement, message: string) {
  dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message })
}

export default function VoiceInputMode({ mount, initialState }: Props) {
  const [state, setState] = useState(initialState)

  useEffect(() => {
    const syncState = (event: Event) => {
      const detail = (event as CustomEvent<State>).detail
      if (detail && (detail.mode === 'profiles' || detail.mode === 'open')) setState(detail)
    }
    mount.addEventListener('tara:voice-mode-state', syncState)
    return () => mount.removeEventListener('tara:voice-mode-state', syncState)
  }, [mount])

  const requestMode = async (requested: Mode) => {
    const previous = state
    setState((current) => ({ ...current, disabled: true, saving: true }))
    try {
      const password = await requestAdminPassword(mount.ownerDocument, 'Change voice input mode')
      if (password === null) {
        setState(previous)
        return
      }
      const response = await fetch('/api/settings/voice-mode', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode: requested, password }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not change voice input mode.')
      const settingsResponse = await fetch('/api/settings', { cache: 'no-store' })
      const settings = await settingsResponse.json()
      if (!settingsResponse.ok) throw new Error(settings.error || 'Could not reload voice settings.')
      const mode: Mode = result.voice_input_mode === 'open' ? 'open' : 'profiles'
      const disabled = !Boolean(settings.admin?.configured)
      setState({
        mode,
        disabled,
        saving: false,
        hint: mode === 'open'
          ? 'Open mode: microphone input is transcribed locally without matching an enrolled speaker profile.'
          : 'Profile mode: voice input is accepted only after it matches an enrolled speaker profile.',
      })
      notify(mount, mode === 'open'
        ? 'Voice input is now open without profile matching.'
        : 'Voice input now requires an enrolled profile match.')
    } catch (error) {
      setState(previous)
      notify(mount, error instanceof Error ? error.message : 'Could not change voice input mode.')
    }
  }

  return <>
    <h3>Voice input mode</h3>
    <label>Speaker matching<select
      id="voiceInputModeSelect"
      aria-label="Voice input mode"
      value={state.mode}
      disabled={state.disabled}
      onChange={(event) => requestMode(event.currentTarget.value as Mode)}
    >
      <option value="profiles">Require an enrolled voice profile</option>
      <option value="open">Continue without voice profiles</option>
    </select></label>
    <p className="settings-note" id="voiceInputModeHint">{state.hint}</p>
  </>
}
