import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import AssistantAvatar from './AssistantAvatar'
import AssistantReply from './AssistantReply'
import MessageAttachments from './MessageAttachments'
import MessageToolbar from './MessageToolbar'
import MessageWorkProgress from './MessageWorkProgress'
import UserMessageBubble from './UserMessageBubble'
import { dispatchBridgeEvent } from './bridgeEvent'

type LiveMessage = { id: string; role: 'user' | 'assistant'; text: string; attachments?: File[] }
type HistoryEntry = {
  id: number | string
  user: string
  assistant: string
  created_at: number
  duration_seconds?: number
  actions?: Array<Record<string, unknown>>
  versions?: Array<{ user?: string; assistant?: string; created_at?: number; duration_seconds?: number }>
  live?: boolean
  resolvePair?: (pair: HTMLElement) => void
}
type RenderRequest = { messages: HistoryEntry[]; conversationId: string; resolve?: () => void; cleared?: boolean }
type RowRequest = { role?: 'user' | 'assistant'; text?: string; attachments?: File[]; resolve?: (row: HTMLElement) => void }
const ignoreRef = () => {}

export default function ConversationHistory({ mount }: { mount: HTMLElement }) {
  const [request, setRequest] = useState<RenderRequest>({ messages: [], conversationId: '' })
  useEffect(() => {
    const render = (event: Event) => {
      const detail = (event as CustomEvent<RenderRequest>).detail
      if (detail && Array.isArray(detail.messages)) setRequest(detail)
    }
    const clear = () => setRequest({ messages: [], conversationId: '', cleared: true })
    const deleted = (event: Event) => {
      const episodeId = (event as CustomEvent<{ episodeId?: number | string }>).detail?.episodeId
      if (episodeId == null) return
      setRequest(current => ({ ...current, messages: current.messages.filter(entry => String(entry.id) !== String(episodeId)) }))
    }
    const createLive = (event: Event) => {
      const detail = (event as CustomEvent<{ id: string; conversationId: string; createdAt: number; resolve?: (pair: HTMLElement) => void }>).detail
      if (!detail?.id) return
      const entry: HistoryEntry = { id: detail.id, user: '', assistant: '', created_at: detail.createdAt, live: true, resolvePair: detail.resolve }
      setRequest(current => ({ ...current, conversationId: detail.conversationId, messages: [...current.messages, entry] }))
    }
    mount.addEventListener('tara:conversation-history-render', render)
    mount.addEventListener('tara:conversation-history-clear', clear)
    mount.addEventListener('tara:live-turn-create-request', createLive)
    mount.ownerDocument.addEventListener('tara:message-pair-delete-complete', deleted)
    mount.dataset.reactConversationHistory = 'true'
    return () => {
      mount.removeEventListener('tara:conversation-history-render', render)
      mount.removeEventListener('tara:conversation-history-clear', clear)
      mount.removeEventListener('tara:live-turn-create-request', createLive)
      mount.ownerDocument.removeEventListener('tara:message-pair-delete-complete', deleted)
      delete mount.dataset.reactConversationHistory
    }
  }, [mount])
  useLayoutEffect(() => {
    if (request.cleared) mount.ownerDocument.dispatchEvent(new (mount.ownerDocument.defaultView?.Event || Event)('tara:conversation-history-cleared'))
    if (request.resolve) {
      request.resolve()
      setRequest(current => current.resolve === request.resolve ? { ...current, resolve: undefined } : current)
    }
  }, [mount, request])
  return <>{request.messages.map(entry => <HistoryTurn key={`${request.conversationId}:${entry.id}`} entry={entry} conversationId={request.conversationId} />)}</>
}

