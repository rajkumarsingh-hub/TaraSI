import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type Props = { mount: HTMLFormElement; initialPath: string }

export default function SpeakerModelSettings({ mount, initialPath }: Props) {
  const [path, setPath] = useState(initialPath)
  const [saving, setSaving] = useState(false)
  const [editing, setEditing] = useState(!initialPath)
  const [savedPath, setSavedPath] = useState(initialPath)

  useEffect(() => {
    const syncPath = (event: Event) => {
      const value = (event as CustomEvent<{ modelPath?: string }>).detail
      if (typeof value?.modelPath === 'string') { setPath(value.modelPath); setSavedPath(value.modelPath); setEditing(!value.modelPath) }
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
          setSavedPath(result.model_path || nextPath)
          setEditing(false)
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
    <label className="speaker-model-field" htmlFor="speakerModelPath">Speaker verification model (.onnx)
      <input
        id="speakerModelPath"
        aria-label="Speaker verification model (.onnx)"
        placeholder="Choose a local speaker verification .onnx model"
        value={path}
        disabled={saving || (!editing && Boolean(path))}
        onChange={(event) => setPath(event.currentTarget.value)}
      />
    </label>
    {path && !editing
      ? <button type="button" className="icon-action-button speaker-model-control" title="Edit speaker verification model" aria-label="Edit speaker verification model" disabled={saving} onClick={() => setEditing(true)}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L8 18l-4 1 1-4Z"/></svg></button>
      : <>
          <button type="submit" className={`speaker-model-control${path ? ' speaker-model-save' : ''}`} title={path ? (saving ? 'Saving changes' : 'Save changes') : undefined} aria-label={path ? (saving ? 'Saving changes' : 'Save changes') : undefined} disabled={saving}>{path ? <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2Z"/><path d="M17 21v-8H7v8M7 3v5h8"/></svg> : 'Use local model'}</button>
          {path && <button type="button" className="speaker-model-control" disabled={saving} onClick={() => { setPath(savedPath); setEditing(false) }}>Cancel</button>}
        </>}
  </>
}
