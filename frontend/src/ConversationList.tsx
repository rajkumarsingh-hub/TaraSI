import { Component, useEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { invoke } from '@tauri-apps/api/core'
import { dispatchBridgeEvent } from './bridgeEvent'
import { isTauriRuntime } from './isTauriRuntime'
import { isStudioWorking, useStudioActivityUpdates } from './studioActivity'
import { ErrorState } from './StateViews'
import { binnedConversationIds } from './conversationTitleConflict'

type Conversation = { id: string; title?: string; kind?: string; message_count?: number; _workingPlaceholder?: boolean }
type ListState = { conversations: Conversation[]; activeId: string; workingIds: string[] }
type ConversationHistoryData = { messages?: Array<{ user?: string; assistant?: string; [key: string]: unknown }> }
type ConversationListData = { conversations?: unknown }
type ConversationLibrary = { id: string; name: string }
let pendingTauriConversationList: Promise<ConversationListData> | null = null

function normalizeListState(value: unknown): ListState {
  if (!value || typeof value !== 'object') return { conversations: [], activeId: '', workingIds: [] }
  const candidate = value as Partial<ListState>
  const conversations = Array.isArray(candidate.conversations)
    ? candidate.conversations.filter((item): item is Conversation =>
      !!item && typeof item === 'object' && typeof item.id === 'string' && item.id.length > 0)
    : []
  return {
    conversations,
    activeId: typeof candidate.activeId === 'string' ? candidate.activeId : '',
    workingIds: Array.isArray(candidate.workingIds)
      ? candidate.workingIds.filter((id): id is string => typeof id === 'string')
      : [],
  }
}

function fetchFromMount(mount: HTMLElement, input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  // React runs in the shell document even though this component owns an iframe
  // node. In Tauri, use the shell fetch shim so API requests reach the worker
  // bridge instead of depending on the iframe's independently patched fetch.
  if (isTauriRuntime()) return window.fetch(input, init)
  const frame = mount.ownerDocument.defaultView
  return frame ? frame.fetch(input, init) : window.fetch(input, init)
}

async function loadConversationHistory(mount: HTMLElement, conversationId: string) {
  if (isTauriRuntime()) {
    const protection = await invoke<{ requires_choice?: boolean }>('storage_protection_state')
    if (protection.requires_choice) return { messages: [] }
    return invoke<ConversationHistoryData>('conversation_history', { conversationId })
  }
  const response = await fetchFromMount(mount, `/api/history?conversation_id=${encodeURIComponent(conversationId)}`)
  const data = await response.json()
  if (!response.ok) throw new Error(data.error || 'Could not load conversation history.')
  return data as ConversationHistoryData
}

function loadTauriConversationList(): Promise<ConversationListData> {
  if (!pendingTauriConversationList) {
    const request = (async () => {
      let lastError: unknown
      for (const delay of [0, 300, 800, 1500]) {
        if (delay) await new Promise(resolve => window.setTimeout(resolve, delay))
        try {
          const protection = await invoke<{ requires_choice?: boolean }>('storage_protection_state')
          if (protection.requires_choice) return { conversations: [] }
          return await invoke<ConversationListData>('conversation_list')
        } catch (error) {
          lastError = error
        }
      }
      throw lastError instanceof Error ? lastError : new Error(String(lastError || 'Could not load saved conversations.'))
    })()
    pendingTauriConversationList = request
    const clearPending = () => {
      if (pendingTauriConversationList === request) pendingTauriConversationList = null
    }
    request.then(clearPending, clearPending)
  }
  return pendingTauriConversationList
}

export default function ConversationList({ mount, initialState, scope = 'chat', libraryId = 'recent', libraries = [], memberships = {}, binnedIds = [], onMoveToLibrary, onMoveToBin }: { mount: HTMLElement; initialState?: ListState; scope?: 'chat' | 'video'; libraryId?: string; libraries?: ConversationLibrary[]; memberships?: Record<string, string>; binnedIds?: string[]; onMoveToLibrary?: (conversationId: string, libraryId: string) => void; onMoveToBin?: (conversation: Conversation) => void }) {
  useStudioActivityUpdates()
  const [state, setState] = useState<ListState>(() => {
    if (initialState) return initialState
    try { return normalizeListState(JSON.parse(mount.dataset.conversationState || '')) }
    catch { return { conversations: [], activeId: '', workingIds: [] } }
  })
  const [loadError, setLoadError] = useState('')
  const [reloadToken, setReloadToken] = useState(0)
  const loadGeneration = useRef(0)
  const [renamingId, setRenamingId] = useState<string | null>(null)
  const [menuConversationId, setMenuConversationId] = useState<string | null>(null)
  const [moveMenuConversationId, setMoveMenuConversationId] = useState<string | null>(null)
  const [menuPosition, setMenuPosition] = useState({ left: 0, top: 0 })
  const menuRef = useRef<HTMLDivElement | null>(null)
  const menuPopupRef = useRef<HTMLDivElement | null>(null)
  const deletingIdsRef = useRef(new Set<string>())
  const [deletingIds, setDeletingIds] = useState<Set<string>>(() => new Set())
  useEffect(() => {
    if (!initialState) return
    setState(current => JSON.stringify(current) === JSON.stringify(initialState) ? current : initialState)
  }, [initialState])
  useEffect(() => {
    if (!menuConversationId) return
    const closeOutside = (event: PointerEvent) => {
      const target = event.target as Node | null
      if (target && !menuRef.current?.contains(target) && !menuPopupRef.current?.contains(target)) {
        setMenuConversationId(null)
        setMoveMenuConversationId(null)
      }
    }
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setMenuConversationId(null)
        setMoveMenuConversationId(null)
      }
    }
    mount.ownerDocument.addEventListener('pointerdown', closeOutside)
    mount.ownerDocument.addEventListener('keydown', closeOnEscape)
    return () => {
      mount.ownerDocument.removeEventListener('pointerdown', closeOutside)
      mount.ownerDocument.removeEventListener('keydown', closeOnEscape)
    }
  }, [menuConversationId, mount])
  useEffect(() => {
    const doc = mount.ownerDocument
    const onState = (event: Event) => {
      // The legacy controller dispatches one bubbled state event per list.
      // Ignore sibling list events so an empty video list cannot clear chat rows.
      if (event.target !== mount) return
      setState(normalizeListState((event as CustomEvent<unknown>).detail))
      setRenamingId(null)
    }
    doc.addEventListener('tara:conversation-list-state', onState)
    const onVideoProjectSaved = async (event: Event) => {
      if (scope !== 'video') return
      const title = String((event as CustomEvent<{ title?: string }>).detail?.title || '').trim()
      const conversationId = state.activeId
      const conversation = state.conversations.find(item => item.id === conversationId && item.kind === 'video')
      if (!conversation || !title || conversation.title === title) return
      try {
        const response = await fetchFromMount(mount, '/api/conversations/rename', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: conversationId, title, binned_ids: binnedConversationIds(mount.ownerDocument.defaultView?.localStorage) }) })
        const result = await response.json()
        if (!response.ok) {
          if (response.status === 409) return
          throw new Error(result.error || 'Could not update the video conversation title.')
        }
        setState(current => ({ ...current, conversations: current.conversations.map(item => item.id === conversationId ? { ...item, title: result.conversation.title } : item) }))
        request('tara:conversation-renamed', conversationId, { title: result.conversation.title, kind: 'video', active: conversationId === state.activeId })
      } catch (error) {
        dispatchBridgeEvent(doc.getElementById('toast') || mount, 'tara:toast-show', { message: `Video project saved, but its conversation title was not updated: ${error instanceof Error ? error.message : String(error)}` })
      }
    }
    doc.addEventListener('tara:video-project-saved', onVideoProjectSaved)
    return () => {
      doc.removeEventListener('tara:conversation-list-state', onState)
      doc.removeEventListener('tara:video-project-saved', onVideoProjectSaved)
    }
  }, [mount, scope, state.activeId, state.conversations])

  useEffect(() => {
    const doc = mount.ownerDocument
    let historyGeneration = 0
    const loadHistory = async (event: Event) => {
      event.stopImmediatePropagation()
      const detail = (event as CustomEvent<{ id?: string; resolve?: (data: unknown) => void; reject?: (error: Error) => void }>).detail
      const generation = ++historyGeneration
      try {
        const data = await loadConversationHistory(mount, detail?.id || 'default')
        // A later row selection supersedes this request. Resolve it as stale so
        // the legacy history renderer can discard it without painting old rows.
        detail?.resolve?.(generation === historyGeneration ? data : { stale: true, messages: [] })
      } catch (error) { detail?.reject?.(error instanceof Error ? error : new Error(String(error))) }
    }
    const loadConversations = async (event?: Event) => {
      event?.stopImmediatePropagation()
      const detail = event ? (event as CustomEvent<{ resolve?: (data: unknown) => void; reject?: (error: Error) => void }>).detail : undefined
      const generation = ++loadGeneration.current
      try {
        const data = isTauriRuntime()
          ? await loadTauriConversationList()
          : await (async () => {
            const response = await fetchFromMount(mount, '/api/conversations', { cache: 'no-store' })
            const result = await response.json()
            if (!response.ok) throw new Error(result.error || 'Could not load saved conversations.')
            return result
          })()
        const conversations = normalizeListState({ conversations: data.conversations }).conversations
        if (generation === loadGeneration.current) {
          setState(current => ({ ...current, conversations }))
          setLoadError('')
        }
        detail?.resolve?.(data)
      } catch (error) {
        if (generation === loadGeneration.current) setLoadError(error instanceof Error ? error.message : String(error))
        detail?.reject?.(error instanceof Error ? error : new Error(String(error)))
      }
    }
    const onStorageProtectionChanged = () => void loadConversations()
    doc.addEventListener('tara:conversation-history-load-request', loadHistory)
    doc.addEventListener('tara:conversation-list-load-request', loadConversations)
    doc.addEventListener('tara:storage-protection-changed', onStorageProtectionChanged)
    // Retry replaces the request listeners to discard any stale in-flight
    // generation and immediately reloads the persisted list.
    // In the packaged app, don't depend on legacy bootstrap code in the iframe
    // to emit the first refresh event. Load the persisted list as soon as the
    // React sidebar is mounted; later selection and refresh events still pass
    // through this same listener.
    if (reloadToken > 0 || isTauriRuntime()) void loadConversations()
    mount.dataset.reactConversationList = 'true'
    // The legacy page initializes independently of React. Signal only after
    // the request listeners are installed so its first list refresh cannot
    // race ahead, miss the event, and leave the sidebar empty forever.
    dispatchBridgeEvent(doc, 'tara:conversation-list-ready', { id: mount.id })
    return () => {
      doc.removeEventListener('tara:conversation-history-load-request', loadHistory)
      doc.removeEventListener('tara:conversation-list-load-request', loadConversations)
      doc.removeEventListener('tara:storage-protection-changed', onStorageProtectionChanged)
      delete mount.dataset.reactConversationList
    }
  }, [mount, reloadToken])

  const request = (name: string, id: string, extra: Record<string, unknown> = {}) =>
    dispatchBridgeEvent(mount.ownerDocument, name, { id, ...extra })

  const deleteConversation = async (conversation: Conversation) => {
    if (deletingIdsRef.current.has(conversation.id)) return
    if (state.workingIds.length) {
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: 'Wait for the current reply to finish before deleting a chat.' })
      return
    }
    const title = conversation.title || 'New Chat'
    deletingIdsRef.current.add(conversation.id)
    setDeletingIds(new Set(deletingIdsRef.current))
    let deleted = false
    try {
      const response = await fetchFromMount(mount, `/api/conversations/${encodeURIComponent(conversation.id)}`, {
        method: 'DELETE',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title }),
      })
      const data = await response.json()
      if (!response.ok) throw new Error(data.error || 'Could not delete the saved conversation.')
      deleted = true
      setState((current) => ({ ...current, conversations: current.conversations.filter((item) => item.id !== conversation.id) }))
      await new Promise<void>((resolve, reject) => {
        const timeout = window.setTimeout(() => reject(new Error('The conversation was deleted, but the sidebar refresh did not finish.')), 15_000)
        request('tara:conversation-deleted', conversation.id, {
          wasActive: conversation.id === state.activeId,
          temporaryArtifactsRemoved: data.temporary_artifacts_removed || 0,
          title,
          refreshComplete: {
            resolve: () => { window.clearTimeout(timeout); resolve() },
            reject: (error: Error) => { window.clearTimeout(timeout); reject(error) },
          },
        })
      })
    } catch (error) {
      const rawMessage = error instanceof Error ? error.message : String(error)
      if (deleted) setLoadError(rawMessage)
      const message = rawMessage === 'cancelled' || rawMessage === 'expired'
        ? 'Delete approval was cancelled or expired. You can try again.'
        : rawMessage
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', {
        message: deleted ? `Conversation deleted, but the sidebar could not refresh: ${message}` : message,
      })
    } finally {
      deletingIdsRef.current.delete(conversation.id)
      setDeletingIds(new Set(deletingIdsRef.current))
    }
  }

  const copyConversation = async (conversation: Conversation) => {
    try {
      const data = await loadConversationHistory(mount, conversation.id)
      const text = (data.messages || []).map((entry: { user?: string; assistant?: string }) => `You: ${entry.user || ''}\n\nTara: ${entry.assistant || ''}`).join('\n\n')
      if (!text) {
        dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: 'This conversation has no messages to copy.' })
        return
      }
      try {
        if (mount.ownerDocument.defaultView?.navigator.clipboard?.writeText) await mount.ownerDocument.defaultView.navigator.clipboard.writeText(text)
        else throw new Error('Clipboard access is unavailable.')
      } catch {
        const clipboard = await fetchFromMount(mount, '/api/clipboard', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }) })
        const result = await clipboard.json()
        if (!clipboard.ok) throw new Error(result.error || 'Could not copy this conversation.')
      }
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: `Conversation “${conversation.title || 'New Chat'}” copied.` })
    } catch (error) {
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: error instanceof Error ? error.message : String(error) })
    }
  }

  const saveConversationName = async (id: string, title: string, input: HTMLInputElement, save: HTMLButtonElement) => {
    if (!title || save.disabled) return
    save.disabled = true
    try {
      const response = await fetchFromMount(mount, '/api/conversations/rename', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id, title, binned_ids: binnedConversationIds(mount.ownerDocument.defaultView?.localStorage) }) })
      const data = await response.json()
      if (!response.ok) {
        if (data.duplicate_title) {
          save.disabled = false
          request('tara:conversation-rename-submit', id, { title, input, save })
          return
        }
        throw new Error(data.error || 'Could not rename this conversation.')
      }
      const renamed = data.conversation
      setState(current => ({ ...current, conversations: current.conversations.map(item => item.id === id ? { ...item, title: renamed.title } : item) }))
      setRenamingId(null)
      request('tara:conversation-renamed', id, { title: renamed.title, kind: renamed.kind, active: id === state.activeId })
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: `Renamed to “${renamed.title}”.` })
    } catch (error) {
      save.disabled = false
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: error instanceof Error ? error.message : String(error) })
    }
  }

  const visibleConversations = state.conversations.filter(conversation => {
    if (scope === 'chat') return conversation.kind !== 'video'
    if (conversation.kind === 'video' && binnedIds.includes(conversation.id)) return false
    if (conversation.kind !== 'video') return false
    // A membership pointing at a deleted library must not hide the row
    // everywhere: it falls back to Recent, where the user can find it.
    if (libraryId === 'recent') return !memberships[conversation.id] || !libraries.some(library => library.id === memberships[conversation.id])
    return memberships[conversation.id] === libraryId
  })
  return <>{visibleConversations.map(conversation => {
    const title = conversation.title || 'New Chat'
    const active = conversation.id === state.activeId
    const working = state.workingIds.includes(conversation.id) || isStudioWorking(conversation.id)
    if (renamingId === conversation.id) return <ConversationRename key={conversation.id} id={conversation.id} title={title} onSave={saveConversationName} onCancel={() => setRenamingId(null)} />
    return <div key={conversation.id} role="listitem" draggable={conversation.kind === 'video'} onDragStart={event => { if (conversation.kind === 'video') { event.dataTransfer.setData('text/tara-video-conversation', conversation.id); event.dataTransfer.effectAllowed = 'move' } }} className={`conversation-row${working ? ' is-working' : ''}`} data-conversation-id={conversation.id} data-kind={conversation.kind || 'chat'}>
      <button type="button" className="conversation-link" title={title} aria-current={active || undefined} onClick={() => {
        if (state.workingIds.length) {
          dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: 'Wait for the current reply to finish before switching chats.' })
          return
        }
        setState(current => ({ ...current, activeId: conversation.id }))
        request('tara:conversation-row-open', conversation.id, { conversation })
      }}>{title}</button>
      <span className="conversation-spinner" role={working ? 'status' : undefined} aria-label={working ? 'Generation in progress' : undefined} aria-hidden={!working} />
      <div className="conversation-menu-wrap" ref={menuConversationId === conversation.id ? menuRef : undefined}>
        <button type="button" className="conversation-action conversation-menu-trigger" title="Conversation options" aria-label={`Options for ${title}`} aria-haspopup="menu" aria-expanded={menuConversationId === conversation.id} onClick={event => {
          const opening = menuConversationId !== conversation.id
          setMenuConversationId(opening ? conversation.id : null)
          setMoveMenuConversationId(null)
          if (opening) {
            const bounds = event.currentTarget.getBoundingClientRect()
            const view = mount.ownerDocument.defaultView
            setMenuPosition({
              left: Math.max(8, Math.min(bounds.right - 164, (view?.innerWidth || bounds.right) - 172)),
              top: Math.max(8, Math.min(bounds.bottom + 4, (view?.innerHeight || bounds.bottom + 4) - 310)),
            })
          }
        }}><MoreIcon /></button>
      </div>
      {menuConversationId === conversation.id && createPortal(<div ref={menuPopupRef} className="conversation-context-menu" role="menu" aria-label={`Options for ${title}`} style={{ left: menuPosition.left, top: menuPosition.top }}>
          <button type="button" role="menuitem" onClick={() => { setMenuConversationId(null); void copyConversation(conversation) }}><CopyIcon />Copy</button>
          <button type="button" role="menuitem" onClick={() => {
            setMenuConversationId(null)
            if (state.workingIds.length) dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: 'Wait for Tara to finish before renaming a conversation.' })
            else setRenamingId(conversation.id)
          }}><RenameIcon />Rename</button>
          {libraries.filter(library => library.id !== (memberships[conversation.id] || 'recent')).length > 0 && <>
            <button type="button" role="menuitem" aria-expanded={moveMenuConversationId === conversation.id} onClick={() => setMoveMenuConversationId(current => current === conversation.id ? null : conversation.id)}><LibraryMoveIcon />Move to library <span aria-hidden="true">›</span></button>
            {moveMenuConversationId === conversation.id && <div className="conversation-library-submenu" role="group" aria-label="Move to library">
              {libraries.filter(library => library.id !== (memberships[conversation.id] || 'recent')).map(library => <button type="button" key={library.id} onClick={() => {
                onMoveToLibrary?.(conversation.id, library.id)
                setMenuConversationId(null)
                setMoveMenuConversationId(null)
              }}>{library.name}</button>)}
            </div>}
          </>}
          {conversation.kind === 'video' && <button type="button" role="menuitem" onClick={() => {
            setMenuConversationId(null)
            onMoveToBin?.(conversation)
            setState(current => ({ ...current, conversations: current.conversations.filter(item => item.id !== conversation.id) }))
          }}><BinIcon />Move to bin</button>}
          <div className="conversation-context-separator" role="separator" />
          <button type="button" role="menuitem" className="conversation-context-delete" disabled={deletingIds.has(conversation.id)} onClick={() => { setMenuConversationId(null); void deleteConversation(conversation) }}><DeleteIcon />Permanently delete</button>
        </div>, mount.ownerDocument.body)}
    </div>
  })}{loadError && <ErrorState className="conversation-list-error" role="note" message={<>Couldn’t load saved conversations. {loadError}</>} onRetry={() => setReloadToken(value => value + 1)} />}</>
}

