import { useLayoutEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'
import { requestConfirmation } from './confirmRequest'

type Draft = { id: string; title: string }
type ListState = { drafts: Draft[]; activeId: string }

export default function UnsavedVideoProjectList({ mount }: { mount: HTMLElement }) {
  const [state, setState] = useState<ListState>(() => {
    try { return JSON.parse(mount.dataset.projectState || '{}') as ListState } catch { return { drafts: [], activeId: '' } }
  })
  useLayoutEffect(() => {
    const onState = (event: Event) => setState((event as CustomEvent<ListState>).detail || { drafts: [], activeId: '' })
    mount.addEventListener('tara:unsaved-video-projects-state', onState)
    try { setState(JSON.parse(mount.dataset.projectState || '{}') as ListState) } catch { /* keep the initial empty state */ }
    return () => mount.removeEventListener('tara:unsaved-video-projects-state', onState)
  }, [mount])
  const request = (name: string, id: string) => dispatchBridgeEvent(mount.ownerDocument, name, { id })
  const discard = async (draft: Draft) => {
    if (!await requestConfirmation(mount.ownerDocument, 'Discard this unsaved project?', `“${draft.title}” will be removed from temporary storage.`)) return
    const controller = (mount.ownerDocument.defaultView as (Window & { videoProjectController?: { discardDraft(id: string): void } }) | null)?.videoProjectController
    if (!controller) {
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: 'Could not discard this unsaved project.' })
      return
    }
    controller.discardDraft(draft.id)
    setState(current => ({ ...current, drafts: current.drafts.filter(item => item.id !== draft.id) }))
    if (state.drafts.length === 1) {
      const label = mount.ownerDocument.getElementById('unsavedProjectsLabelMount')
      if (label) label.hidden = true
    }
  }
  return <>{state.drafts.map(draft => {
    const active = draft.id === state.activeId
    return <div key={draft.id} className="conversation-row unsaved-video-draft-row" data-kind="video" data-draft-id={draft.id} data-active={active ? 'true' : undefined}>
      <button type="button" className="conversation-link" title={`Reopen unsaved project: ${draft.title}`} aria-current={active || undefined} onClick={() => request('tara:unsaved-video-project-open', draft.id)}>{draft.title}</button>
      <button type="button" className="conversation-action conversation-delete" title="Discard unsaved project" aria-label={`Discard unsaved project: ${draft.title}`} onClick={() => void discard(draft)}>
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M4 7h16M10 11v6m4-6v6M6 7l1 14h10l1-14M9 7V4h6v3" /></svg>
      </button>
    </div>
  })}</>
}
