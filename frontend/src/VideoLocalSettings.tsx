import { useEffect, useState, type FormEvent } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type Settings = { working_directory: string; ltx_model_path: string }

export default function VideoLocalSettings({ mount }: { mount: HTMLElement }) {
  const [values, setValues] = useState<Settings>({ working_directory: '', ltx_model_path: '' })
  const [status, setStatus] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    const update = (event: Event) => {
      const detail = (event as CustomEvent<Settings>).detail
      if (detail) setValues({ working_directory: detail.working_directory || '', ltx_model_path: detail.ltx_model_path || '' })
    }
    mount.addEventListener('tara:video-local-settings-state', update)
    return () => mount.removeEventListener('tara:video-local-settings-state', update)
  }, [mount])

  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setStatus('Saving local video settings…')
    try {
      const response = await fetch('/api/video/settings', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(values),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Settings were not saved.')
      setValues({ working_directory: result.video_working_directory || values.working_directory, ltx_model_path: result.ltx_model_path || '' })
      setStatus('Local video settings saved.')
      dispatchBridgeEvent(mount.ownerDocument, 'tara:video-settings-refresh-request')
    } catch (error) {
      setStatus(`Settings were not saved. ${error instanceof Error ? error.message : String(error)}`)
    } finally { setBusy(false) }
  }

  return <form className="video-form" id="videoSettingsForm" onSubmit={save}>
    <label className="wide">Working directory<input id="videoWorkingDirectory" placeholder="~/.tara/video-work" value={values.working_directory} onChange={event => setValues(current => ({ ...current, working_directory: event.target.value }))} /></label>
    <label className="wide">LTX‑2.3 model path override (optional)<input id="ltxModelPath" placeholder="~/.tara/models/ltx-2.3-mlx-q4" value={values.ltx_model_path} onChange={event => setValues(current => ({ ...current, ltx_model_path: event.target.value }))} /></label>
    <div className="wide"><button className="memory-close" type="submit" disabled={busy}>{busy ? 'Saving…' : 'Save local video settings'}</button></div>
    <div className="video-feedback" id="videoSettingsFeedback" role="status" aria-live="polite">{status}</div>
  </form>
}