export class ConversationListErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() { return { failed: true } }

  componentDidCatch(error: Error) {
    // React render failures are distinct from API failures; keep the diagnostic
    // useful without putting conversation titles or contents in the log.
    console.error('Tara conversation list render failed', error)
  }

  render() {
    return this.state.failed
      ? <div className="conversation-list-error" role="alert">Couldn’t display saved conversations.</div>
      : this.props.children
  }
}

export function ConversationListMount({ id, ariaLabel, initialState, scope = 'chat', libraryId, libraries, memberships, binnedIds, onMoveToLibrary, onMoveToBin }: {
  id: string
  ariaLabel: string
  initialState: ListState
  scope?: 'chat' | 'video'
  libraryId?: string
  libraries?: ConversationLibrary[]
  memberships?: Record<string, string>
  binnedIds?: string[]
  onMoveToLibrary?: (conversationId: string, libraryId: string) => void
  onMoveToBin?: (conversation: Conversation) => void
}) {
  const [mount, setMount] = useState<HTMLDivElement | null>(null)
  return <div ref={setMount} className="conversation-list" id={id} role="list" aria-label={ariaLabel} data-conversation-state={JSON.stringify(initialState)}>
    {mount && <ConversationList mount={mount} initialState={initialState} scope={scope} libraryId={libraryId} libraries={libraries} memberships={memberships} binnedIds={binnedIds} onMoveToLibrary={onMoveToLibrary} onMoveToBin={onMoveToBin} />}
  </div>
}

