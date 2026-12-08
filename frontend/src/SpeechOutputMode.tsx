import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type Mode = 'always' | 'voice_only'
type Props = { mount: HTMLElement; initialMode: Mode }

export default function SpeechOutputMode({ mount, initialMode }: Props) {
  const [mode, setMode] = useState<Mode>(initialMode)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    const syncState = (event: Event) => {
      const detail = (event as CustomEvent<{ mode?: string; saving?: boolean }>).detail
      if (detail?.mode === 'always' || detail?.mode === 'voice_only') setMode(detail.mode)
      if (typeof detail?.saving === 'boolean') setSaving(detail.saving)
    }
    mount.addEventListener('tara:speech-output-state', syncState)
    return () => mount.removeEventListener('tara:speech-output-state', syncState)
  }, [mount])

  const requestMode = async (next: Mode) => {
    const previousMode = mode
    setMode(next)
    setSaving(true)
    try {
      const response = await fetch('/api/preferences', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ speech_output_mode: next }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not save the speech output setting.')
      const savedMode: Mode = result.speech_output_mode === 'voice_only' ? 'voice_only' : 'always'
      setMode(savedMode)
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', {
        message: savedMode === 'always' ? 'Tara will speak every reply.' : 'Tara will speak only in voice conversations.',
      })
    } catch (error) {
      setMode(previousMode)
      const message = error instanceof Error ? error.message : 'Could not save the speech output setting.'
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message })
    } finally {
      setSaving(false)
    }
  }

  return <>
    <h3>Voice replies</h3>
    <label>Speech output<select
      id="speechOutputModeSelect"
      aria-label="Speech output"
      value={mode}
      disabled={saving}
      onChange={(event) => requestMode(event.currentTarget.value as Mode)}
    >
      <option value="always">Speak every reply</option>
      <option value="voice_only">Speak only in voice conversations</option>
    </select></label>
    <p className="settings-note">Tara uses the selected macOS voice. Replies are spoken aloud by default.</p>
  </>
}
