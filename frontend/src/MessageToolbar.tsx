import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'
import { requestConfirmation } from './confirmRequest'
import { isTauriRuntime } from './isTauriRuntime'

type VersionState = { count: number; index: number }

type Props = {
  mount: HTMLElement
  role: 'user' | 'assistant'
  editDisabled: boolean
  deleteDisabled: boolean
}

function apiFetch(mount: HTMLElement, input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  // Use the patched shell fetch in the packaged app; in the browser, use the
  // document that owns this chat row (which may be Tara's embedded chat view).
  if (isTauriRuntime()) return window.fetch(input, init)
  const view = mount.ownerDocument.defaultView
  return view ? view.fetch(input, init) : window.fetch(input, init)
}

function Icon({ kind }: { kind: 'copy' | 'edit' | 'pair' | 'delete' }) {
  if (kind === 'copy') return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/></svg>
  if (kind === 'edit') return <svg className="message-edit-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m15 5 4 4M4 20l4.2-.8L19 8.4a2.1 2.1 0 0 0-3-3L5.2 16.2 4 20Z"/><path d="M13.5 6.5 17.5 10.5"/></svg>
  if (kind === 'pair') return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="3" y="2" width="10" height="10" rx="1.5" fill="var(--paper)"/><rect x="6" y="5" width="10" height="10" rx="1.5" fill="var(--paper)"/><rect x="9" y="8" width="10" height="10" rx="1.5" fill="var(--paper)"/></svg>
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M4 7h16M10 11v6m4-6v6M6 7l1 14h10l1-14M9 7V4h6v3"/></svg>
}