function HistoryTurn({ entry, conversationId }: { entry: HistoryEntry; conversationId: string }) {
  const createdAt = Number(entry.created_at || 0)
  const versionEntries = [...(entry.versions || []), { user: entry.user, assistant: entry.assistant, created_at: entry.created_at, duration_seconds: entry.duration_seconds }]
  const versionIndex = versionEntries.length - 1
  const attachedFiles = String(entry.user || '').includes('[Attached files:')
  const pairRef = useRef<HTMLElement>(null)
  const pairResolved = useRef(false)
  const [liveMessages, setLiveMessages] = useState<LiveMessage[]>([])
  const [hideSavedAssistant, setHideSavedAssistant] = useState(false)
  const rowNodes = useRef(new Map<string, HTMLElement>())
  const rowResolvers = useRef(new Map<string, (row: HTMLElement) => void>())
  const rowRefCallbacks = useRef(new Map<string, (node: HTMLElement | null) => void>())
  const removeResolver = useRef<(() => void) | null>(null)

  useLayoutEffect(() => {
    const pair = pairRef.current
    if (!pair) return
    const append = (event: Event) => {
      const detail = (event as CustomEvent<RowRequest>).detail
      if (!detail?.role || !detail.resolve) return
      const id = `${entry.id}:${Date.now()}:${Math.random()}`
      rowResolvers.current.set(id, detail.resolve)
      setLiveMessages(current => [...current, { id, role: detail.role!, text: String(detail.text || ''), attachments: detail.attachments }])
    }
    const remove = (event: Event) => {
      const detail = (event as CustomEvent<{ role?: string; resolve?: () => void }>).detail
      if (detail?.role !== 'assistant') return
      removeResolver.current = detail.resolve || null
      if (entry.live) setLiveMessages(current => {
        const index = current.map(message => message.role).lastIndexOf('assistant')
        return index < 0 ? current : current.filter((_, itemIndex) => itemIndex !== index)
      })
      else setHideSavedAssistant(true)
    }
    pair.addEventListener('tara:live-turn-message-add-request', append)
    pair.addEventListener('tara:live-turn-message-remove-request', remove)
    if (entry.live && !pairResolved.current && entry.resolvePair) {
      pairResolved.current = true
      entry.resolvePair(pair)
    }
    return () => {
      pair.removeEventListener('tara:live-turn-message-add-request', append)
      pair.removeEventListener('tara:live-turn-message-remove-request', remove)
    }
  }, [entry])

  useLayoutEffect(() => {
    for (const [id, resolve] of rowResolvers.current) {
      const row = rowNodes.current.get(id)
      if (!row) continue
      resolve(row)
      rowResolvers.current.delete(id)
    }
    if (removeResolver.current) {
      removeResolver.current()
      removeResolver.current = null
    }
  }, [liveMessages, hideSavedAssistant])

  const rowRef = (id: string) => {
    let callback = rowRefCallbacks.current.get(id)
    if (!callback) {
      callback = node => {
        if (node) {
          rowNodes.current.set(id, node)
          const resolve = rowResolvers.current.get(id)
          if (resolve) { resolve(node); rowResolvers.current.delete(id) }
        } else rowNodes.current.delete(id)
      }
      rowRefCallbacks.current.set(id, callback)
    }
    return callback
  }

  return <section
    ref={pairRef}
    className="turn-pair"
    data-react-history-turn="true"
    data-navigator-id={`history-${conversationId}-${entry.id}`}
    data-episode-id={entry.live ? '' : String(entry.id)}
    data-created-at={String(createdAt)}
    data-conversation-id={conversationId}
  >
    {entry.live
      ? liveMessages.map(message => <MessageRow key={message.id} rowId={message.id} role={message.role} text={message.text} attachments={message.attachments} createdAt={createdAt} replyInProgress={message.role === 'assistant'} versionState={{ count: 0, index: 0 }} versions={[]} editDisabled deleteDisabled onRef={rowRef(message.id)} />)
      : <>
        <MessageRow rowId={`user:${entry.id}`} role="user" text={entry.user || ''} createdAt={createdAt} versionState={{ count: versionEntries.length, index: versionIndex }} versions={versionEntries} editDisabled={attachedFiles} deleteDisabled={false} onRef={ignoreRef} />
        {!hideSavedAssistant && <MessageRow rowId={`assistant:${entry.id}`} role="assistant" text={entry.assistant || ''} actions={entry.actions} durationSeconds={entry.duration_seconds || 0} createdAt={createdAt} versionState={{ count: 0, index: 0 }} versions={[]} deleteDisabled={false} onRef={ignoreRef} />}
      </>}
  </section>
}

