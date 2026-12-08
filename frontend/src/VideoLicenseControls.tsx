import { useEffect, useState, type FormEvent } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

export default function VideoLicenseControls({ mount }: { mount: HTMLElement }) {
  const [accepted, setAccepted] = useState(false)
  const [saved, setSaved] = useState(false)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState('')

  useEffect(() => {
    const update = (event: Event) => {
      const acknowledged = Boolean((event as CustomEvent<{ ltx_terms_acknowledged?: boolean }>).detail?.ltx_terms_acknowledged)
      setSaved(acknowledged)
      if (acknowledged) setStatus('Model terms acknowledged on this Mac.')
    }
    mount.addEventListener('tara:video-local-settings-state', update)
    return () => mount.removeEventListener('tara:video-local-settings-state', update)
  }, [mount])

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (saved || busy) return
    if (!accepted) {
      setStatus('Review the LTX‑2 and Gemma terms for LTX‑2.3, then check the agreement box to continue.')
      return
    }
    setBusy(true)
    setStatus('Saving your model terms acknowledgement…')
    try {
      const response = await fetch('/api/video/license', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ltx: true, gemma: true }) })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Acknowledgement was not saved.')
      setSaved(true)
      setStatus('Acknowledgement saved. LTX‑2.3 generation is enabled for validation clips up to 30 seconds.')
      dispatchBridgeEvent(mount.ownerDocument, 'tara:video-settings-refresh-request')
    } catch (error) {
      setStatus(`Acknowledgement was not saved. ${error instanceof Error ? error.message : String(error)}`)
    } finally { setBusy(false) }
  }

  return <form id="videoLicenseForm" onSubmit={submit}>
    <label><input id="videoLicenseAcceptance" type="checkbox" required checked={accepted} disabled={saved || busy} onChange={event => setAccepted(event.target.checked)} /> I have reviewed and agree to the LTX‑2 and Gemma terms for LTX‑2.3.</label>
    <button className="memory-close" type="submit" id="videoLicenseButton" disabled={saved || busy}>{saved ? 'Terms acknowledged' : busy ? 'Saving…' : 'Enable LTX‑2.3 video generation'}</button>
    <div className="video-feedback" id="videoLicenseFeedback" role="status" aria-live="polite">{status}</div>
  </form>
}
