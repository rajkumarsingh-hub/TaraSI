import { useEffect, useState, type FormEvent } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'
import { ConversationListMount } from './ConversationList'
import { requestConfirmation } from './confirmRequest'
import VideoSidebarNav from './VideoSidebarNav'
import { VideoConversationLabel } from './VideoSidebarSectionLabel'
import { readVideoConversationBin, VIDEO_CONVERSATION_BIN_EVENT, type BinnedVideoConversation } from './videoConversationBin'

type ConversationState = { conversations: Array<{ id: string; title?: string; kind?: string }>; activeId: string; workingIds: string[] }
type Library = { id: string; name: string }
type Props = { mount: HTMLElement }
const LIBRARIES_KEY = 'tara.video.conversation-libraries.v1'
const MEMBERSHIPS_KEY = 'tara.video.conversation-library-memberships.v1'
const RECENT: Library = { id: 'recent', name: 'Recent' }
const STORYBOARDS: Library = { id: 'storyboards', name: 'Storyboards' }
type StoryboardSummary = { id: string; title: string; status: string }

function readJSON<T>(value: string | undefined, fallback: T): T {
  try { return value ? JSON.parse(value) as T : fallback } catch { return fallback }
}

function readStored<T>(mount: HTMLElement, key: string, fallback: T): T {
  try { return readJSON(mount.ownerDocument.defaultView?.localStorage.getItem(key) || undefined, fallback) } catch { return fallback }
}