function MessageRow({ rowId, role, text, attachments = [], actions = [], durationSeconds = 0, createdAt, replyInProgress = false, versionState, versions, editDisabled = true, deleteDisabled = true, onRef }: {
  rowId: string; role: 'user' | 'assistant'; text: string; attachments?: File[]; actions?: Array<Record<string, unknown>>; durationSeconds?: number; createdAt: number
  replyInProgress?: boolean
  versionState: { count: number; index: number }; versions: Array<{ user?: string; assistant?: string; created_at?: number; duration_seconds?: number }>
  editDisabled?: boolean; deleteDisabled?: boolean; onRef: (node: HTMLElement | null) => void
}) {
  const rowRef = useRef<HTMLElement>(null)
  const timestamp = createdAt ? new Date(createdAt * 1000).toISOString() : ''
  const attachedFiles = role === 'user' && (attachments.length > 0 || text.includes('[Attached files:'))
  useLayoutEffect(() => {
    const row = rowRef.current
    if (!row) return
    onRef(row)
    const doc = row.ownerDocument
    const roots: Root[] = []
    const mount = <T extends HTMLElement>(element: T | null, render: (root: Root, host: T) => void) => {
      if (!element) return
      const root = createRoot(element)
      roots.push(root)
      render(root, element)
    }
    const bubble = row.querySelector<HTMLElement>('.message.user .bubble')
    const tools = row.querySelector<HTMLElement>('.message-tools')
    const work = row.querySelector<HTMLElement>('.message-work-react')
    const reply = row.querySelector<HTMLElement>('.assistant-reply')
    const attachmentMount = row.querySelector<HTMLElement>('.message-attachments')
    if (bubble) {
      bubble.dataset.messageText = text
      mount(bubble, (root, host) => root.render(<UserMessageBubble mount={host} initialText={text} />))
    }
    if (work) Object.assign(row, { _workMount: work })
    if (reply) Object.assign(row, { _reply: reply })
    if (tools) mount(tools, (root, host) => root.render(<MessageToolbar mount={host} role={role} editDisabled={role === 'user' ? editDisabled || attachedFiles : true} deleteDisabled={deleteDisabled} />))
    if (work) mount(work, (root, host) => root.render(<MessageWorkProgress mount={host} initialState={{ items: [], status: actions.length ? 'Completed actions' : 'Tara is getting started…' }} />))
    if (reply) mount(reply, (root, host) => root.render(<AssistantReply mount={host} />))
    if (attachmentMount) {
      Object.assign(attachmentMount, { _attachmentFiles: attachments })
      mount(attachmentMount, (root, host) => root.render(<MessageAttachments mount={host} />))
    }
    const handleEdit = (event: Event) => {
      const editedText = (event as CustomEvent<{ text?: string }>).detail?.text
      const pair = row.closest<HTMLElement>('.turn-pair')
      if (bubble && pair && typeof editedText === 'string') dispatchBridgeEvent(doc, 'tara:history-user-message-edit-request', { pair, bubble, text: editedText })
    }
    bubble?.addEventListener('tara:user-message-edit-submit', handleEdit)
    return () => {
      bubble?.removeEventListener('tara:user-message-edit-submit', handleEdit)
      roots.forEach(root => root.unmount())
      onRef(null)
    }
  }, [rowId])

  return <article ref={rowRef} className={`message ${role}`} data-react-message-row={rowId} data-reply-in-progress={String(replyInProgress)}>
    {role === 'assistant' && <div className="avatar"><AssistantAvatar /></div>}
    <div className="message-content">
      <div className="speaker">{role === 'assistant' ? 'Tara' : 'You'}</div>
      {role === 'user'
        ? <>
          <div className="bubble" data-react-user-message="true" data-message-text={text} />
          {attachments.length > 0 && <div className="message-attachments" />}
        </>
        : <>
          <div className="message-work-react" data-react-message-work="true" data-work-state={JSON.stringify({ items: [], status: actions.length ? 'Completed actions' : 'Tara is getting started…' })} data-history-actions={JSON.stringify(actions)} data-work-duration-seconds={String(durationSeconds)} data-work-open="true" />
          <div className="assistant-reply" data-react-assistant-reply="true" data-initial-text={text} />
        </>}
      <div className="message-meta">
        <time dateTime={timestamp}>{createdAt ? new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(createdAt * 1000)) : ''}</time>
        <div className="message-tools" data-message-role={role} data-version-state={JSON.stringify(versionState)} data-versions={JSON.stringify(versions)} data-edit-disabled={String(editDisabled || attachedFiles)} data-delete-disabled={String(deleteDisabled)} />
      </div>
    </div>
  </article>
}
