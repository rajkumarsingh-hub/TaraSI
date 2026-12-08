import { useEffect, useRef, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

export default function VideoStoryPlanActions({ mount }: { mount: HTMLElement }) {
  const saveLabel = useRef<HTMLSpanElement>(null)
  const [label, setLabel] = useState(saveLabel.current?.dataset.buttonLabel || 'Save video draft')
  const previousLabel = useRef(label)
  const [regenerating, setRegenerating] = useState(false)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    const node = saveLabel.current
    if (!node) return
    const update = (event: Event) => {
      const next = (event as CustomEvent<{ label?: string }>).detail?.label
      if (typeof next === 'string') setLabel(next)
    }
    node.addEventListener('tara:video-create-button-label', update)
    setLabel(node.dataset.buttonLabel || node.textContent || 'Save video draft')
    return () => node.removeEventListener('tara:video-create-button-label', update)
  }, [])

  const saveDraft = async () => {
    if (saving) return
    setSaving(true)
    previousLabel.current = label
    setLabel('Saving…')
    try {
      const prepared = await new Promise<{ payload: Record<string, unknown>; projectId?: string; wasUpdate?: boolean; conversationId?: string }>((resolve, reject) => {
        dispatchBridgeEvent(mount, 'tara:video-draft-prepare', { resolve, reject })
      })
      const response = await fetch(prepared.wasUpdate ? '/api/video/projects/update' : '/api/video/projects', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(prepared.wasUpdate ? { ...prepared.payload, project_id: prepared.projectId } : prepared.payload),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Draft was not saved.')
      dispatchBridgeEvent(mount, 'tara:video-draft-saved', { result, wasUpdate: prepared.wasUpdate, conversationId: prepared.conversationId })
    } catch (error) {
      dispatchBridgeEvent(mount, 'tara:video-draft-save-failed', { message: error instanceof Error ? error.message : String(error) })
      setLabel(previousLabel.current)
    } finally { setSaving(false) }
  }
  const backToCreate = () => {
    const tabs = mount.ownerDocument.querySelector('.video-tabs')
    if (tabs) dispatchBridgeEvent(tabs, 'tara:video-tab-request', { tab: 'create' })
  }
  const regenerate = async () => {
    if (regenerating) return
    setRegenerating(true)
    try {
      const requestPayload = await new Promise<Record<string, unknown>>((resolve, reject) => {
        dispatchBridgeEvent(mount, 'tara:video-story-plan-prepare', { resolve, reject })
      })
      const response = await fetch('/api/video/story-plan', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(requestPayload),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Prompt was not generated.')
      dispatchBridgeEvent(mount, 'tara:video-story-plan-generated', result)
    } catch (error) {
      dispatchBridgeEvent(mount, 'tara:video-story-plan-failed', { message: error instanceof Error ? error.message : String(error) })
    } finally { setRegenerating(false) }
  }

  return <>
    <button className="video-submit" id="videoDraftButton" type="button" disabled={saving} onClick={() => void saveDraft()}>
      <span ref={saveLabel} id="videoDraftButtonLabel" data-button-label={label}>{label}</span>
    </button>
    <button className="video-secondary" id="videoRegenerateButton" type="button" disabled={regenerating} onClick={() => void regenerate()}>{regenerating ? 'Writing story plan…' : 'Regenerate story plan with Tara'}</button>
    <button className="video-secondary" id="videoEditTopicButton" type="button" onClick={backToCreate}>Back to create</button>
  </>
}
