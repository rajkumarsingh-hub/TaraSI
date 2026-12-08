import { useEffect, useRef } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

export default function VideoProjectFormSubmit({ mount }: { mount: HTMLElement }) {
  const pending = useRef(false)

  useEffect(() => {
    const form = mount.closest('form')
    if (!form) return
    const submit = async (event: Event) => {
      event.preventDefault()
      event.stopPropagation()
      if (pending.current) return
      pending.current = true
      const doc = mount.ownerDocument
      const actions = doc.getElementById('videoStoryPlanActionsMount')
      const button = doc.getElementById('videoCreateButton') as HTMLButtonElement | null
      const label = doc.getElementById('videoCreateButtonLabel')
      const activeProjectId = form.dataset.activeProjectId || ''
      const mode = doc.getElementById('videoModeControl')?.dataset.videoMode || 'script'
      const save = Boolean(activeProjectId) || mode === 'script'
      const restoreButton = () => {
        if (button) { button.disabled = false; button.removeAttribute('aria-busy') }
        const currentLabel = activeProjectId ? 'Update project draft' : mode === 'script' ? 'Save video draft' : 'Generate story plan with Tara'
        if (label) dispatchBridgeEvent(label, 'tara:video-create-button-label', { label: currentLabel })
      }
      if (button) { button.disabled = true; button.setAttribute('aria-busy', 'true') }
      if (label) dispatchBridgeEvent(label, 'tara:video-create-button-label', { label: save ? 'Saving…' : 'Writing story plan…' })
      try {
        if (!actions) throw new Error('Video Studio actions are unavailable.')
        const preparationEvent = save ? 'tara:video-draft-prepare' : 'tara:video-story-plan-prepare'
        const prepared = await new Promise<Record<string, unknown>>((resolve, reject) => dispatchBridgeEvent(actions, preparationEvent, { resolve, reject }))
        if (save) {
          const wasUpdate = Boolean(prepared.wasUpdate)
          const response = await fetch(wasUpdate ? '/api/video/projects/update' : '/api/video/projects', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(wasUpdate ? { ...(prepared.payload as object), project_id: prepared.projectId } : prepared.payload),
          })
          const result = await response.json()
          if (!response.ok) throw new Error(result.error || 'Draft was not saved.')
          dispatchBridgeEvent(actions, 'tara:video-draft-saved', { result, wasUpdate, conversationId: prepared.conversationId })
        } else {
          const response = await fetch('/api/video/story-plan', {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(prepared),
          })
          const result = await response.json()
          if (!response.ok) throw new Error(result.error || 'Prompt was not generated.')
          dispatchBridgeEvent(actions, 'tara:video-story-plan-generated', result)
        }
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error)
        if (actions) dispatchBridgeEvent(actions, save ? 'tara:video-draft-save-failed' : 'tara:video-story-plan-failed', { message })
        restoreButton()
      } finally { pending.current = false }
    }
    form.addEventListener('submit', submit)
    return () => form.removeEventListener('submit', submit)
  }, [mount])

  return null
}