export default function VideoSidebarContent({ mount }: Props) {
  const [initial] = useState(() => {
    const doc = mount.ownerDocument
    const conversations = readJSON<ConversationState>(doc.getElementById('videoConversationList')?.dataset.conversationState, { conversations: [], activeId: '', workingIds: [] })
    return { conversations }
  })
  const [libraries, setLibraries] = useState<Library[]>(() => [RECENT, ...readStored<Library[]>(mount, LIBRARIES_KEY, []).filter(item => item?.id && item.id !== 'recent' && item.name)])
  const [memberships, setMemberships] = useState<Record<string, string>>(() => readStored<Record<string, string>>(mount, MEMBERSHIPS_KEY, {}))
  const [binnedConversations, setBinnedConversations] = useState<BinnedVideoConversation[]>(() => readVideoConversationBin(mount.ownerDocument.defaultView?.localStorage))
  const [expandedLibraries, setExpandedLibraries] = useState<Record<string, boolean>>({ recent: true })
  const [addingLibrary, setAddingLibrary] = useState(false)
  const [newLibraryName, setNewLibraryName] = useState('')
  const [libraryError, setLibraryError] = useState('')
  const [storyboards, setStoryboards] = useState<StoryboardSummary[]>([])
  const [activeStoryboard, setActiveStoryboard] = useState('')
  const [deletingStoryboard, setDeletingStoryboard] = useState('')

  useEffect(() => {
    const doc = mount.ownerDocument
    let active = true
    const load = () => {
      void fetch('/api/storyboard', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'summaries' }) })
        .then(r => r.json()).then(data => { if (active && Array.isArray(data.projects)) setStoryboards(data.projects) }).catch(() => {})
    }
    const onOpen = (event: Event) => {
      const detail = (event as CustomEvent<{ view?: string; storyboardId?: string }>).detail
      if (detail?.view === 'new-video') setActiveStoryboard(detail.storyboardId || '')
    }
    const onRefresh = (event: Event) => {
      const id = (event as CustomEvent<{ id?: string }>).detail?.id
      if (id) {
        setActiveStoryboard(id)
        setExpandedLibraries(current => ({ ...current, storyboards: true }))
      }
      load()
    }
    load()
    doc.addEventListener('tara:storyboard-library-refresh', onRefresh)
    doc.addEventListener('tara:open-video-studio', onOpen)
    return () => { active = false; doc.removeEventListener('tara:storyboard-library-refresh', onRefresh); doc.removeEventListener('tara:open-video-studio', onOpen) }
  }, [mount])

  const openStoryboard = (id = '') => {
    const doc = mount.ownerDocument
    setExpandedLibraries(current => ({ ...current, storyboards: true }))
    setActiveStoryboard(id)
    const conversation = initial.conversations.conversations.find(item => item.id === id)
    if (conversation) dispatchBridgeEvent(doc, 'tara:conversation-row-open', { id, conversation, preserveVideoForm: true })
    dispatchBridgeEvent(doc, 'tara:open-video-studio', { view: 'new-video', storyboard: true, storyboardId: id,
      conversationTitle: storyboards.find(item => item.id === id)?.title })
  }

  const deleteStoryboard = async (item: StoryboardSummary) => {
    if (deletingStoryboard) return
    const doc = mount.ownerDocument
    if (!await requestConfirmation(doc, `Delete “${item.title}”?`,
      'This removes the storyboard and its conversation. Generated media stays in the library.')) return
    setDeletingStoryboard(item.id)
    setLibraryError('')
    const storyboardAction = async (action: string) => {
      const response = await fetch('/api/storyboard', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action, id: item.id }) })
      const data = await response.json()
      if (!response.ok) throw new Error(data.error || 'Could not delete the storyboard.')
    }
    try {
      await storyboardAction('check_delete')
      const list = await fetch('/api/conversations', { cache: 'no-store' })
      const data = await list.json()
      if (!list.ok) throw new Error(data.error || 'Could not load conversations.')
      if ((data.conversations || []).some((c: { id: string }) => c.id === item.id)) {
        const response = await fetch(`/api/conversations/${encodeURIComponent(item.id)}`, {
          method: 'DELETE', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title: item.title }),
        })
        const result = await response.json()
        if (!response.ok) throw new Error(result.error || 'Could not delete the storyboard conversation.')
      }
      await storyboardAction('delete')
      setStoryboards(current => current.filter(p => p.id !== item.id))
      setMemberships(current => { const next = { ...current }; delete next[item.id]; return next })
      dispatchBridgeEvent(doc, 'tara:conversation-deleted', { id: item.id, wasActive: false, title: item.title })
      dispatchBridgeEvent(doc, 'tara:conversation-list-load-request', {})
      if (activeStoryboard === item.id) {
        setActiveStoryboard('')
        dispatchBridgeEvent(doc, 'tara:open-video-studio', { view: 'new-video', newProject: true })
      }
    } catch (error) {
      setLibraryError(error instanceof Error ? error.message : String(error))
      dispatchBridgeEvent(doc, 'tara:conversation-list-load-request', {})
    } finally { setDeletingStoryboard('') }
  }

  useEffect(() => {
    const doc = mount.ownerDocument
    const dismissTemporaryControls = () => {
      setAddingLibrary(false)
      setNewLibraryName('')
      setLibraryError('')
    }
    doc.addEventListener('tara:workspace-show-chat', dismissTemporaryControls)
    doc.addEventListener('tara:workspace-show-settings', dismissTemporaryControls)
    doc.addEventListener('tara:workspace-show-memory', dismissTemporaryControls)
    doc.addEventListener('tara:open-video-studio', dismissTemporaryControls)
    const onVideoConversationLibraryRequest = (event: Event) => {
      const detail = (event as CustomEvent<{ conversationId?: string; libraryId?: string }>).detail
      if (!detail?.conversationId || !libraries.some(item => item.id === detail.libraryId)) return
      setMemberships(current => ({ ...current, [detail.conversationId!]: detail.libraryId! }))
    }
    const onBinUpdate = (event: Event) => {
      const items = (event as CustomEvent<{ items?: BinnedVideoConversation[] }>).detail?.items
      if (Array.isArray(items)) setBinnedConversations(items)
    }
    doc.addEventListener('tara:video-conversation-library-request', onVideoConversationLibraryRequest)
    doc.addEventListener(VIDEO_CONVERSATION_BIN_EVENT, onBinUpdate)
    return () => {
      doc.removeEventListener('tara:workspace-show-chat', dismissTemporaryControls)
      doc.removeEventListener('tara:workspace-show-settings', dismissTemporaryControls)
      doc.removeEventListener('tara:workspace-show-memory', dismissTemporaryControls)
      doc.removeEventListener('tara:open-video-studio', dismissTemporaryControls)
      doc.removeEventListener('tara:video-conversation-library-request', onVideoConversationLibraryRequest)
      doc.removeEventListener(VIDEO_CONVERSATION_BIN_EVENT, onBinUpdate)
    }
  }, [mount, libraries])

  useEffect(() => {
    try {
      const storage = mount.ownerDocument.defaultView?.localStorage
      storage?.setItem(LIBRARIES_KEY, JSON.stringify(libraries.filter(item => item.id !== 'recent')))
      storage?.setItem(MEMBERSHIPS_KEY, JSON.stringify(memberships))
    } catch { /* Sidebar remains usable for this session if local storage is unavailable. */ }
  }, [libraries, memberships, mount])

  const moveConversation = (conversationId: string, libraryId: string) => {
    setMemberships(current => {
      const next = { ...current }
      if (libraryId === 'recent') delete next[conversationId]
      else next[conversationId] = libraryId
      return next
    })
  }

  const moveConversationToBin = (conversation: { id: string; title?: string }) => {
    const next = [...binnedConversations.filter(item => item.id !== conversation.id), { id: conversation.id, title: conversation.title || 'Video conversation', kind: 'video' as const, deleted_at: Date.now() / 1000 }]
    setBinnedConversations(next)
    try { mount.ownerDocument.defaultView?.localStorage.setItem('tara.video.conversation-bin.v1', JSON.stringify(next)) } catch { /* Keep the conversation hidden for this session. */ }
    mount.ownerDocument.dispatchEvent(new CustomEvent(VIDEO_CONVERSATION_BIN_EVENT, { detail: { items: next } }))
  }

  const addLibrary = (event: FormEvent) => {
    event.preventDefault()
    const name = newLibraryName.trim().slice(0, 48)
    if (!name) return
    if (libraries.some(item => item.name.toLocaleLowerCase() === name.toLocaleLowerCase())) {
      setLibraryError('A library with that name already exists.')
      return
    }
    const library = { id: `library-${crypto.randomUUID()}`, name }
    setLibraries(current => [...current, library])
    setExpandedLibraries(current => ({ ...current, [library.id]: true }))
    setNewLibraryName('')
    setAddingLibrary(false)
    setLibraryError('')
  }

  const deleteLibrary = async (library: Library) => {
    if (library.id === 'recent') return
    const conversations = await fetch('/api/conversations', { cache: 'no-store' }).then(async response => {
      const data = await response.json()
      if (!response.ok) throw new Error(data.error || 'Could not load conversations.')
      return (data.conversations || []) as Array<{ id: string; title?: string; kind?: string }>
    }).catch(error => { setLibraryError(error instanceof Error ? error.message : String(error)); return null })
    if (!conversations) return
    const affected = conversations.filter(item => item.kind === 'video' && memberships[item.id] === library.id)
    if (!await requestConfirmation(mount.ownerDocument, `Delete “${library.name}” and its ${affected.length} video conversation${affected.length === 1 ? '' : 's'}?`, 'Deleted conversations cannot be recovered.')) return
    try {
      for (const conversation of affected) {
        const response = await fetch(`/api/conversations/${encodeURIComponent(conversation.id)}`, { method: 'DELETE', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title: conversation.title || 'Video conversation' }) })
        const data = await response.json()
        if (!response.ok) throw new Error(data.error || `Could not delete “${conversation.title || 'Video conversation'}”.`)
      }
      setMemberships(current => Object.fromEntries(Object.entries(current).filter(([, id]) => id !== library.id)))
      setLibraries(current => current.filter(item => item.id !== library.id))
      setExpandedLibraries(current => ({ ...current, recent: true, [library.id]: false }))
      setLibraryError('')
      dispatchBridgeEvent(mount.ownerDocument, 'tara:conversation-list-load-request', {})
    } catch (error) {
      setLibraryError(error instanceof Error ? error.message : String(error))
      dispatchBridgeEvent(mount.ownerDocument, 'tara:conversation-list-load-request', {})
    }
  }

  const libraryButtons = libraries.map(library => <div className="video-library-group" key={library.id}>
    <div className="video-library-option">
    <button type="button" className="video-library-select" aria-expanded={Boolean(expandedLibraries[library.id])} onClick={() => { setExpandedLibraries(current => ({ ...current, [library.id]: !current[library.id] })); setLibraryError('') }} onDragOver={event => event.preventDefault()} onDrop={event => {
      event.preventDefault()
      const id = event.dataTransfer.getData('text/tara-video-conversation')
      if (id) { moveConversation(id, library.id); setExpandedLibraries(current => ({ ...current, [library.id]: true })) }
    }}><svg viewBox="0 0 16 16" aria-hidden="true">{expandedLibraries[library.id] ? <>
      <path d="M1.5 11.8V4.5a1 1 0 0 1 1-1h3l1.3 1.4h6.7a1 1 0 0 1 1 1v1"/>
      <path d="M3.7 7.2h10.6a.9.9 0 0 1 .8 1.2l-1.6 4a1 1 0 0 1-.9.6H2.2a.8.8 0 0 1-.7-1.1l1.3-4a1 1 0 0 1 .9-.7z"/>
    </> : <><path d="M1.5 4.5a1 1 0 0 1 1-1h3l1.3 1.4h6.7a1 1 0 0 1 1 1v6.6a1 1 0 0 1-1 1h-11a1 1 0 0 1-1-1z"/><path d="M1.7 6h12.6"/></>}</svg><span>{library.name}</span></button>
    <button type="button" className="video-library-add-conversation" aria-label={`Add video conversation to ${library.name}`} title={`Add video conversation to ${library.name}`} onClick={() => {
      setExpandedLibraries(current => ({ ...current, [library.id]: true }))
      setLibraryError('')
      dispatchBridgeEvent(mount.ownerDocument, 'tara:open-video-studio', { view: 'new-video', newProject: true, libraryId: library.id })
    }}><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 1.8h6l3 3v8.9a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V2.8a1 1 0 0 1 1-1Z"/><path d="M9 1.9v3h3M4.3 7.2h5M4.3 9.2h3"/><path d="m8.3 12.2 3.3-3.3 1.3 1.3-3.3 3.3-1.8.5z"/></svg></button>
    {library.id !== 'recent' && <button type="button" className="video-library-delete" aria-label={`Delete ${library.name} library and its conversations`} title="Delete library and its conversations" onClick={() => void deleteLibrary(library)}>×</button>}
    </div>
    {expandedLibraries[library.id] && <ConversationListMount id={`videoConversationList-${library.id}`} ariaLabel={`${library.name} video conversations`} initialState={initial.conversations} scope="video" libraryId={library.id} libraries={libraries} memberships={memberships} binnedIds={[...binnedConversations.map(item => item.id), ...storyboards.map(item => item.id)]} onMoveToLibrary={moveConversation} onMoveToBin={moveConversationToBin} />}
  </div>)

  return <>
    <nav className="primary-nav video-sidebar-actions" aria-label="Video studio navigation"><VideoSidebarNav mount={mount} /></nav>
    <section className="video-library-panel" aria-label="Video library">
      <div className="video-library-heading"><span className="side-label"><VideoConversationLabel /></span><button type="button" className="video-library-add-trigger" aria-label="Add Library" title="Add Library" onClick={() => { setAddingLibrary(true); setLibraryError('') }}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg></button></div>
      <div className="video-library-options">
        {libraryButtons[0]}
        <div className="video-library-group">
          <div className="video-library-option">
            <button type="button" className="video-library-select" aria-expanded={Boolean(expandedLibraries[STORYBOARDS.id])} onClick={() => setExpandedLibraries(current => ({ ...current, storyboards: !current.storyboards }))}>
              <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M1.5 4.5a1 1 0 0 1 1-1h3l1.3 1.4h6.7a1 1 0 0 1 1 1v6.6a1 1 0 0 1-1 1h-11a1 1 0 0 1-1-1z"/><path d="M4 8h8M4 10.5h5"/></svg><span>{STORYBOARDS.name}</span>
            </button>
            <button type="button" className="video-library-add-conversation" aria-label="Add storyboard" title="Add storyboard" onClick={() => openStoryboard()}><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2v12M2 8h12"/></svg></button>
          </div>
          {expandedLibraries.storyboards && <div className="conversation-list" role="list" aria-label="Storyboard conversations">
            {storyboards.map(item => <div className="conversation-row" role="listitem" key={item.id}>
              <button type="button" className="conversation-link" title={item.title} aria-current={activeStoryboard === item.id || undefined} onClick={() => openStoryboard(item.id)}>{item.title}</button>
              <button type="button" className="video-library-delete storyboard-delete" aria-label={`Delete storyboard ${item.title}`}
                title="Delete storyboard" disabled={!!deletingStoryboard} onClick={() => void deleteStoryboard(item)}>
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M3 4.5h10M6 4.5V3h4v1.5M4.5 4.5l.6 9h5.8l.6-9M6.8 7v4M9.2 7v4"/>
                </svg>
              </button>
            </div>)}
          </div>}
        </div>
        {libraryButtons.slice(1)}
      </div>
      {addingLibrary && <form className="video-library-add-form" onSubmit={addLibrary}><input autoFocus value={newLibraryName} maxLength={48} aria-label="New library name" placeholder="Library name" onChange={event => setNewLibraryName(event.target.value)} /><button type="submit" aria-label="Create library">✓</button><button type="button" aria-label="Cancel adding library" onClick={() => { setAddingLibrary(false); setNewLibraryName('') }}>×</button></form>}
      {libraryError && <p className="video-library-error" role="alert">{libraryError}</p>}
    </section>
  </>
}