function MessageToolbar({ mount, role, editDisabled, deleteDisabled }: Props) {
  const [version, setVersion] = useState<VersionState>(() => {
    try {
      const state = JSON.parse(mount.dataset.versionState || '{}') as VersionState
      return Number.isFinite(state.count) && Number.isFinite(state.index) ? state : { count: 0, index: 0 }
    } catch { return { count: 0, index: 0 } }
  })

  useEffect(() => {
    const update = (event: Event) => {
      const state = (event as CustomEvent<VersionState>).detail
      if (state && Number.isFinite(state.count) && Number.isFinite(state.index)) setVersion(state)
    }
    mount.addEventListener('tara:message-version-state', update)
    return () => mount.removeEventListener('tara:message-version-state', update)
  }, [mount])

  const selectVersion = (index: number) => {
    let versions: Array<{ user?: string; assistant?: string }> = []
    try {
      const parsed = JSON.parse(mount.dataset.versions || '[]')
      if (Array.isArray(parsed)) versions = parsed
    } catch { /* Ignore malformed version metadata. */ }
    const selected = versions[index]
    if (!selected) return
    const pair = mount.closest('.turn-pair')
    const bubble = pair?.querySelector<HTMLElement>('.message.user .bubble')
    if (bubble) {
      bubble.dataset.messageText = String(selected.user || '')
      dispatchBridgeEvent(bubble, 'tara:user-message-text', { text: bubble.dataset.messageText })
    }
    const reply = pair?.querySelector<HTMLElement>('.message.assistant .assistant-reply')
    if (reply) dispatchBridgeEvent(reply, 'tara:assistant-reply-final', { text: String(selected.assistant || '') })
    setVersion(current => ({ ...current, index }))
  }
  const requestAction = async (action: string, button?: HTMLButtonElement) => {
    const doc = mount.ownerDocument
    const toast = (message: string) => dispatchBridgeEvent(doc.getElementById('toast') || mount, 'tara:toast-show', { message })
    const message = mount.closest<HTMLElement>('.message')
    if (action === 'edit' && message && button && !editDisabled) {
      const bubble = message.querySelector('.bubble')
      if (bubble) dispatchBridgeEvent(bubble, 'tara:user-message-edit-open')
      return
    }
    if ((action === 'copy' || action === 'copy-pair') && message) {
      const getText = (node: Element | null) => node instanceof doc.defaultView!.HTMLElement ? node.dataset.messageText ?? node.textContent ?? '' : ''
      let text = ''
      let description = ''
      if (action === 'copy') {
        text = role === 'user' ? getText(message.querySelector('.bubble')) : message.querySelector('.assistant-reply')?.textContent || ''
        description = role === 'user' ? 'Message' : 'Tara reply'
      } else {
        const pair = message.closest('.turn-pair')
        const userText = Array.from(pair?.querySelectorAll('.message.user .bubble') || []).map(getText).join('\n')
        const replyText = pair?.querySelector('.message.assistant .assistant-reply')?.textContent || ''
        text = `You: ${userText}\n\nTara: ${replyText}`
        description = 'Message pair'
      }
      try {
        if (doc.defaultView?.navigator.clipboard?.writeText) await doc.defaultView.navigator.clipboard.writeText(text)
        else throw new Error('Clipboard access is unavailable.')
        toast(`${description} copied.`)
      } catch {
        try {
          const response = await fetch('/api/clipboard', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }) })
          const result = await response.json()
          if (!response.ok) throw new Error(result.error || 'Could not copy text.')
          toast(`${description} copied.`)
        } catch (error) { toast(`Could not copy ${description.toLowerCase()}. ${error instanceof Error ? error.message : String(error)}`) }
      }
      return
    }
    if (action === 'delete-pair' && message && button) {
      const pair = message.closest<HTMLElement>('.turn-pair')
      if (!pair || deleteDisabled || !await requestConfirmation(doc, 'Delete this message pair?', 'Any generated file with this message, if not downloaded already, will also be removed from storage.')) return
      button.disabled = true
      try {
        const episodeId = Number(pair.dataset.episodeId || 0)
        const conversationId = pair.dataset.conversationId || ''
        if (!conversationId || !Number.isSafeInteger(episodeId) || episodeId <= 0) {
          throw new Error('This saved message pair is missing its conversation or message ID. Refresh the chat and try again.')
        }
        const response = await apiFetch(mount, `/api/conversations/${encodeURIComponent(conversationId)}/messages/${episodeId}`, { method: 'DELETE' })
        const result = await response.json()
        if (!response.ok) throw new Error(result.error || 'Could not delete this message pair.')
        dispatchBridgeEvent(doc, 'tara:message-pair-delete-complete', { pair, episodeId, result })
      } catch (error) {
        button.disabled = false
        toast(error instanceof Error ? error.message : String(error))
      }
      return
    }
  }

  return <>
    <button type="button" className="message-action" data-message-action="copy" title={role === 'user' ? 'Copy your message' : 'Copy Tara’s reply'} aria-label={role === 'user' ? 'Copy your message' : 'Copy Tara’s reply'} onClick={() => void requestAction('copy')}><Icon kind="copy" /></button>
    {role === 'user' ? <>
      <div className="message-version-control" aria-label="Request and reply versions" hidden={version.count < 2}>
        <button type="button" title="Show previous request and reply" aria-label="Show previous request and reply" disabled={version.index <= 0} onClick={() => selectVersion(version.index - 1)}>‹</button>
        <span>{version.count > 1 ? `${version.index + 1}/${version.count}` : 'Version'}</span>
        <button type="button" title="Show next request and reply" aria-label="Show next request and reply" disabled={version.index >= version.count - 1} onClick={() => selectVersion(version.index + 1)}>›</button>
      </div>
      <button type="button" className="message-action" data-message-action="edit" title={editDisabled ? 'Requests with attached files cannot be edited yet' : 'Edit this request'} aria-label="Edit this request" disabled={editDisabled} onClick={(event) => void requestAction('edit', event.currentTarget)}><Icon kind="edit" /></button>
    </> : <>
      <button type="button" className="message-action" data-message-action="copy-pair" title="Copy pair" aria-label="Copy pair" onClick={() => void requestAction('copy-pair')}><Icon kind="pair" /></button>
      <button type="button" className="message-action turn-delete" data-message-action="delete-pair" title="Delete pair" aria-label="Delete your message and Tara’s reply" disabled={deleteDisabled} onClick={(event) => void requestAction('delete-pair', event.currentTarget)}><Icon kind="delete" /></button>
    </>}
  </>
}

export default MessageToolbar
