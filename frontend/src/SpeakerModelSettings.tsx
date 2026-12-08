import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type Props = { mount: HTMLFormElement; initialPath: string }

export default function SpeakerModelSettings({ mount, initialPath }: Props) {
  const [path, setPath] = useState(initialPath)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    const syncPath = (event: Event) => {
      const value = (event as CustomEvent<{ modelPath?: string }>).detail?.modelPath
      if (typeof value === 'string') setPath(value)
    }
    mount.addEventListener('tara:speaker-model-state', syncPath)
    const onSubmit = (event: Event) => {
      event.preventDefault()
      if (saving) return
      const nextPath = mount.querySelector<HTMLInputElement>('#speakerModelPath')?.value.trim() || ''
      setSaving(true)
      void (async () => {
        try {
          const response = await fetch('/api/voice/model', {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ model_path: nextPath }),
          })
          const result = await response.json()
          if (!response.ok) throw new Error(result.error || 'Could not save the local speaker model.')
          setPath(result.model_path || nextPath)
          dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: 'Local speaker model saved.' })
          dispatchBridgeEvent(mount.ownerDocument, 'tara:settings-refresh-request')
        } catch (error) {
          dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: error instanceof Error ? error.message : 'Could not save the local speaker model.' })
        } finally {
          setSaving(false)
        }
      })()
    }
    mount.addEventListener('submit', onSubmit)
    return () => {
      mount.removeEventListener('tara:speaker-model-state', syncPath)
      mount.removeEventListener('submit', onSubmit)
    }
  }, [mount, saving])

  return <>
    <input
      id="speakerModelPath"
      aria-label="Local speaker model path"
      placeholder="Local .onnx speaker model path"
      value={path}
      disabled={saving}
      onChange={(event) => setPath(event.currentTarget.value)}
    />
    <button type="submit" disabled={saving}>{saving ? 'Saving…' : 'Use local model'}</button>
  </>
}
