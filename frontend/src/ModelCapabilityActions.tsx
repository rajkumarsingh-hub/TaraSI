import { useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type Props = { mount: HTMLElement }

export default function ModelCapabilityActions({ mount }: Props) {
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')

  const restoreDefaults = async () => {
    if (busy) return
    setBusy(true)
    setMessage('Restoring compatible model defaults…')
    try {
      const response = await fetch('/api/settings/model-capabilities', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ restore_defaults: true }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not restore model defaults.')
      setMessage('Installed-model defaults restored.')
      dispatchBridgeEvent(mount.ownerDocument, 'tara:settings-refresh-request')
    } catch (error) {
      setMessage(`Defaults were not restored. ${error instanceof Error ? error.message : String(error)}`)
    } finally {
      setBusy(false)
    }
  }

  return <div className="model-capability-actions">
    <button className="memory-close" id="restoreModelDefaults" type="button" disabled={busy} onClick={restoreDefaults}>
      {busy ? 'Restoring…' : 'Restore defaults'}
    </button>
    <span className="model-status-text" role="status" aria-live="polite">{message}</span>
  </div>
}