function ConversationRename({ id, title, onSave, onCancel }: { id: string; title: string; onSave: (id: string, title: string, input: HTMLInputElement, save: HTMLButtonElement) => void; onCancel: () => void }) {
  const input = useRef<HTMLInputElement>(null)
  const save = useRef<HTMLButtonElement>(null)
  useEffect(() => { input.current?.focus(); input.current?.select() }, [])
  return <div role="listitem" className="conversation-row" data-conversation-id={id}>
    <form className="conversation-rename-form" onSubmit={event => {
      event.preventDefault()
      const nextTitle = input.current?.value.trim() || ''
      if (!nextTitle || !input.current || !save.current || save.current.disabled) return
      void onSave(id, nextTitle, input.current, save.current)
    }}>
      <input ref={input} className="conversation-rename-input" defaultValue={title} maxLength={80} aria-label="Conversation name" required />
      <button ref={save} className="conversation-rename-save" type="submit" title="Save name" aria-label="Save conversation name">✓</button>
      <button className="conversation-rename-cancel" type="button" title="Cancel rename" aria-label="Cancel rename" onClick={onCancel}>×</button>
    </form>
  </div>
}

function CopyIcon() { return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/></svg> }
function RenameIcon() { return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m15 5 4 4M4 20l4.2-.9L19 8.3a2.1 2.1 0 0 0-3-3L5.2 16.1 4 20Z"/></svg> }
function DeleteIcon() { return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M4 7h16M10 11v6m4-6v6M6 7l1 14h10l1-14M9 7V4h6v3"/></svg> }
function LibraryMoveIcon() { return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M3 5.5A2.5 2.5 0 0 1 5.5 3H21v16H5.5A2.5 2.5 0 0 1 3 16.5z"/><path d="M3 6h18M7 10h8m-3-3 3 3-3 3"/></svg> }
function BinIcon() { return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3m3 0-1 13H7L6 7"/><path d="M10 11v5m4-5v5"/></svg> }
function MoreIcon() { return <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.7"/><circle cx="12" cy="12" r="1.7"/><circle cx="19" cy="12" r="1.7"/></svg> }
